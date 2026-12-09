"""三大法人買賣超的「歷史」資料:增量下載 + 本機快取 + 轉成 日期 × 股票 矩陣(供法人連買研究使用)。

設計重點:
  * 交易日以「價格面板的日期」為準,不自己猜假日。某日兩個市場都抓不到資料 → 視為「缺漏」並在下次續抓,
    不會被當成假日而永遠漏掉(被官方站台限流時回傳空值,和假日看起來一樣,這是最危險的靜默錯誤)。
  * 每個市場分別記錄筆數(inst_status.csv)。某日某市場沒有資料時,該市場的股票在該日是「未知」(NaN),
    不是「0」;連買天數遇到未知就中斷,不會用錯誤的 0 湊出訊號。
  * 時間預算(budget_seconds):用完就存檔離開,下次接著抓(Actions 以 cache 保存進度)。
  * 官方端點的歷史查詢「未在真實環境驗證」(沙箱連不到);解析函式沿用每日建置已在使用的 sources._twse_t86 / _tpex_3insti。
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import sources

log = logging.getLogger("inst_history")

DATA_FILE = "inst_net.csv.gz"        # date, code, net(股)
STATUS_FILE = "inst_status.csv"      # date, twse, tpex(各市場當日筆數)


def _load(cache_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    d, s = cache_dir / DATA_FILE, cache_dir / STATUS_FILE
    data = pd.read_csv(d, dtype={"code": str}, parse_dates=["date"]) if d.exists() else pd.DataFrame(columns=["date", "code", "net"])
    status = pd.read_csv(s, parse_dates=["date"]) if s.exists() else pd.DataFrame(columns=["date", "twse", "tpex"])
    return data, status


def _save(cache_dir: Path, data: pd.DataFrame, status: pd.DataFrame) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    data.to_csv(cache_dir / DATA_FILE, index=False, compression="gzip")
    status.to_csv(cache_dir / STATUS_FILE, index=False)


def update_cache(dates, cache_dir, budget_seconds: float = 3600, sleep: float = 0.6, save_every: int = 25,
                 fetch_twse=None, fetch_tpex=None, clock=time.monotonic) -> dict:
    """補齊 dates(交易日)缺少的資料。fetch_* 可注入(測試用)。回傳 {fetched, skipped, missing, stopped_by_budget}。

    已完整的日期(兩個市場都有資料)不重抓;只有一邊有資料的日期、或兩邊都空的日期,下次會再嘗試。
    """
    fetch_twse = fetch_twse or sources._twse_t86
    fetch_tpex = fetch_tpex or sources._tpex_3insti
    cache_dir = Path(cache_dir)
    data, status = _load(cache_dir)
    done = set(status.loc[(status["twse"] > 0) & (status["tpex"] > 0), "date"])
    want = [pd.Timestamp(d).normalize() for d in dates if pd.Timestamp(d).weekday() < 5]
    todo = [d for d in want if d not in done]
    t0, fetched, stopped = clock(), 0, False
    new_rows, new_status = [], []

    def flush():
        nonlocal data, status, new_rows, new_status
        if not new_status:
            return
        got = {r[0] for r in new_status}
        data = data[~data["date"].isin(got)]
        status = status[~status["date"].isin(got)]
        if new_rows:
            data = pd.concat([data, pd.DataFrame(new_rows, columns=["date", "code", "net"])], ignore_index=True)
        status = pd.concat([status, pd.DataFrame(new_status, columns=["date", "twse", "tpex"])], ignore_index=True)
        _save(cache_dir, data, status)
        new_rows, new_status = [], []

    for k, d in enumerate(todo):
        if clock() - t0 > budget_seconds:
            stopped = True
            break
        py = d.date()
        tw, otc = fetch_twse(py) or {}, fetch_tpex(py) or {}
        new_status.append((d, len(tw), len(otc)))
        for code, v in {**otc, **tw}.items():
            new_rows.append((d, code, v))
        fetched += 1
        if fetched % save_every == 0:
            flush()
        if sleep:
            time.sleep(sleep)
    flush()
    data, status = _load(cache_dir)
    complete = set(status.loc[(status["twse"] > 0) & (status["tpex"] > 0), "date"])
    missing = [d for d in want if d not in complete]
    return dict(fetched=fetched, wanted=len(want), complete=len(want) - len(missing), missing=len(missing),
                stopped_by_budget=stopped)


def build_matrix(cache_dir, dates, codes, market_of: dict[str, str]) -> pd.DataFrame:
    """日期 × 股票的三大法人合計買賣超(股)。

    * 該日該市場有資料、但此股未列出 → 0(當日法人沒有買賣)。
    * 該日該市場沒有資料(缺漏/被限流)→ NaN(未知),不是 0。
    market_of: code → "上市"/"上櫃"。
    """
    data, status = _load(Path(cache_dir))
    dates = pd.DatetimeIndex(dates).normalize()
    wide = data.pivot_table(index="date", columns="code", values="net", aggfunc="last").reindex(index=dates, columns=list(codes))
    st = status.drop_duplicates("date", keep="last").set_index("date").reindex(dates)
    has_tw = (st["twse"].fillna(0) > 0).to_numpy()
    has_otc = (st["tpex"].fillna(0) > 0).to_numpy()
    is_tw = np.array([market_of.get(c) == "上市" for c in wide.columns])
    known = np.where(is_tw[None, :], has_tw[:, None], has_otc[:, None])
    out = wide.fillna(0.0).where(known)
    out.index = pd.DatetimeIndex(dates)
    return out


class InstIncomplete(RuntimeError):
    """法人歷史資料尚未補齊:不可用不完整的資料產生研究結論。再執行一次即可接續下載。"""


def prepare(close: pd.DataFrame, volume: pd.DataFrame, market_of: dict[str, str], cache_dir, years: float = 8.0,
            budget_seconds: float = 5400, min_coverage: float = 0.97, **fetch_kw):
    """把價格面板裁成最近 years 年,補齊這段期間的法人資料,回傳 (close, volume, 法人矩陣, 資訊)。

    補齊的交易日比例 < min_coverage → 丟出 InstIncomplete(進度已存檔,下次接著抓)。
    """
    start = close.index[-1] - pd.DateOffset(years=years)
    close, volume = close.loc[close.index >= start], volume.loc[volume.index >= start]
    info = update_cache(close.index, cache_dir, budget_seconds=budget_seconds, **fetch_kw)
    info["coverage"] = info["complete"] / max(info["wanted"], 1)
    info["years"] = years
    if info["coverage"] < min_coverage:
        raise InstIncomplete(f"法人資料完整 {info['complete']}/{info['wanted']} 個交易日({info['coverage']:.1%}),"
                             f"低於門檻 {min_coverage:.0%};進度已保存,請再執行一次以接續下載。")
    return close, volume, build_matrix(cache_dir, close.index, close.columns, market_of), info
