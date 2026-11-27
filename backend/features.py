"""由歷史 K 線與法人資料計算選股欄位。"""
from __future__ import annotations

import pandas as pd

from .config import GOLDEN_DAILY, GOLDEN_WEEKLY, GOLDEN_WITHIN
from .indicators import atr, crossed_within, kd, rsi, sma, to_weekly


def inst_streak(nets: list[float]) -> int:
    """由最新一天往回數,連續『三大法人合計買超(>0)』天數。nets 由新到舊。"""
    n = 0
    for v in nets:
        if v is not None and v > 0:
            n += 1
        else:
            break
    return n


def max_drawdown(c: pd.Series) -> float:
    """區間最大回撤(正數,例 0.23 = -23%)。"""
    return float((1 - c / c.cummax()).max()) if len(c) else 0.0


def compute_row(df: pd.DataFrame) -> dict:
    """df: DatetimeIndex 日 K。回傳單檔技術欄位。"""
    c, h, l = df["close"], df["high"], df["low"]
    fa, sl = GOLDEN_DAILY
    ma = {n: sma(c, n) for n in (5, 10, 20, 60, 120)}
    k, d = kd(h, l, c)
    wk = to_weekly(df)
    wf, ws = GOLDEN_WEEKLY
    wfast, wslow = sma(wk["close"], wf), sma(wk["close"], ws)
    last = lambda s: None if pd.isna(s.iloc[-1]) else round(float(s.iloc[-1]), 2)  # noqa: E731
    vol20 = df["volume"].tail(20).mean()
    return dict(
        ma5=last(ma[5]), ma20=last(ma[20]), ma60=last(ma[60]),
        rsi=last(rsi(c)), k=last(k), d=last(d), atr=last(atr(h, l, c)),
        golden_d=bool(len(df) > sl and crossed_within(ma[fa], ma[sl], GOLDEN_WITHIN)),
        golden_w=bool(len(wk) > ws and crossed_within(wfast, wslow, GOLDEN_WITHIN)),
        above_ma20=bool(not pd.isna(ma[20].iloc[-1]) and c.iloc[-1] > ma[20].iloc[-1]),
        avg_vol20=None if pd.isna(vol20) else int(vol20),
        high60=round(float(h.tail(60).max()), 2), low20=round(float(l.tail(20).min()), 2),
        ret20=None if len(c) < 21 else round(float(c.iloc[-1] / c.iloc[-21] - 1) * 100, 2),
        ma60_up=bool(len(c) > 65 and ma[60].iloc[-1] > ma[60].iloc[-6]),
        mdd=round(max_drawdown(c.tail(250)) * 100, 1),
    )
