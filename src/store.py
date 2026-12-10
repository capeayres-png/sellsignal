"""history/results.csv: one row per ticker per weekly run."""
from __future__ import annotations

import csv
from pathlib import Path

from report import TickerResult

COLUMNS = [
    "date", "ticker", "close", "week_pct", "sma50", "sma200",
    "a1", "a1_type", "a2", "a3", "b1", "b2", "b3",
    "data_ok", "news_ok", "status",
]


def load_history(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def append_history(path: Path, run_date: str, results: list[TickerResult]) -> None:
    """Add this run's rows. A re-run on the same date replaces that date's rows."""
    rows = [r for r in load_history(path) if r.get("date") != run_date]
    rows += [_row(run_date, r) for r in results]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _row(run_date: str, r: TickerResult) -> dict:
    ind, t, n = r.indicators, r.trend, r.news

    def b(v):
        return "" if v is None else str(bool(v)).lower()

    return {
        "date": run_date,
        "ticker": r.ticker,
        "close": f"{ind.close:.2f}" if ind else "",
        "week_pct": f"{ind.week_pct:.2f}" if ind else "",
        "sma50": f"{ind.sma50:.2f}" if ind else "",
        "sma200": f"{ind.sma200:.2f}" if ind else "",
        "a1": b(t.a1 if t else None),
        "a1_type": (t.a1_type or "") if t else "",
        "a2": b(t.a2 if t else None),
        "a3": b(t.a3 if t else None),
        "b1": b(n.b1 if n else None),
        "b2": b(n.b2 if n else None),
        "b3": b(n.b3 if n else None),
        "data_ok": b(ind is not None),
        "news_ok": b(n is not None),
        "status": r.status,
    }
