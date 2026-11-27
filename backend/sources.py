"""資料來源:TWSE / TPEx 官方開放資料 + yfinance 歷史 K 線。

注意:以下解析邏輯依官方欄位名稱撰寫,首次在可連外環境執行時請檢查 log
(`python -m backend.build_data --check`),官方改版欄位時只需調整本檔。
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import time

import pandas as pd
import requests

from .config import HEADERS, HTTP_TIMEOUT, INST_LOOKBACK_DAYS, YF_BATCH, HIST_PERIOD

log = logging.getLogger("sources")


def _get_json(url: str, params: dict | None = None, retries: int = 3):
    last = None
    for i in range(retries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=HTTP_TIMEOUT)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    log.warning("GET %s failed: %s", url, last)
    return None


def _num(x) -> float | None:
    if x is None:
        return None
    s = str(x).replace(",", "").replace("+", "").strip()
    if s in ("", "--", "---", "X", "N/A"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _is_equity(code: str) -> bool:
    """只保留一般股票(4 碼數字)與 ETF(00 開頭 4~6 碼);排除權證、特別股等。"""
    return bool(re.fullmatch(r"\d{4}", code) or re.fullmatch(r"00\d{2,4}[A-Z]?", code))


# ───────────────────────── 全市場最新收盤 ─────────────────────────
def fetch_twse_daily() -> pd.DataFrame:
    """上市:全部個股日成交資訊 (openapi STOCK_DAY_ALL)。"""
    data = _get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
    rows = []
    for d in data or []:
        code = str(d.get("Code", "")).strip()
        if not _is_equity(code):
            continue
        close = _num(d.get("ClosingPrice"))
        if close is None:
            continue
        rows.append(
            dict(
                code=code, name=str(d.get("Name", "")).strip(), market="上市",
                open=_num(d.get("OpeningPrice")), high=_num(d.get("HighestPrice")),
                low=_num(d.get("LowestPrice")), close=close,
                change=_num(d.get("Change")), volume=_num(d.get("TradeVolume")),
            )
        )
    return pd.DataFrame(rows)


def fetch_tpex_daily() -> pd.DataFrame:
    """上櫃:每日收盤行情 (openapi tpex_mainboard_daily_close_quotes)。"""
    data = _get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
    rows = []
    for d in data or []:
        code = str(d.get("SecuritiesCompanyCode", "")).strip()
        if not _is_equity(code):
            continue
        close = _num(d.get("Close"))
        if close is None:
            continue
        rows.append(
            dict(
                code=code, name=str(d.get("CompanyName", "")).strip(), market="上櫃",
                open=_num(d.get("Open")), high=_num(d.get("High")), low=_num(d.get("Low")),
                close=close, change=_num(d.get("Change")), volume=_num(d.get("TradingShares")),
            )
        )
    return pd.DataFrame(rows)


def fetch_universe() -> pd.DataFrame:
    frames = [f for f in (fetch_twse_daily(), fetch_tpex_daily()) if not f.empty]
    if not frames:
        raise RuntimeError("TWSE/TPEx 皆無資料,請確認網路或交易日")
    return pd.concat(frames, ignore_index=True).drop_duplicates("code")


# ───────────────────────── 三大法人買賣超 ─────────────────────────
def _twse_t86(date: dt.date) -> dict[str, float]:
    js = _get_json(
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        {"date": date.strftime("%Y%m%d"), "selectType": "ALL", "response": "json"},
    )
    if not js or js.get("stat") != "OK":
        return {}
    fields, data = js.get("fields", []), js.get("data", [])
    try:
        i_code = fields.index("證券代號")
        i_net = next(i for i, f in enumerate(fields) if f.startswith("三大法人買賣超股數"))
    except (ValueError, StopIteration):
        log.warning("T86 欄位改版: %s", fields)
        return {}
    return {r[i_code].strip(): _num(r[i_net]) for r in data if _num(r[i_net]) is not None}


def _tpex_3insti(date: dt.date) -> dict[str, float]:
    roc = f"{date.year - 1911}/{date.month:02d}/{date.day:02d}"
    js = _get_json(
        "https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php",
        {"l": "zh-tw", "o": "json", "se": "EW", "t": "D", "d": roc},
    )
    if not js:
        return {}
    rows = js.get("aaData") or (js.get("tables") or [{}])[0].get("data") or []
    out = {}
    for r in rows:
        code = str(r[0]).strip()
        net = _num(r[-1])  # 最後一欄為三大法人買賣超股數合計
        if net is not None:
            out[code] = net
    return out


def fetch_institutional(asof: dt.date | None = None) -> pd.DataFrame:
    """回傳 long format: date, code, net(股)。往回找 INST_LOOKBACK_DAYS 個有資料的交易日。"""
    d = asof or dt.date.today()
    found, rows, tries = 0, [], 0
    while found < INST_LOOKBACK_DAYS and tries < INST_LOOKBACK_DAYS * 2 + 6:
        tries += 1
        if d.weekday() < 5:
            tw, otc = _twse_t86(d), _tpex_3insti(d)
            if tw or otc:
                found += 1
                for k, v in {**tw, **otc}.items():
                    rows.append((pd.Timestamp(d), k, v))
            time.sleep(0.6)  # 對官方站台禮貌限速
        d -= dt.timedelta(days=1)
    return pd.DataFrame(rows, columns=["date", "code", "net"])


# ───────────────────────── 基本面(本益比/股價淨值比/殖利率/月營收年增) ─────────────────────────
def fetch_fundamentals() -> pd.DataFrame:
    """欄位:code, pe, pb, dy, rev_yoy。任何端點失敗只會讓該欄為 NaN,評分時自動排除。"""
    rec: dict[str, dict] = {}

    def put(code, **kw):
        rec.setdefault(str(code).strip(), {}).update({k: v for k, v in kw.items() if v is not None})

    for d in _get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL") or []:
        put(d.get("Code"), pe=_num(d.get("PEratio")), pb=_num(d.get("PBratio")), dy=_num(d.get("DividendYield")))
    for d in _get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis") or []:
        put(d.get("SecuritiesCompanyCode"), pe=_num(d.get("PriceEarningRatio")),
            pb=_num(d.get("PriceBookRatio")), dy=_num(d.get("YieldRatio")))
    for url in ("https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
                "https://openapi.twse.com.tw/v1/opendata/t187ap05_O"):
        for d in _get_json(url) or []:
            put(d.get("公司代號"), rev_yoy=_num(d.get("營業收入-去年同月增減(%)") or d.get("營業收入-去年同月增減百分比")))
    df = pd.DataFrame.from_dict(rec, orient="index")
    df.index.name = "code"
    return df.reset_index()


# ───────────────────────── 歷史 K 線 (yfinance) ─────────────────────────
def fetch_history(universe: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """批次下載日 K,回傳 {code: DataFrame(open,high,low,close,volume)}。"""
    import yfinance as yf

    tickers = {f"{r.code}.TW" if r.market == "上市" else f"{r.code}.TWO": r.code
               for r in universe.itertuples()}
    keys, out = list(tickers), {}
    for i in range(0, len(keys), YF_BATCH):
        batch = keys[i : i + YF_BATCH]
        try:
            df = yf.download(batch, period=HIST_PERIOD, interval="1d", group_by="ticker",
                             auto_adjust=False, threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            log.warning("yfinance batch %d failed: %s", i, e)
            continue
        for t in batch:
            try:
                sub = df[t] if len(batch) > 1 else df
                sub = sub.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
                if len(sub) >= 30:
                    out[tickers[t]] = sub
            except Exception:  # noqa: BLE001
                continue
        log.info("history %d/%d", min(i + YF_BATCH, len(keys)), len(keys))
    return out
