"""策略回測引擎(日線、只做多)。

執行假設(避免偷看未來):
  * 訊號以「當日收盤」確認 → 下一交易日「開盤價」成交。
  * 停損:持有期間任一日最低價 <= 停損價即出場;若開盤已跳空低於停損,以開盤價成交(較差者)。
  * 一字鎖漲停(開高≥前收×1.095 且 高=低)無法買進,該訊號作廢。
  * 成本:買進 = 滑價 + 手續費×折扣;賣出 = 滑價 + 手續費×折扣 + 證交稅。
  * 組合:最多同時持有 N 檔,等權重(以當時總資產/N 配置),同日多檔訊號依 20 日均成交值由大到小。
已知偏誤:股票池只含「目前仍上市櫃」者(倖存者偏差);參數為固定預設值,未做最佳化。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .indicators import atr, cross_up, kd, rsi, sma, to_weekly


@dataclass
class Costs:
    commission: float = 0.001425
    discount: float = 0.6
    tax: float = 0.003
    slippage: float = 0.001

    @property
    def buy(self) -> float:
        return self.slippage + self.commission * self.discount

    @property
    def sell(self) -> float:
        return self.slippage + self.commission * self.discount + self.tax


# ───────────────────────── 策略訊號(回傳 entry, exit 布林陣列,以收盤確認) ─────────────────────────
def sig_ma_cross(df, fast=5, slow=20):
    f, s = sma(df["close"], fast), sma(df["close"], slow)
    return cross_up(f, s).fillna(False).values, cross_up(s, f).fillna(False).values


def sig_weekly_cross(df, fast=5, slow=10):
    wk = to_weekly(df)
    wf, ws = sma(wk["close"], fast), sma(wk["close"], slow)
    up, dn = cross_up(wf, ws).fillna(False), cross_up(ws, wf).fillna(False)
    # 週訊號在「該週最後一個交易日」收盤確認
    last_day = df.index.to_series().resample("W-FRI").last().reindex(wk.index)
    e, x = np.zeros(len(df), bool), np.zeros(len(df), bool)
    pos = {d: i for i, d in enumerate(df.index)}
    for lab, d in last_day.items():
        if pd.isna(d):
            continue
        i = pos[d]
        e[i], x[i] = bool(up[lab]), bool(dn[lab])
    return e, x


def sig_breakout(df, hi=60, lo=20):
    c = df["close"]
    return (c > df["high"].rolling(hi).max().shift(1)).fillna(False).values, \
           (c < df["low"].rolling(lo).min().shift(1)).fillna(False).values


def sig_rsi_reversion(df, buy=30, sell=55):
    r = rsi(df["close"])
    return ((r.shift(1) < buy) & (r >= buy)).fillna(False).values, (r > sell).fillna(False).values


def sig_kd_cross(df, low=30, high=70):
    k, d = kd(df["high"], df["low"], df["close"])
    return (cross_up(k, d) & (k < low)).fillna(False).values, (cross_up(d, k) & (k > high)).fillna(False).values


STRATEGIES = {
    "ma_cross": dict(label="日線黃金交叉 MA5×MA20", fn=sig_ma_cross, desc="MA5 上穿 MA20 買進;MA5 下穿 MA20 賣出"),
    "weekly_cross": dict(label="週線黃金交叉 MA5×MA10", fn=sig_weekly_cross, desc="週線 MA5 上穿 MA10 買進;下穿賣出"),
    "breakout": dict(label="突破 60 日高點", fn=sig_breakout, desc="收盤突破前 60 日高點買進;跌破前 20 日低點賣出"),
    "rsi_rev": dict(label="RSI 超賣反彈", fn=sig_rsi_reversion, desc="RSI 由 30 以下回升至 30 買進;RSI > 55 賣出"),
    "kd_cross": dict(label="KD 低檔黃金交叉", fn=sig_kd_cross, desc="K<30 時 K 上穿 D 買進;K>70 時 K 下穿 D 賣出"),
}
ATR_STOP = 2.0  # 所有策略共用:進場價 − 2×ATR(14) 停損


# ───────────────────────── 單檔模擬 ─────────────────────────
def simulate(df: pd.DataFrame, entry, exit_, costs: Costs, atr_stop: float | None = ATR_STOP,
             max_hold: int | None = None) -> list[dict]:
    o, h, l, c = (df[k].values.astype(float) for k in ("open", "high", "low", "close"))
    vol = df["volume"].values.astype(float)
    a = atr(df["high"], df["low"], df["close"]).values
    n, trades, pos = len(df), [], None
    pend_entry = pend_exit = False

    def close_trade(t, px, reason):
        ret = px * (1 - costs.sell) / (pos["px"] * (1 + costs.buy)) - 1
        trades.append(dict(entry_i=pos["i"], exit_i=t, entry_px=pos["px"], exit_px=px, ret=ret,
                           reason=reason, hold=t - pos["i"], liq=pos["liq"]))

    for t in range(n):
        if pos is None and pend_entry:
            pend_entry = False
            locked = t > 0 and o[t] >= c[t - 1] * 1.095 and h[t] == l[t]
            if not locked and vol[t] > 0 and o[t] > 0:
                ai = a[t - 1] if t > 0 else np.nan
                lo = max(0, t - 20)
                pos = dict(i=t, px=o[t], stop=o[t] - atr_stop * ai if atr_stop and ai == ai else None,
                           liq=float(np.mean(c[lo:t] * vol[lo:t])) if t > lo else 0.0)
        elif pos is not None and pend_exit:
            close_trade(t, o[t], "signal")
            pos, pend_exit = None, False
        if pos is not None and pos["stop"] is not None and l[t] <= pos["stop"]:
            close_trade(t, min(o[t], pos["stop"]), "stop")
            pos, pend_exit = None, False
        if t < n - 1:
            if pos is not None:
                if exit_[t] or (max_hold and t - pos["i"] >= max_hold):
                    pend_exit = True
            elif entry[t]:
                pend_entry = True
    if pos is not None:  # 期末未平倉:以最後收盤結算
        close_trade(n - 1, c[-1], "open")
    return trades


def trade_stats(rets: list[float]) -> dict:
    if not rets:
        return dict(n=0, win=None, avg=None, total=None)
    r = np.array(rets)
    return dict(n=len(r), win=float((r > 0).mean()), avg=float(r.mean()), total=float(np.prod(1 + r) - 1))


# ───────────────────────── 組合模擬 ─────────────────────────
def portfolio(trades_by_code: dict[str, list[dict]], dfs: dict[str, pd.DataFrame], dates: pd.DatetimeIndex,
              costs: Costs, max_positions: int = 10, capital: float = 1_000_000.0):
    closes = pd.DataFrame({k: v["close"] for k, v in dfs.items()}).reindex(dates).ffill()
    didx = {d: i for i, d in enumerate(dates)}
    ent, ex_old, ex_same = defaultdict(list), defaultdict(list), defaultdict(list)
    tr = []
    for code, ts in trades_by_code.items():
        idx = dfs[code].index
        for t in ts:
            rec = dict(id=len(tr), code=code, entry_d=didx[idx[t["entry_i"]]], exit_d=didx[idx[t["exit_i"]]], **{
                k: t[k] for k in ("entry_px", "exit_px", "reason", "liq")})
            tr.append(rec)
            ent[rec["entry_d"]].append(rec["id"])
            (ex_same if rec["entry_d"] == rec["exit_d"] else ex_old)[rec["exit_d"]].append(rec["id"])

    cash, active, done = capital, {}, []
    eq = np.zeros(len(dates)); inv = np.zeros(len(dates))

    def sell(tid, d):
        nonlocal cash
        u = active.pop(tid)
        proceeds = u["units"] * tr[tid]["exit_px"] * (1 - costs.sell)
        cash += proceeds
        done.append(dict(code=tr[tid]["code"], entry=dates[tr[tid]["entry_d"]], exit=dates[d], reason=tr[tid]["reason"],
                         ret=proceeds / u["alloc"] - 1, pnl=proceeds - u["alloc"], hold=d - tr[tid]["entry_d"]))

    for d in range(len(dates)):
        for tid in ex_old.get(d, []):
            if tid in active:
                sell(tid, d)
        cand = sorted(ent.get(d, []), key=lambda i: -tr[i]["liq"])
        for tid in cand:
            if len(active) >= max_positions or cash <= 0:
                break
            mtm = sum(u["units"] * (closes.iloc[d - 1][tr[i]["code"]] if d > 0 else tr[i]["entry_px"]) for i, u in active.items())
            alloc = min(cash, (cash + mtm) / max_positions)
            active[tid] = dict(units=alloc / (tr[tid]["entry_px"] * (1 + costs.buy)), alloc=alloc)
            cash -= alloc
        for tid in ex_same.get(d, []):
            if tid in active:
                sell(tid, d)
        val = sum(u["units"] * (closes.iloc[d][tr[i]["code"]] if closes.iloc[d][tr[i]["code"]] == closes.iloc[d][tr[i]["code"]]
                                else tr[i]["entry_px"]) for i, u in active.items())
        eq[d], inv[d] = cash + val, val
    return pd.Series(eq, index=dates), pd.Series(inv / np.where(eq > 0, eq, 1), index=dates), done


def metrics(eq: pd.Series) -> dict:
    r = eq.pct_change().dropna()
    yrs = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    total = eq.iloc[-1] / eq.iloc[0] - 1
    mdd = float((1 - eq / eq.cummax()).max())
    cagr = (1 + total) ** (1 / yrs) - 1 if total > -1 else -1.0
    vol = float(r.std() * np.sqrt(252)) if len(r) > 1 else 0.0
    return dict(total=float(total), cagr=float(cagr), vol=vol, mdd=mdd,
                sharpe=float(r.mean() / r.std() * np.sqrt(252)) if len(r) > 1 and r.std() > 0 else None,
                calmar=float(cagr / mdd) if mdd > 0 else None)


def yearly(eq: pd.Series) -> dict[str, float]:
    out, prev = {}, eq.iloc[0]
    for y, g in eq.groupby(eq.index.year):
        out[str(y)] = float(g.iloc[-1] / prev - 1)
        prev = g.iloc[-1]
    return out


def _curve(s: pd.Series) -> list:
    w = s.resample("W-FRI").last().dropna()
    return [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (w / s.iloc[0]).items()]


# ───────────────────────── 全部策略 ─────────────────────────
def run_all(universe: pd.DataFrame, hist: dict[str, pd.DataFrame], benchmark: pd.Series | None = None,
            costs: Costs | None = None, max_positions: int = 10, min_bars: int = 250, min_liq: float = 5e6) -> tuple[dict, dict]:
    costs = costs or Costs()
    names = dict(zip(universe["code"], universe["name"]))
    dfs = {}
    for code, df in hist.items():
        d = df.copy()
        d.index = pd.DatetimeIndex(d.index).tz_localize(None)
        if len(d) >= min_bars and (d["close"] * d["volume"]).tail(60).mean() >= min_liq:  # 排除流動性過低標的
            dfs[code] = d
    if not dfs:
        raise RuntimeError("沒有足夠歷史資料可回測")
    dates = pd.DatetimeIndex(sorted(set().union(*[d.index for d in dfs.values()])))

    out = dict(meta=dict(start=dates[0].strftime("%Y-%m-%d"), end=dates[-1].strftime("%Y-%m-%d"), stocks=len(dfs),
                         max_positions=max_positions, atr_stop=ATR_STOP,
                         costs=dict(commission=costs.commission, discount=costs.discount, tax=costs.tax, slippage=costs.slippage),
                         notes=["訊號當日收盤確認、次日開盤成交", "股票池僅含目前仍上市櫃者(倖存者偏差)",
                                "固定預設參數、未最佳化;不含法人籌碼(缺歷史資料)", "過去績效不代表未來"]),
               strategies={})
    per_stock: dict[str, dict] = defaultdict(dict)
    bench = None
    if benchmark is not None:
        b = benchmark.dropna().reindex(dates).ffill().dropna()
        if len(b) > 20:
            bench = b
    for key, st in STRATEGIES.items():
        tbc = {}
        for code, df in dfs.items():
            e, x = st["fn"](df)
            ts = simulate(df, e, x, costs)
            if ts:
                tbc[code] = ts
            s = trade_stats([t["ret"] for t in ts])
            bh = df["close"].iloc[-1] / df["close"].iloc[0] - 1
            per_stock[code][key] = [s["n"], None if s["win"] is None else round(s["win"], 3),
                                    None if s["avg"] is None else round(s["avg"], 4),
                                    None if s["total"] is None else round(s["total"], 4), round(float(bh), 4)]
        eq, expo, done = portfolio(tbc, dfs, dates, costs, max_positions)
        rets = np.array([t["ret"] for t in done]) if done else np.array([])
        pnl = np.array([t["pnl"] for t in done]) if done else np.array([])
        wins, losses = rets[rets > 0], rets[rets <= 0]
        for t in done:
            t["name"] = names.get(t["code"], t["code"])
        top = sorted(done, key=lambda t: t["ret"])
        fmt = lambda t: dict(code=t["code"], name=t["name"], entry=t["entry"].strftime("%Y-%m-%d"),  # noqa: E731
                             exit=t["exit"].strftime("%Y-%m-%d"), ret=round(t["ret"], 4), reason=t["reason"], hold=t["hold"])
        out["strategies"][key] = dict(
            label=st["label"], desc=st["desc"], metrics=metrics(eq), yearly=yearly(eq), curve=_curve(eq),
            trades=dict(n=len(done), win=float((rets > 0).mean()) if len(rets) else None,
                        avg_win=float(wins.mean()) if len(wins) else None, avg_loss=float(losses.mean()) if len(losses) else None,
                        profit_factor=float(pnl[pnl > 0].sum() / -pnl[pnl <= 0].sum()) if (pnl <= 0).any() and pnl[pnl <= 0].sum() < 0 else None,
                        avg_hold=float(np.mean([t["hold"] for t in done])) if done else None,
                        stop_rate=float(np.mean([t["reason"] == "stop" for t in done])) if done else None),
            exposure=float(expo.mean()), best=[fmt(t) for t in top[::-1][:8]], worst=[fmt(t) for t in top[:8]])
    if bench is not None:
        out["benchmark"] = dict(label="加權指數", metrics=metrics(bench), yearly=yearly(bench), curve=_curve(bench))
    return out, dict(per_stock)
