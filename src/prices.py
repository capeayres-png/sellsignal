"""Price data fetching and moving-average calculations.

All the numbers in this project come from here, computed in plain Python/pandas.
To switch data providers, change `fetch_closes` only: everything else works on
a pandas Series of daily closes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

SMA_SHORT = 50
SMA_LONG = 200
WEEK = 5               # trading days in a week
CROSS_LOOKBACK = 10    # A2: death cross within this many trading days
MIN_ROWS = SMA_LONG + WEEK  # need the 200-day SMA as of 5 trading days ago


class DataUnavailable(Exception):
    """Raised when a ticker has no usable price history."""


def fetch_closes(ticker: str, period: str = "1y") -> pd.Series:
    """Return daily closing prices (oldest first) for `ticker`.

    This is the single swap point for the data source. yfinance is unofficial and
    occasionally breaks; replace the body with another provider if needed, keeping
    the return type: a float Series indexed by date.
    """
    import yfinance as yf  # imported lazily so tests don't need network access

    try:
        hist = yf.Ticker(ticker).history(period=period, interval="1d", auto_adjust=True)
    except Exception as exc:  # yfinance raises a wide variety of errors
        raise DataUnavailable(f"{ticker}: download failed ({exc})") from exc
    if hist is None or hist.empty or "Close" not in hist:
        raise DataUnavailable(f"{ticker}: no price data returned")
    return hist["Close"].dropna().astype(float)


@dataclass
class Indicators:
    as_of: str                     # date of the latest close (YYYY-MM-DD)
    close: float
    week_pct: float                # % change vs. the close 5 trading days ago
    sma50: float
    sma200: float
    above_200_5d_ago: bool         # was the close above the 200-day SMA 5 trading days ago?
    death_cross_days_ago: Optional[int]  # 0 = crossed on the latest bar; None = no recent cross


def compute_indicators(closes: pd.Series) -> Indicators:
    """Compute everything the trend rules need from a series of daily closes."""
    closes = pd.Series(closes).dropna().astype(float)
    if len(closes) < MIN_ROWS:
        raise DataUnavailable(
            f"only {len(closes)} daily closes; need at least {MIN_ROWS} for a 200-day SMA"
        )

    sma50 = closes.rolling(SMA_SHORT).mean()
    sma200 = closes.rolling(SMA_LONG).mean()

    close = closes.iloc[-1]
    close_week_ago = closes.iloc[-1 - WEEK]

    return Indicators(
        as_of=_date_str(closes.index[-1]),
        close=float(close),
        week_pct=float((close / close_week_ago - 1) * 100),
        sma50=float(sma50.iloc[-1]),
        sma200=float(sma200.iloc[-1]),
        above_200_5d_ago=bool(close_week_ago > sma200.iloc[-1 - WEEK]),
        death_cross_days_ago=_death_cross_days_ago(sma50, sma200),
    )


def _death_cross_days_ago(sma50: pd.Series, sma200: pd.Series) -> Optional[int]:
    """Most recent day (within CROSS_LOOKBACK) the 50-day crossed below the 200-day.

    A cross on bar i means: 50 >= 200 on bar i-1 and 50 < 200 on bar i. The 50-day
    must still be below the 200-day today, so a cross that already reversed does
    not count.
    """
    diff = (sma50 - sma200).to_numpy()
    n = len(diff)
    if n < 2 or not diff[-1] < 0:
        return None
    for k in range(min(CROSS_LOOKBACK, n - 1)):
        i = n - 1 - k
        prev, cur = diff[i - 1], diff[i]
        if pd.isna(prev) or pd.isna(cur):
            break
        if prev >= 0 and cur < 0:
            return k
    return None


def _date_str(idx) -> str:
    try:
        return pd.Timestamp(idx).strftime("%Y-%m-%d")
    except Exception:
        return str(idx)
