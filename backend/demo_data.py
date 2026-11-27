"""合成 DEMO 資料:僅用於離線測試 UI 與管線。代號 9001 起、名稱標示「DEMO」,不對應任何真實個股。"""
from __future__ import annotations

import numpy as np
import pandas as pd


def make_demo(n: int = 60, bars: int = 520, seed: int = 7):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=bars)
    uni, hist, inst_rows = [], {}, []
    for i in range(n):
        code = str(9001 + i)
        start = float(rng.choice([18, 35, 60, 120, 380, 900, 2400]))
        drift = rng.normal(0.0003, 0.0004)
        ret = rng.normal(drift, 0.018, bars)
        close = start * np.exp(np.cumsum(ret))
        open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.004, bars))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.006, bars)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.006, bars)))
        vol = (rng.lognormal(8.5, 0.5, bars) * 1000).astype(int)
        hist[code] = pd.DataFrame(dict(open=open_, high=high, low=low, close=close, volume=vol), index=idx)
        uni.append(dict(code=code, name=f"DEMO-{code}", market="上市" if i % 3 else "上櫃",
                        close=close[-1], change=0, volume=vol[-1]))
        for k in range(10):  # 最近 10 日法人合計買賣超
            inst_rows.append((idx[-1 - k], code, float(rng.normal(150_000, 600_000))))
    fund = pd.DataFrame(dict(code=[u["code"] for u in uni], pe=rng.uniform(-3, 40, n).round(1),
                             pb=rng.uniform(0.6, 6, n).round(2), dy=rng.uniform(0, 8, n).round(2),
                             rev_yoy=rng.normal(8, 25, n).round(1)))
    return pd.DataFrame(uni), hist, pd.DataFrame(inst_rows, columns=["date", "code", "net"]), fund


def make_demo_market(seed: int = 11, bars: int = 520):
    """合成大盤序列(DEMO)。"""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=bars)
    walk = lambda start, vol, drift=0.0003: pd.Series(start * np.exp(np.cumsum(rng.normal(drift, vol, bars))), index=idx)  # noqa: E731
    return dict(twii=walk(22000, 0.009), sox=walk(5000, 0.016), vix=pd.Series(np.clip(rng.normal(17, 3, bars), 11, 40), index=idx),
                usdtwd=walk(31.5, 0.002, 0), fut_basis_pct=0.12)


def make_demo_news(universe, seed: int = 3):
    """合成 DEMO 新聞標題(用於測試管線與介面,內容不代表任何真實新聞)。"""
    import datetime as dt
    from .news import Article
    rng = np.random.default_rng(seed)
    now = dt.datetime.now(dt.timezone.utc)
    good = ["營收創新高 外資看好", "接單滿載 法人調升目標價至 {tp} 元", "訂單回溫 獲利成長", "獲利亮眼 股價突破前高"]
    bad = ["財測不佳 外資下修目標價至 {tp} 元", "庫存壓力 營收衰退", "砍單疑慮 股價重挫", "傳出虧損 法人賣超"]
    neutral = ["召開法說會", "公告董事會決議", "參加產業展會"]
    arts = []
    for r in universe.itertuples():
        if rng.random() > 0.7:
            continue
        for _ in range(int(rng.integers(1, 6))):
            tone = rng.choice(["g", "b", "n"], p=[.45, .35, .2])
            tpl = rng.choice({"g": good, "b": bad, "n": neutral}[tone])
            title = f"{r.name} {tpl.format(tp=int(r.close * rng.uniform(0.9, 1.3)))}"
            arts.append(Article(title, "DEMO新聞", now - dt.timedelta(hours=float(rng.uniform(1, 150))), ""))
    arts.append(Article("台股加權指數收盤 外資賣超 大盤震盪", "DEMO新聞", now - dt.timedelta(hours=3), ""))
    arts.append(Article("美股走強 台股 外資買超 偏多", "DEMO新聞", now - dt.timedelta(hours=9), ""))
    return arts
