"""技術指標(純 pandas,無第三方 TA 依賴)。"""
from __future__ import annotations

import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI。"""
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, float("nan"))
    return 100 - 100 / (1 + rs)


def kd(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 9):
    """台股慣用 KD(1/3 平滑,初值 50)。"""
    ll, hh = low.rolling(n, min_periods=n).min(), high.rolling(n, min_periods=n).max()
    rsv = ((close - ll) / (hh - ll).replace(0, float("nan")) * 100).fillna(50)
    k_vals, d_vals, k, d = [], [], 50.0, 50.0
    for v in rsv:
        k = k * 2 / 3 + v / 3
        d = d * 2 / 3 + k / 3
        k_vals.append(k)
        d_vals.append(d)
    return pd.Series(k_vals, index=close.index), pd.Series(d_vals, index=close.index)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    pc = close.shift(1)
    tr = pd.concat([high - low, (high - pc).abs(), (low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def cross_up(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """fast 由下往上穿越 slow 的當日為 True。"""
    return (fast > slow) & (fast.shift(1) <= slow.shift(1))


def crossed_within(fast: pd.Series, slow: pd.Series, days: int) -> bool:
    """最近 days 根內是否出現黃金交叉。"""
    c = cross_up(fast, slow).tail(days)
    return bool(c.any())


def to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """日 K → 週 K(週五結算,index 需為 DatetimeIndex)。"""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    return df.resample("W-FRI").agg(agg).dropna(subset=["close"])
