"""Rule tests on synthetic price series (no network)."""
import itertools

import numpy as np
import pandas as pd
import pytest

from prices import DataUnavailable, compute_indicators
from rules import (DATA_UNAVAILABLE, OK, REVIEW, SELL_SIGNAL, WATCH, TrendFlags,
                   classify, evaluate_closes)


def series(values):
    idx = pd.bdate_range("2025-01-01", periods=len(values))
    return pd.Series(np.asarray(values, dtype=float), index=idx)


def ramp(start, stop, n):
    return list(np.linspace(start, stop, n))


# ------------------------------------------------------------------ basics

def test_flat_series_is_ok():
    ind, flags = evaluate_closes(series([100.0] * 260))
    assert ind.sma50 == pytest.approx(100) and ind.sma200 == pytest.approx(100)
    assert ind.week_pct == pytest.approx(0)
    assert not (flags.a1 or flags.a2 or flags.a3)
    assert classify(flags, False) == OK


def test_week_pct_uses_close_five_trading_days_ago():
    vals = [100.0] * 250 + [100, 100, 100, 100, 110]
    ind, _ = evaluate_closes(series(vals))
    assert ind.week_pct == pytest.approx(10.0)


def test_too_little_data_raises():
    with pytest.raises(DataUnavailable):
        compute_indicators(series([100.0] * 150))


def test_nans_are_dropped():
    vals = [100.0] * 260
    vals[10] = np.nan
    ind, _ = evaluate_closes(series(vals))
    assert ind.close == 100


# ------------------------------------------------------------------ A1

def test_a1_new_when_close_was_above_200d_five_days_ago():
    # Long uptrend, then a sharp drop in the last 3 days.
    vals = ramp(100, 200, 255) + [200, 200, 120, 110, 100]
    ind, flags = evaluate_closes(series(vals))
    assert ind.above_200_5d_ago
    assert ind.close < ind.sma200
    assert flags.a1 and flags.a1_type == "NEW"


def test_a1_ongoing_when_already_below_five_days_ago():
    # Long downtrend: close has been under the 200-day for months.
    vals = ramp(200, 100, 260)
    ind, flags = evaluate_closes(series(vals))
    assert not ind.above_200_5d_ago
    assert flags.a1 and flags.a1_type == "ONGOING"


def test_no_a1_above_200d():
    _, flags = evaluate_closes(series(ramp(100, 200, 260)))
    assert not flags.a1 and flags.a1_type is None


# ------------------------------------------------------------------ A2

def _cross_series():
    """Up for 220 days, then a steady decline; returns closes and the first cross index."""
    vals = series(ramp(100, 200, 220) + ramp(200, 120, 120))
    d = vals.rolling(50).mean() - vals.rolling(200).mean()
    crosses = [i for i in range(1, len(d)) if d.iloc[i - 1] >= 0 and d.iloc[i] < 0]
    assert crosses, "fixture should contain a death cross"
    return vals, crosses[0]


@pytest.mark.parametrize("days_ago", [0, 3, 9])
def test_a2_death_cross_within_ten_days(days_ago):
    vals, c = _cross_series()
    ind, flags = evaluate_closes(vals.iloc[: c + 1 + days_ago])
    assert ind.death_cross_days_ago == days_ago
    assert flags.a2


def test_a2_not_flagged_when_cross_is_older_than_ten_days():
    vals, c = _cross_series()
    ind, flags = evaluate_closes(vals.iloc[: c + 1 + 10])
    assert ind.sma50 < ind.sma200  # still below...
    assert not flags.a2            # ...but the cross itself is 10+ days old


def test_a2_not_flagged_without_cross():
    _, flags = evaluate_closes(series(ramp(100, 200, 260)))
    assert not flags.a2


def test_a2_not_flagged_if_cross_reversed():
    vals, c = _cross_series()
    base = list(vals.iloc[: c + 3])
    # Sharp rebound pushes the 50-day back above the 200-day.
    rebound = base + [400.0] * 3
    ind, flags = evaluate_closes(series(rebound))
    assert ind.sma50 >= ind.sma200
    assert not flags.a2


# ------------------------------------------------------------------ A3

def test_a3_below_50d_above_200d():
    # Strong uptrend, then a modest pullback: under the 50-day but over the 200-day.
    vals = ramp(100, 200, 255) + [190, 185, 180, 178, 176]
    ind, flags = evaluate_closes(series(vals))
    assert ind.sma200 < ind.close < ind.sma50
    assert flags.a3 and not flags.a1 and not flags.a2
    assert classify(flags, False) == WATCH


def test_a3_not_set_when_also_below_200d():
    _, flags = evaluate_closes(series(ramp(200, 100, 260)))
    assert flags.a1 and not flags.a3


# ------------------------------------------------------------------ status table

def _flags(a1, a2, a3):
    return TrendFlags(a1=a1, a1_type="NEW" if a1 else None, a2=a2, a3=a3)


def expected_status(a1, a2, a3, b):
    if (a1 or a2) and b:
        return SELL_SIGNAL
    if (a1 or a2) or b:
        return REVIEW
    if a3:
        return WATCH
    return OK


@pytest.mark.parametrize("a1,a2,a3,b", list(itertools.product([False, True], repeat=4)))
def test_every_status_combination(a1, a2, a3, b):
    assert classify(_flags(a1, a2, a3), b) == expected_status(a1, a2, a3, b)


@pytest.mark.parametrize("a1,a2,b,status", [
    (True, False, True, SELL_SIGNAL),
    (False, True, True, SELL_SIGNAL),
    (True, True, True, SELL_SIGNAL),
    (True, False, False, REVIEW),
    (False, True, False, REVIEW),
    (False, False, True, REVIEW),
])
def test_status_table_rows(a1, a2, b, status):
    assert classify(_flags(a1, a2, False), b) == status


def test_watch_needs_a3_only():
    assert classify(_flags(False, False, True), False) == WATCH
    assert classify(_flags(False, False, True), True) == REVIEW


def test_no_price_data():
    assert classify(None, False) == DATA_UNAVAILABLE
    assert classify(None, True) == REVIEW
