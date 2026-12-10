"""Trend rules A1-A3 and the per-ticker status table."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from prices import Indicators, compute_indicators

SELL_SIGNAL = "SELL SIGNAL"
REVIEW = "REVIEW"
WATCH = "WATCH"
OK = "OK"
DATA_UNAVAILABLE = "DATA UNAVAILABLE"

FLAGGED = (SELL_SIGNAL, REVIEW, WATCH)


@dataclass
class TrendFlags:
    a1: bool                  # close below 200-day SMA
    a1_type: Optional[str]    # "NEW" | "ONGOING" | None
    a2: bool                  # death cross in the last 10 trading days
    a3: bool                  # below 50-day, still above 200-day (watch only)

    @property
    def breaks_trend(self) -> bool:
        return self.a1 or self.a2


def evaluate_trend(ind: Indicators) -> TrendFlags:
    a1 = ind.close < ind.sma200
    a1_type = None
    if a1:
        a1_type = "NEW" if ind.above_200_5d_ago else "ONGOING"
    a2 = ind.death_cross_days_ago is not None
    a3 = ind.close < ind.sma50 and ind.close > ind.sma200
    return TrendFlags(a1=a1, a1_type=a1_type, a2=a2, a3=a3)


def evaluate_closes(closes: pd.Series) -> tuple[Indicators, TrendFlags]:
    """Convenience wrapper: closes -> (indicators, flags)."""
    ind = compute_indicators(closes)
    return ind, evaluate_trend(ind)


def classify(trend: Optional[TrendFlags], any_b_flag: bool) -> str:
    """Map rule flags to a status.

    `trend` is None when price data was unavailable. A news red flag still earns
    REVIEW in that case (it is "any B flag alone"); otherwise the ticker is
    DATA UNAVAILABLE. A failed news check counts as no B flags.
    """
    if trend is None:
        return REVIEW if any_b_flag else DATA_UNAVAILABLE
    if trend.breaks_trend and any_b_flag:
        return SELL_SIGNAL
    if trend.breaks_trend or any_b_flag:
        return REVIEW
    if trend.a3:
        return WATCH
    return OK
