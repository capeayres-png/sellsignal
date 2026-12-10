"""News red flags (B1-B3) via the Claude API with server-side web search."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import anthropic

WEB_SEARCH_TOOL = "web_search_20260318"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_PAUSE_RESUMES = 5

FLAG_KEYS = (
    "b1_earnings_miss_or_guidance_cut",
    "b2_downgrades",
    "b3_material_negative_news",
)

SYSTEM_PROMPT = """You are a careful equity news analyst. You check recent news for one stock \
ticker and classify specific red flags. You never give trading advice.

Use web search to find news about the company published in the date window you are given. \
Only news dated inside that window counts; ignore anything older, even if it is relevant.

Red-flag definitions:
- b1_earnings_miss_or_guidance_cut: an earnings report with an EPS or revenue miss vs. \
consensus, or lowered or below-consensus guidance.
- b2_downgrades: two or more analyst downgrades, or one downgrade from a major firm with a \
large price-target cut.
- b3_material_negative_news: material negative news, meaning any of: a regulatory or antitrust \
action; a significant lawsuit or ruling; a CEO or CFO departure; an accounting problem or \
restatement; loss of a major customer or contract; a large dilutive offering; a product \
safety recall.

Set a flag to true only if a source dated within the window clearly supports it. When you are \
unsure, or cannot confirm the date, leave it false. Every true flag must be backed by at least \
one URL in "sources".

Your final answer must be ONLY a single JSON object, with no markdown fences and no other text, \
in exactly this shape:
{"ticker": "<TICKER>", "b1_earnings_miss_or_guidance_cut": false, "b2_downgrades": false, \
"b3_material_negative_news": false, "summary": "one sentence", "sources": ["https://..."]}
"summary" is one sentence on the most relevant news of the window (or "No material news found." \
if there is none). "sources" lists the URLs you relied on (may be empty)."""


class NewsCheckFailed(Exception):
    pass


@dataclass
class NewsResult:
    ticker: str
    b1: bool
    b2: bool
    b3: bool
    summary: str
    sources: list[str] = field(default_factory=list)

    @property
    def any_flag(self) -> bool:
        return self.b1 or self.b2 or self.b3


def date_window(today: date) -> tuple[date, date]:
    """The past 7 days, inclusive of today."""
    return today - timedelta(days=6), today


def parse_and_validate(text: str, ticker: str) -> NewsResult:
    """Parse the model's reply into a NewsResult or raise ValueError."""
    data = _extract_json(text)
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")

    reply_ticker = data.get("ticker")
    if not isinstance(reply_ticker, str) or reply_ticker.strip().upper() != ticker.upper():
        raise ValueError(f"ticker mismatch: {reply_ticker!r}")
    for key in FLAG_KEYS:
        if not isinstance(data.get(key), bool):
            raise ValueError(f"{key} must be true or false")
    summary = data.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary must be a non-empty string")
    sources = data.get("sources")
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
        raise ValueError("sources must be a list of strings")
    sources = [s.strip() for s in sources if s.strip()]
    if any(not re.match(r"^https?://", s) for s in sources):
        raise ValueError("sources must be http(s) URLs")
    if any(data[k] for k in FLAG_KEYS) and not sources:
        raise ValueError("a flag is true but no sources were given")

    return NewsResult(
        ticker=ticker,
        b1=data[FLAG_KEYS[0]],
        b2=data[FLAG_KEYS[1]],
        b3=data[FLAG_KEYS[2]],
        summary=summary.strip(),
        sources=sources,
    )


def _extract_json(text: str):
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc


class NewsChecker:
    def __init__(self, model: str, max_searches: int = 5, client: anthropic.Anthropic | None = None):
        self.model = model
        self.max_searches = max_searches
        self.client = client or anthropic.Anthropic()

    def check(self, ticker: str, today: date) -> NewsResult:
        """One ticker: call Claude, validate, retry once on a bad reply."""
        last_error: Exception | None = None
        for _attempt in range(2):
            try:
                text = self._ask(ticker, today)
                return parse_and_validate(text, ticker)
            except ValueError as exc:  # parse / validation problem: retry once
                last_error = exc
            except anthropic.APIError as exc:  # SDK already retried transient errors
                raise NewsCheckFailed(f"API error: {exc}") from exc
        raise NewsCheckFailed(f"invalid reply after retry: {last_error}")

    def _ask(self, ticker: str, today: date) -> str:
        start, end = date_window(today)
        user = (
            f"Ticker: {ticker}\n"
            f"Date window: {start.isoformat()} to {end.isoformat()} (the past 7 days only).\n"
            "Search for news about this company in that window, apply the red-flag "
            "definitions, and reply with the JSON object only."
        )
        messages: list = [{"role": "user", "content": user}]
        tools = [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": self.max_searches}]
        container_id = None

        for _ in range(MAX_PAUSE_RESUMES + 1):
            kwargs = dict(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                messages=messages,
                tools=tools,
                betas=[FALLBACK_BETA],
                fallbacks="default",  # rerun on a fallback model if the request is declined
            )
            if container_id:
                kwargs["container"] = container_id
            response = self.client.beta.messages.create(**kwargs)
            container = getattr(response, "container", None)
            if container is not None and getattr(container, "id", None):
                container_id = container.id

            if response.stop_reason == "pause_turn":
                # Long server-side search turn: send it back unchanged to resume.
                messages.append({"role": "assistant", "content": response.content})
                continue
            if response.stop_reason == "refusal":
                raise NewsCheckFailed("model declined the request")
            if response.stop_reason == "max_tokens":
                raise ValueError("reply was cut off (max_tokens)")
            return _final_text(response.content)

        raise NewsCheckFailed("search turn still paused after several resumes")


def _final_text(content) -> str:
    """Text after the last tool result: that's where the JSON answer lives."""
    texts: list[str] = []
    for block in content:
        btype = getattr(block, "type", None)
        if btype == "text":
            texts.append(block.text)
        elif btype and btype.endswith("tool_result"):
            texts = []
    if not texts:
        raise ValueError("no text in reply")
    return "".join(texts)
