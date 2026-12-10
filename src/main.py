"""Weekly stock sell-signal check.

    python src/main.py             # full run: writes history + report, opens a GitHub issue
    python src/main.py --dry-run   # prints the report only; writes nothing, opens no issue
    python src/main.py --dry-run --skip-news   # offline-ish: price rules only

It never trades. It only flags positions for your own review.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from prices import DataUnavailable, compute_indicators, fetch_closes
from report import TickerResult, attach_streaks, build_report, headline
from rules import classify, evaluate_trend
from store import append_history, load_history

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "history" / "results.csv"
REPORTS = ROOT / "reports"


def load_config(path: Path) -> dict:
    with path.open() as f:
        cfg = yaml.safe_load(f) or {}
    tickers = [str(t).strip().upper() for t in cfg.get("tickers", []) if str(t).strip()]
    if not tickers:
        raise SystemExit(f"No tickers in {path}")
    cfg["tickers"] = list(dict.fromkeys(tickers))
    cfg.setdefault("model", "claude-sonnet-5-5")
    cfg.setdefault("max_web_searches", 5)
    cfg.setdefault("issue_label", "weekly-stock-report")
    return cfg


def check_ticker(ticker: str, today, news_checker) -> TickerResult:
    r = TickerResult(ticker=ticker, status="")

    try:
        r.indicators = compute_indicators(fetch_closes(ticker))
        r.trend = evaluate_trend(r.indicators)
    except DataUnavailable as exc:
        r.data_error = str(exc)
    except Exception as exc:  # never let one ticker crash the run
        r.data_error = f"unexpected error: {exc!r}"

    if news_checker is None:
        r.news_error = "skipped (--skip-news or no ANTHROPIC_API_KEY)"
    else:
        from news import NewsCheckFailed
        try:
            r.news = news_checker.check(ticker, today)
        except NewsCheckFailed as exc:
            r.news_error = str(exc)
        except Exception as exc:
            r.news_error = f"unexpected error: {exc!r}"

    r.status = classify(r.trend, bool(r.news and r.news.any_flag))
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the report; don't write history/reports or open an issue")
    ap.add_argument("--skip-news", action="store_true", help="skip the Claude news check")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    args = ap.parse_args(argv)

    cfg = load_config(Path(args.config))
    today = datetime.now(ZoneInfo("America/New_York")).date()
    run_date = today.isoformat()

    news_checker = None
    if not args.skip_news:
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            from news import NewsChecker
            news_checker = NewsChecker(cfg["model"], int(cfg["max_web_searches"]))
        else:
            print("ANTHROPIC_API_KEY not set: skipping the news check.", file=sys.stderr)

    results = []
    for ticker in cfg["tickers"]:
        print(f"Checking {ticker}...", file=sys.stderr)
        results.append(check_ticker(ticker, today, news_checker))

    attach_streaks(results, load_history(HISTORY), run_date)
    report = build_report(run_date, results)
    title = headline(run_date, results)
    all_failed = all(r.failed for r in results)

    if args.dry_run:
        print(report)
        return 1 if all_failed else 0

    if all_failed:
        print(report)
        print("Every ticker failed (no price data and no news check). "
              "Not writing history or opening an issue.", file=sys.stderr)
        return 1

    append_history(HISTORY, run_date, results)
    REPORTS.mkdir(exist_ok=True)
    report_path = REPORTS / f"{run_date}.md"
    report_path.write_text(report)
    print(f"Wrote {report_path} and {HISTORY}", file=sys.stderr)

    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if repo and token:
        from github_issue import publish_issue
        url = publish_issue(repo, token, title, report, cfg["issue_label"])
        print(f"Opened issue: {url}", file=sys.stderr)
    else:
        print("GITHUB_REPOSITORY/GITHUB_TOKEN not set: no issue opened.", file=sys.stderr)
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
