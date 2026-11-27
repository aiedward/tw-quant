"""五維量化評分 + 交易計畫(買進區間 / 停利 / 停損 / 風險報酬比)。

每維 0~100,越高越好(風險維度:越高代表越安全)。缺資料的維度回傳 None,
綜合分只用「有資料」的維度,並把權重重新正規化,避免缺值被當成 0 分或 50 分。
"""
from __future__ import annotations

import math

WEIGHTS = {"tech": 0.25, "chips": 0.25, "fund": 0.20, "news": 0.15, "risk": 0.15}
LABELS = {"tech": "技術", "chips": "籌碼", "fund": "基本面", "news": "消息", "risk": "風險"}


def _clip(x: float, lo: float = 0, hi: float = 100) -> float:
    return max(lo, min(hi, x))


def _ok(*xs) -> bool:
    return all(x is not None and not (isinstance(x, float) and math.isnan(x)) for x in xs)


def score_tech(r: dict) -> float | None:
    if not _ok(r.get("ma20"), r.get("ma60"), r.get("rsi")):
        return None
    c = r["close"]
    s = 0.0
    s += 20 if c > r["ma20"] else 0
    s += 15 if c > r["ma60"] else 0
    s += 15 if r["ma5"] and r["ma5"] > r["ma20"] > r["ma60"] else 0     # 多頭排列
    s += 10 if r.get("ma60_up") else 0
    rsi = r["rsi"]                                                     # 50~70 最佳;過熱/過弱遞減
    s += 20 if 50 <= rsi <= 70 else 10 if 40 <= rsi < 50 or 70 < rsi <= 80 else 0
    s += 10 if _ok(r.get("k"), r.get("d")) and r["k"] > r["d"] else 0
    s += 5 if r.get("golden_d") else 0
    s += 5 if r.get("golden_w") else 0
    return _clip(s)


def score_chips(r: dict) -> float | None:
    if r.get("inst_streak") is None:
        return None
    s = min(r["inst_streak"], 5) * 10                                   # 連買天數,上限 50
    vol, n3 = r.get("avg_vol20"), r.get("inst_net_3d")
    if _ok(vol, n3) and vol:
        s += _clip(n3 / (vol * 3) * 100 * 2.5, -25, 50)                 # 近 3 日買超佔 3 日均量比例
    return _clip(s)


def score_fund(r: dict) -> float | None:
    parts = []
    pe, pb, dy, g = r.get("pe"), r.get("pb"), r.get("dy"), r.get("rev_yoy")
    if _ok(pe):
        parts.append(0 if pe <= 0 else 100 if pe <= 12 else 75 if pe <= 18 else 45 if pe <= 25 else 20)
    if _ok(pb):
        parts.append(100 if 0 < pb <= 1.5 else 70 if pb <= 2.5 else 40 if pb <= 4 else 15)
    if _ok(dy):
        parts.append(_clip(dy / 6 * 100))
    if _ok(g):
        parts.append(_clip(50 + g * 1.5))                               # 年增 +33% → 100,-33% → 0
    return sum(parts) / len(parts) if parts else None


def score_news(r: dict) -> float | None:
    """消息面:news_score 由 backend.news 以「時間衰減加權、向中性收縮」算出;無新聞為 None(不計分)。"""
    v = r.get("news_score")
    return None if v is None else _clip(v)


def score_risk(r: dict) -> float | None:
    if not _ok(r.get("atr")):
        return None
    atr_pct = r["atr"] / r["close"] * 100
    vol_s = _clip(100 - (atr_pct - 1.5) * 20)                           # ATR% 1.5 → 100,6.5 → 0
    mdd_s = _clip(100 - r.get("mdd", 30) * 2)                           # 回撤 50% → 0
    liq = r.get("avg_vol20") or 0
    liq_s = _clip(liq / 1000 / 2000 * 100)                              # 2,000 張以上視為流動性充足
    return vol_s * 0.45 + mdd_s * 0.35 + liq_s * 0.20


def composite(dims: dict[str, float | None]) -> tuple[float | None, dict[str, float]]:
    avail = {k: v for k, v in dims.items() if v is not None}
    if not avail:
        return None, {}
    tw = sum(WEIGHTS[k] for k in avail)
    used = {k: round(WEIGHTS[k] / tw, 4) for k in avail}
    return round(sum(avail[k] * used[k] for k in avail), 1), used


def trade_plan(r: dict) -> dict | None:
    """以 ATR 為尺度的機械式計畫。回檔錨點=MA20(在現價下方時),否則=現價-1×ATR。"""
    if not _ok(r.get("atr")) or r["atr"] <= 0:
        return None
    c, atr = r["close"], r["atr"]
    anchor = r["ma20"] if _ok(r.get("ma20")) and r["ma20"] < c else c - atr
    buy_low = round(anchor - 0.5 * atr, 2)
    buy_high = round(min(c, anchor + 0.5 * atr), 2)
    entry = (buy_low + buy_high) / 2
    stop = round(entry - 2 * atr, 2)
    floor_stop = r.get("low20")
    if _ok(floor_stop) and stop < floor_stop - 0.5 * atr <= entry - atr:   # 近 20 日低點有支撐時收斂停損,但風險至少 1×ATR
        stop = round(floor_stop - 0.5 * atr, 2)
    resist = r.get("high60")
    # 波段停利:優先取 60 日高點(壓力),限制在進場價 +2~+6 ATR,避免目標過遠失真
    target = round(min(max(resist, entry + 2 * atr), entry + 6 * atr) if _ok(resist) else entry + 3 * atr, 2)
    risk, reward = entry - stop, target - entry
    return dict(buy_low=buy_low, buy_high=buy_high, entry=round(entry, 2), stop=stop, target=target,
                rr=round(reward / risk, 2) if risk > 0 else None,
                in_zone=bool(buy_low <= c <= buy_high))


def evaluate(r: dict) -> dict:
    dims = {"tech": score_tech(r), "chips": score_chips(r), "fund": score_fund(r),
            "news": score_news(r),
            "risk": score_risk(r)}
    total, used = composite(dims)
    return dict(scores={k: None if v is None else round(v, 1) for k, v in dims.items()},
                score=total, weights_used=used, plan=trade_plan(r))
