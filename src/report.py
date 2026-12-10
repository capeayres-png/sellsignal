"""Markdown report and week-to-week streaks."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Optional

from news import NewsResult
from prices import Indicators
from rules import FLAGGED, REVIEW, SELL_SIGNAL, WATCH, TrendFlags

DISCLAIMER = "These are rule-based flags for your own review, not financial advice."


@dataclass
class TickerResult:
    ticker: str
    status: str
    indicators: Optional[Indicators] = None
    trend: Optional[TrendFlags] = None
    news: Optional[NewsResult] = None
    data_error: Optional[str] = None      # set when price data is unavailable
    news_error: Optional[str] = None      # set when the news check failed or was skipped
    streak: Optional[str] = None

    @property
    def failed(self) -> bool:
        """Nothing usable at all for this ticker."""
        return self.indicators is None and self.news is None


# ---------------------------------------------------------------- streaks

def prior_statuses(history_rows: Iterable[dict], run_date: str) -> dict[str, list[str]]:
    """For each ticker, its statuses on previous run dates, newest first.

    Walks back over the distinct run dates before `run_date` and stops at the first
    run where the ticker is missing, so streaks only span consecutive runs.
    """
    by_date: dict[str, dict[str, str]] = defaultdict(dict)
    for row in history_rows:
        if row.get("date") and row["date"] < run_date:
            by_date[row["date"]][row["ticker"]] = row["status"]
    dates = sorted(by_date, reverse=True)

    out: dict[str, list[str]] = defaultdict(list)
    tickers = {t for d in by_date.values() for t in d}
    for t in tickers:
        for d in dates:
            if t not in by_date[d]:
                break
            out[t].append(by_date[d][t])
    return out


def streak_text(status: str, previous: list[str]) -> Optional[str]:
    """Human-readable streak note for a flagged status, else None."""
    if status not in FLAGGED:
        if previous and previous[0] in FLAGGED:
            return f"cleared this week (was {previous[0]})"
        return None
    weeks = 1
    for s in previous:
        if s != status:
            break
        weeks += 1
    if weeks >= 2:
        return f"{status} for {weeks} weeks in a row"
    if previous and previous[0] in FLAGGED:
        return f"changed from {previous[0]} last week"
    return "newly flagged this week"


def attach_streaks(results: list[TickerResult], history_rows: list[dict], run_date: str) -> None:
    prior = prior_statuses(history_rows, run_date)
    for r in results:
        r.streak = streak_text(r.status, prior.get(r.ticker, []))


# ---------------------------------------------------------------- report

def headline(run_date: str, results: list[TickerResult]) -> str:
    n_sell = sum(r.status == SELL_SIGNAL for r in results)
    n_review = sum(r.status == REVIEW for r in results)
    n_watch = sum(r.status == WATCH for r in results)
    sig = "sell signal" if n_sell == 1 else "sell signals"
    return f"Week of {run_date}: {n_sell} {sig}, {n_review} to review, {n_watch} on watch"


def build_report(run_date: str, results: list[TickerResult]) -> str:
    lines: list[str] = [f"# {headline(run_date, results)}", ""]

    # 2. SELL SIGNAL and REVIEW first
    order = {SELL_SIGNAL: 0, REVIEW: 1}
    flagged = sorted((r for r in results if r.status in order), key=lambda r: (order[r.status], r.ticker))
    lines.append("## Needs your review")
    lines.append("")
    if not flagged:
        lines += ["No sell signals or review items this week.", ""]
    for r in flagged:
        lines += _detail(r)

    # 3. Table of all tickers
    lines += [
        "## All positions",
        "",
        "| Ticker | Close | Week % | vs 50-day | vs 200-day | Status |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for r in sorted(results, key=lambda r: r.ticker):
        ind = r.indicators
        if ind:
            row = [r.ticker, f"${ind.close:,.2f}", _pct(ind.week_pct),
                   _pct(_vs(ind.close, ind.sma50)), _pct(_vs(ind.close, ind.sma200))]
        else:
            row = [r.ticker, "–", "–", "–", "–"]
        status = f"**{r.status}**" if r.status in (SELL_SIGNAL, REVIEW) else r.status
        if r.streak:
            status += f" ({r.streak})"
        lines.append("| " + " | ".join(row + [status]) + " |")
    lines.append("")

    # 4. Unavailable data / failed checks
    lines += ["## Data issues", ""]
    issues = []
    for r in sorted(results, key=lambda r: r.ticker):
        if r.data_error:
            issues.append(f"- **{r.ticker}**: DATA UNAVAILABLE ({r.data_error})")
        if r.news_error:
            issues.append(f"- **{r.ticker}**: NEWS CHECK FAILED ({r.news_error})")
    lines += issues or ["None."]
    lines.append("")

    # 5. Closing line
    lines += ["---", "", DISCLAIMER, ""]
    return "\n".join(lines)


def _detail(r: TickerResult) -> list[str]:
    out = [f"### {r.ticker}: {r.status}", ""]
    out.append(f"- **Rules fired:** {', '.join(fired_rules(r)) or 'none'}")
    ind = r.indicators
    if ind:
        out.append(
            f"- **Price:** ${ind.close:,.2f} ({_pct(ind.week_pct)} this week) · "
            f"50-day SMA ${ind.sma50:,.2f} ({_pct(_vs(ind.close, ind.sma50))}) · "
            f"200-day SMA ${ind.sma200:,.2f} ({_pct(_vs(ind.close, ind.sma200))})"
        )
    else:
        out.append(f"- **Price:** data unavailable ({r.data_error})")
    if r.news:
        out.append(f"- **News:** {r.news.summary}")
        if r.news.sources:
            out.append("- **Sources:**")
            out += [f"  - <{u}>" for u in r.news.sources]
    else:
        out.append(f"- **News:** check failed ({r.news_error})")
    if r.streak:
        out.append(f"- **Streak:** {r.streak}")
    out.append("")
    return out


def fired_rules(r: TickerResult) -> list[str]:
    rules = []
    t = r.trend
    if t:
        if t.a1:
            rules.append(f"A1 ({t.a1_type}): close below 200-day SMA")
        if t.a2:
            days = r.indicators.death_cross_days_ago if r.indicators else None
            when = "today" if days == 0 else f"{days} trading day{'s' if days != 1 else ''} ago"
            rules.append(f"A2: death cross ({when})")
        if t.a3:
            rules.append("A3: below 50-day SMA, above 200-day (watch)")
    n = r.news
    if n:
        if n.b1:
            rules.append("B1: earnings miss or guidance cut")
        if n.b2:
            rules.append("B2: analyst downgrades")
        if n.b3:
            rules.append("B3: material negative news")
    return rules


def _vs(price: float, ref: float) -> float:
    return (price / ref - 1) * 100


def _pct(x: float) -> str:
    return f"{x:+.1f}%"
