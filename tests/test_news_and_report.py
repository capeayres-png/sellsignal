"""JSON validation, streaks and report layout (no network)."""
import json

import pytest

from news import NewsResult, parse_and_validate
from report import TickerResult, attach_streaks, build_report, headline, streak_text
from rules import OK, REVIEW, SELL_SIGNAL, WATCH, TrendFlags
from prices import Indicators

GOOD = {
    "ticker": "NVDA",
    "b1_earnings_miss_or_guidance_cut": False,
    "b2_downgrades": True,
    "b3_material_negative_news": False,
    "summary": "Two banks downgraded the stock.",
    "sources": ["https://example.com/a"],
}


def test_parse_valid_json():
    r = parse_and_validate(json.dumps(GOOD), "NVDA")
    assert r.b2 and not r.b1 and r.any_flag


def test_parse_json_in_fence_with_preamble():
    text = "Here is the result:\n```json\n" + json.dumps(GOOD) + "\n```"
    assert parse_and_validate(text, "NVDA").b2


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(b2_downgrades="yes"),
    lambda d: d.pop("summary"),
    lambda d: d.update(ticker="AMD"),
    lambda d: d.update(sources="https://x"),
    lambda d: d.update(sources=[]),          # flag true but no source
    lambda d: d.update(sources=["ftp://x"]),
])
def test_parse_rejects_bad_replies(mutate):
    d = dict(GOOD)
    mutate(d)
    with pytest.raises(ValueError):
        parse_and_validate(json.dumps(d), "NVDA")


def test_parse_rejects_non_json():
    with pytest.raises(ValueError):
        parse_and_validate("I could not find anything.", "NVDA")


def test_streak_texts():
    assert streak_text(REVIEW, []) == "newly flagged this week"
    assert streak_text(REVIEW, [OK, REVIEW]) == "newly flagged this week"
    assert streak_text(REVIEW, [REVIEW, REVIEW, OK]) == "REVIEW for 3 weeks in a row"
    assert streak_text(SELL_SIGNAL, [REVIEW]) == "changed from REVIEW last week"
    assert streak_text(OK, [WATCH]) == "cleared this week (was WATCH)"
    assert streak_text(OK, [OK]) is None


def test_streaks_from_history_skip_gaps_and_same_day():
    hist = [
        {"date": "2026-11-20", "ticker": "AAA", "status": REVIEW},
        {"date": "2026-11-27", "ticker": "BBB", "status": REVIEW},  # AAA missing: breaks streak
        {"date": "2026-12-04", "ticker": "AAA", "status": REVIEW},
        {"date": "2026-12-11", "ticker": "AAA", "status": OK},      # same-day rerun: ignored
    ]
    r = TickerResult(ticker="AAA", status=REVIEW)
    attach_streaks([r], hist, "2026-12-11")
    assert r.streak == "REVIEW for 2 weeks in a row"


def _result(ticker, status, close=90.0):
    ind = Indicators("2026-12-11", close, -2.0, 100.0, 95.0, True, None)
    trend = TrendFlags(a1=True, a1_type="NEW", a2=False, a3=False)
    news = NewsResult(ticker, False, True, False, "Downgraded.", ["https://example.com"])
    return TickerResult(ticker=ticker, status=status, indicators=ind, trend=trend, news=news)


def test_report_sections_in_order():
    results = [
        _result("AAA", SELL_SIGNAL),
        TickerResult(ticker="ZZZ", status="DATA UNAVAILABLE", data_error="no data",
                     news_error="invalid reply after retry"),
    ]
    md = build_report("2026-12-11", results)
    assert md.startswith("# Week of 2026-12-11: 1 sell signal, 0 to review, 0 on watch")
    i_detail = md.index("### AAA: SELL SIGNAL")
    i_table = md.index("| Ticker | Close |")
    i_issues = md.index("## Data issues")
    i_disc = md.index("not financial advice")
    assert i_detail < i_table < i_issues < i_disc
    assert "A1 (NEW)" in md and "B2" in md and "https://example.com" in md
    assert "ZZZ**: DATA UNAVAILABLE" in md and "ZZZ**: NEWS CHECK FAILED" in md
    assert md.rstrip().endswith("These are rule-based flags for your own review, not financial advice.")


def test_headline_counts():
    rs = [TickerResult("A", SELL_SIGNAL), TickerResult("B", SELL_SIGNAL),
          TickerResult("C", REVIEW), TickerResult("D", WATCH), TickerResult("E", OK)]
    assert headline("2026-12-11", rs) == "Week of 2026-12-11: 2 sell signals, 1 to review, 1 on watch"
