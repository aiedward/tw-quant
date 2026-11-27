import numpy as np
import pandas as pd

from backend.features import compute_row, inst_streak
from backend.indicators import cross_up, crossed_within, sma, to_weekly


def test_cross_up_detects_golden_cross():
    fast = pd.Series([1, 2, 3, 5, 6.0])
    slow = pd.Series([4, 4, 4, 4, 4.0])
    assert cross_up(fast, slow).tolist() == [False, False, False, True, False]
    assert crossed_within(fast, slow, 2) is True
    assert crossed_within(fast, slow, 1) is False


def test_inst_streak():
    assert inst_streak([5, 3, 1, -2, 9]) == 3
    assert inst_streak([-1, 5]) == 0
    assert inst_streak([]) == 0


def test_weekly_resample():
    idx = pd.bdate_range("2026-01-05", periods=10)
    df = pd.DataFrame(dict(open=range(10), high=range(1, 11), low=range(10), close=range(10), volume=[1] * 10), index=idx)
    w = to_weekly(df)
    assert len(w) == 2 and w["volume"].iloc[0] == 5 and w["high"].iloc[0] == 5


def test_compute_row_uptrend_after_dip():
    idx = pd.bdate_range(end="2026-11-27", periods=400)
    x = np.r_[np.linspace(100, 70, 300), np.linspace(70, 110, 100)]
    df = pd.DataFrame(dict(open=x, high=x * 1.01, low=x * 0.99, close=x, volume=1000), index=idx)
    r = compute_row(df)
    assert r["above_ma20"] and r["ma5"] > r["ma20"]
    assert 0 <= r["rsi"] <= 100 and r["atr"] > 0
    assert sma(df["close"], 5).iloc[-1] == r["ma5"] or abs(sma(df["close"], 5).iloc[-1] - r["ma5"]) < 0.01
