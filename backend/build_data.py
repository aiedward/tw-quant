"""產出前端所需 JSON。

    python -m backend.build_data            # 真實資料(需可連外)
    python -m backend.build_data --demo     # 合成 DEMO 資料(離線測試 UI,不代表真實行情)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import shutil

import pandas as pd

from .config import HIST_BARS_OUT, OUT_DIR
from .scoring import evaluate
from .features import compute_row, inst_streak

log = logging.getLogger("build")


def build(universe: pd.DataFrame, hist: dict[str, pd.DataFrame], inst: pd.DataFrame,
          demo: bool = False, out_dir=OUT_DIR, fund: pd.DataFrame | None = None, news: dict | None = None) -> dict:
    """universe: code,name,market,close,change,volume;hist: {code: OHLCV};inst: date,code,net。"""
    inst_by_code: dict[str, list[float]] = {}
    if not inst.empty:
        for code, g in inst.sort_values("date", ascending=False).groupby("code"):
            inst_by_code[code] = g["net"].tolist()

    fund_by = {} if fund is None or fund.empty else fund.set_index('code').to_dict('index')
    out_dir.mkdir(parents=True, exist_ok=True)
    hist_dir = out_dir / "hist"
    if hist_dir.exists():
        shutil.rmtree(hist_dir)
    hist_dir.mkdir()

    rows, asof = [], None
    for u in universe.itertuples():
        df = hist.get(u.code)
        if df is None or df.empty:
            continue
        df = df.copy()
        df.index = pd.DatetimeIndex(df.index).tz_localize(None)
        row = compute_row(df)
        last_close = float(df["close"].iloc[-1])
        prev = float(df["close"].iloc[-2]) if len(df) > 1 else last_close
        nets = inst_by_code.get(u.code, [])
        asof = max(asof, df.index[-1]) if asof is not None else df.index[-1]
        fd = {k: (None if pd.isna(v) else float(v)) for k, v in fund_by.get(u.code, {}).items()}
        nw = (news or {}).get(u.code, {})
        for k in ("score", "n", "mean"):          # 消息面欄位加 news_ 前綴,避免與其他欄位混淆
            if k in nw:
                fd["news_" + k] = nw[k]
        for k in ("tp", "tp_n"):                  # 新聞標題抽出的目標價(中位數/則數)
            if k in nw:
                fd[k] = nw[k]
        rec = dict(
            code=u.code, name=u.name, market=u.market,
            close=round(last_close, 2), change=round(last_close - prev, 2),
            chg_pct=round((last_close / prev - 1) * 100, 2) if prev else 0.0,
            volume=int(df["volume"].iloc[-1]),
            inst_streak=inst_streak(nets) if nets else None,
            inst_net_1d=int(nets[0]) if nets else None,
            inst_net_3d=int(sum(nets[:3])) if len(nets) >= 3 else None,
            **row, **fd,
        )
        rec.update(evaluate(rec))
        rows.append(rec)
        bars = df.tail(HIST_BARS_OUT)
        (hist_dir / f"{u.code}.json").write_text(json.dumps(dict(
            code=u.code, name=u.name,
            bars=[[int(t.timestamp()), round(r.open, 2), round(r.high, 2), round(r.low, 2),
                   round(r.close, 2), int(r.volume)] for t, r in bars.iterrows()],
        ), separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    meta = dict(
        asof=asof.strftime("%Y-%m-%d") if asof is not None else None,
        generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        count=len(rows), demo=demo,
        inst_available=bool(inst_by_code), fund_available=bool(fund_by), news_available=bool(news),
        weights={'tech': .25, 'chips': .25, 'fund': .20, 'news': .15, 'risk': .15},
    )
    (out_dir / "stocks.json").write_text(
        json.dumps(dict(meta=meta, stocks=rows), separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8")
    # 供 Cloudflare Worker 收盤後選股摘要使用的精簡檔(只含必要欄位,降低 Worker 解析成本)
    slim = [dict(code=r["code"], name=r["name"], market=r["market"], close=r["close"], score=r.get("score"),
                 inst_streak=r.get("inst_streak"), golden_d=r["golden_d"], golden_w=r["golden_w"],
                 plan=None if not r.get("plan") else dict(buy_low=r["plan"]["buy_low"], buy_high=r["plan"]["buy_high"]))
            for r in rows]
    (out_dir / "screen.json").write_text(json.dumps(dict(meta=meta, stocks=slim), separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    log.info("wrote %d stocks → %s", len(rows), out_dir)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="使用合成資料(僅供 UI 測試)")
    ap.add_argument("--no-news", action="store_true", help="略過新聞情緒")
    ap.add_argument("--no-backtest", action="store_true", help="略過策略回測")
    ap.add_argument("--limit", type=int, default=0, help="僅處理前 N 檔(除錯用)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    if a.demo:
        from .demo_data import make_demo
        universe, hist, inst, fund = make_demo()
    else:
        from . import sources
        universe = sources.fetch_universe()
        if a.limit:
            universe = universe.head(a.limit)
        hist = sources.fetch_history(universe)
        inst = sources.fetch_institutional()
        fund = sources.fetch_fundamentals()
        if inst.empty:
            log.warning("法人資料為空:inst_* 欄位將為 null(請檢查 TWSE T86 / TPEx 端點)")
    news_doc = None
    if not a.no_news:
        try:  # 新聞失敗不影響個股資料:消息面維度會是「無資料」並被排除計分
            from . import news as newsmod
            if a.demo:
                from .demo_data import make_demo_news
                arts = make_demo_news(universe)
            else:
                arts = newsmod.fetch_articles(universe)
            scorer = newsmod.lexicon_sentiment
            if os.getenv("NEWS_LLM") == "1" and os.getenv("ANTHROPIC_API_KEY"):
                scorer = newsmod.make_llm_scorer(arts)
            news_doc = newsmod.aggregate(arts, universe, scorer=scorer)
            news_doc["meta"]["method"] = "llm+lexicon" if scorer is not newsmod.lexicon_sentiment else "lexicon"
            news_doc["meta"]["demo"] = a.demo
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            (OUT_DIR / "news.json").write_text(json.dumps(news_doc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
            log.info("news: %d 則、比對到 %d 檔", news_doc["meta"]["articles"], news_doc["meta"]["matched_stocks"])
        except Exception as e:  # noqa: BLE001
            log.warning("news skipped: %s", e)
    meta = build(universe, hist, inst, demo=a.demo, fund=fund, news=(news_doc or {}).get("stocks"))
    if not a.no_backtest:
        try:  # 回測失敗不影響個股資料
            from . import backtest
            bench = None
            try:
                from . import market
                if a.demo:
                    from .demo_data import make_demo_market
                    bench = make_demo_market()["twii"]
                else:
                    bench = market._closes("^TWII", "5y")
            except Exception as e:  # noqa: BLE001
                log.warning("benchmark skipped: %s", e)
            bt, per_stock = backtest.run_all(universe, hist, bench)
            bt["demo"] = a.demo
            dump = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)  # noqa: E731
            (OUT_DIR / "backtest.json").write_text(dump(bt), encoding="utf-8")
            (OUT_DIR / "backtest_stocks.json").write_text(dump(per_stock), encoding="utf-8")
            log.info("backtest done: %s", {k: round(v["metrics"]["total"], 3) for k, v in bt["strategies"].items()})
        except Exception as e:  # noqa: BLE001
            log.warning("backtest skipped: %s", e)
    try:  # 大盤風險燈號:失敗不影響個股資料
        from . import market
        if a.demo:
            from .demo_data import make_demo_market
            m = make_demo_market()
            risk = market.finalize(market.compute_market_risk(m["twii"], m["sox"], m["vix"], m["usdtwd"], m["fut_basis_pct"]), m["twii"])
        else:
            risk = market.build_market_risk()
        risk["demo"] = a.demo
        (OUT_DIR / "risk.json").write_text(json.dumps(risk, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        log.info("market risk light=%s score=%s missing=%s", risk["light"], risk["score"], risk.get("missing"))
    except Exception as e:  # noqa: BLE001
        log.warning("market risk skipped: %s", e)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
