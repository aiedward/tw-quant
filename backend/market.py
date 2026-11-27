"""大盤系統性風險燈號。

因子皆轉成 0(安全)~100(危險)的風險分,再依權重加權;缺資料的因子不計入並重新正規化。
燈號:<35 綠、35~60 黃、≥60 紅。建議持股水位僅為參考區間,非投資建議。
"""
from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pandas as pd

from .config import HEADERS, HTTP_TIMEOUT

log = logging.getLogger("market")

WEIGHTS = {"trend": .25, "dd": .20, "vol": .15, "sox": .15, "fut": .10, "vix": .10, "fx": .05}
LABELS = {"trend": "加權指數趨勢", "dd": "自高點回撤", "vol": "指數波動", "sox": "美股費半",
          "fut": "台指期基差", "vix": "VIX 恐慌指數", "fx": "台幣匯率(貶值壓力)"}
EXPOSURE = {"green": "80%~100%", "yellow": "50%~70%", "red": "0%~30%"}
LIGHT_LABEL = {"green": "偏多操作", "yellow": "謹慎、降低部位", "red": "防守、以現金為主"}


def lin(x: float, safe: float, danger: float) -> float:
    """線性映射:x=safe → 0,x=danger → 100;方向由 safe/danger 大小決定,並截斷在 0~100。"""
    return float(np.clip((x - safe) / (danger - safe) * 100, 0, 100))


def _pct(a: float, b: float) -> float:
    return (a / b - 1) * 100


def light_of(score: float) -> str:
    return "green" if score < 35 else "yellow" if score < 60 else "red"


def compute_market_risk(twii: pd.Series, sox: pd.Series | None = None, vix: pd.Series | None = None,
                        usdtwd: pd.Series | None = None, fut_basis_pct: float | None = None) -> dict:
    """各序列為日收盤(DatetimeIndex)。twii 必填,其餘缺則該因子略過。"""
    f: dict[str, dict] = {}
    c = twii.dropna()
    if len(c) >= 70:
        ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
        gap = _pct(c.iloc[-1], ma60.iloc[-1])
        s = lin(gap, 3, -5) + (15 if ma60.iloc[-1] < ma60.iloc[-11] else 0) + (10 if c.iloc[-1] < ma20.iloc[-1] else 0)
        f["trend"] = dict(score=min(s, 100), value=gap, display=f"距 60 日均線 {gap:+.1f}%")
        dd = (1 - c.iloc[-1] / c.tail(120).max()) * 100
        f["dd"] = dict(score=lin(dd, 3, 15), value=dd, display=f"自 120 日高點回撤 {dd:.1f}%")
        rv = float(np.log(c).diff().tail(20).std() * np.sqrt(252) * 100)
        f["vol"] = dict(score=lin(rv, 12, 35), value=rv, display=f"20 日年化波動 {rv:.1f}%")
    if sox is not None and len(sox.dropna()) >= 25:
        s_ = sox.dropna()
        r5, g20 = _pct(s_.iloc[-1], s_.iloc[-6]), _pct(s_.iloc[-1], s_.tail(20).mean())
        f["sox"] = dict(score=lin(r5, 1, -6) * .6 + lin(g20, 2, -6) * .4, value=r5,
                        display=f"5 日 {r5:+.1f}%、距 20 日均線 {g20:+.1f}%")
    if vix is not None and len(vix.dropna()) >= 1:
        v = float(vix.dropna().iloc[-1])
        f["vix"] = dict(score=lin(v, 15, 30), value=v, display=f"VIX {v:.1f}")
    if usdtwd is not None and len(usdtwd.dropna()) >= 6:
        u = usdtwd.dropna()
        ch = _pct(u.iloc[-1], u.iloc[-6])
        f["fx"] = dict(score=lin(ch, 0, 1.5), value=ch, display=f"美元兌台幣 5 日 {ch:+.2f}%(正=台幣貶)")
    if fut_basis_pct is not None:
        f["fut"] = dict(score=lin(fut_basis_pct, 0, -1.0), value=fut_basis_pct,
                        display=f"近月台指期基差 {fut_basis_pct:+.2f}%(負=逆價差)")

    if len(f) < 3:
        return dict(light="unknown", score=None, label="資料不足", exposure=None, factors=[], missing=list(WEIGHTS))
    tw = sum(WEIGHTS[k] for k in f)
    score = sum(f[k]["score"] * WEIGHTS[k] for k in f) / tw
    light = light_of(score)
    return dict(
        light=light, score=round(score, 1), label=LIGHT_LABEL[light], exposure=EXPOSURE[light],
        factors=[dict(key=k, label=LABELS[k], weight=round(WEIGHTS[k] / tw, 3), score=round(f[k]["score"], 1),
                      value=round(f[k]["value"], 3), display=f[k]["display"]) for k in WEIGHTS if k in f],
        missing=[LABELS[k] for k in WEIGHTS if k not in f],
    )


# ───────────────────────── 資料來源 ─────────────────────────
def _closes(symbol: str, period: str = "1y") -> pd.Series | None:
    import yfinance as yf
    try:
        s = yf.download(symbol, period=period, interval="1d", auto_adjust=False, progress=False)["Close"]
        s = s.squeeze().dropna()
        s.index = pd.DatetimeIndex(s.index).tz_localize(None)
        return s if len(s) else None
    except Exception as e:  # noqa: BLE001
        log.warning("yfinance %s failed: %s", symbol, e)
        return None


def fetch_futures_basis_pct(spot: float) -> float | None:
    """期交所開放資料:近月台指期(一般交易時段)最新成交價 vs 現貨。失敗回 None(因子自動略過)。"""
    import requests
    try:
        r = requests.get("https://openapi.taifex.com.tw/v1/DailyMarketReportFut", headers=HEADERS, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        rows = [d for d in r.json() if d.get("Contract") == "TX" and d.get("TradingSession", "一般") in ("一般", "Regular")
                and str(d.get("Last", "")).replace(",", "").replace(".", "", 1).isdigit()]
        if not rows:
            return None
        near = min(rows, key=lambda d: str(d.get("ContractMonth(Week)", "999999")))
        last = float(str(near["Last"]).replace(",", ""))
        return (last / spot - 1) * 100
    except Exception as e:  # noqa: BLE001
        log.warning("TAIFEX basis failed: %s", e)
        return None


def build_market_risk() -> dict:
    twii = _closes("^TWII")
    if twii is None:
        return dict(light="unknown", score=None, label="資料不足", exposure=None, factors=[], missing=list(WEIGHTS))
    out = compute_market_risk(twii, _closes("^SOX"), _closes("^VIX"), _closes("TWD=X"),
                              fetch_futures_basis_pct(float(twii.iloc[-1])))
    return finalize(out, twii)


def finalize(out: dict, twii: pd.Series) -> dict:
    out["asof"] = twii.index[-1].strftime("%Y-%m-%d")
    out["generated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    # 供前端計算持股 Beta 與迷你走勢圖(與個股 K 線相同的時間戳慣例)
    out["twii"] = [[int(t.timestamp()), round(float(v), 2)] for t, v in twii.tail(260).items()]
    return out
