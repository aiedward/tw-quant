"""個股動能輪動研究框架(只做多、不用槓桿)。

目標檢驗:策略的「樣本外」年化報酬 ≥ 基準的 2 倍,且最大回撤不高於基準。
基準 = 同一股票池「起始等權重、之後不再調整」的買進持有(另報告「每月再平衡等權重」作為更嚴格的參考)。

設計重點(都是為了避免自欺):
  * 訊號日收盤決策、**隔日收盤**成交(LAG=1),成本沿用 backtest.Costs(手續費、證交稅、滑價)。
  * 所有參數組合共用同一個起始日,績效才可比;
  * **Walk-forward**:每一折只用訓練期選參數,在沒看過的測試期評估,再把測試期串接成樣本外曲線;
  * 同時評估「事先固定、不調參」的參數組(降低資料挖掘空間);
  * 區塊自助法(block bootstrap)估計「達標」的機率,不只看點估計;
  * 已知偏誤:股票池僅含目前仍上市櫃者(倖存者偏差);調整價格若有誤會污染動能(單日報酬超過 35% 者視為資料錯誤,以「因果式」方式歸零,不使用未來資訊)。
"""
from __future__ import annotations

import itertools
import json
import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .backtest import Costs

TRADING_DAYS = 252
LAG = 1              # 訊號日收盤決策、隔日收盤成交
MIN_START = 300      # 所有組合共用的起始索引(需 ≥ 最大回看 + 均線長度)
REGIME_MA = 200


@dataclass(frozen=True)
class Params:
    lookback: int = 120     # 動能回看天數
    skip: int = 10          # 跳過最近 N 天(避開短期反轉)
    top_n: int = 20         # 持股檔數(等權重)
    rebalance: int = 21     # 再平衡間隔(交易日)
    regime: bool = True     # 市場寬度濾網:等權重指數低於 200 日均線 → 全數轉現金
    vol_adj: bool = False   # 動能除以波動(風險調整動能)
    family: str = "mom"     # mom 動能 / rev 短期反轉 / lowvol 低波動 / high52 52 週高點 / combo 動能+低波動 / timing 全市場擇時 / inst 法人連買
    min_streak: int = 0     # 僅 inst 使用:三大法人合計「連續買超」至少幾天才納入;lookback = 計算買超強度的天數

    def label(self) -> str:
        if self.family == "timing":
            return f"timing-R{self.rebalance}"
        pre = "" if self.family == "mom" else f"{self.family}-"
        if self.family == "inst":
            return f"inst-L{self.lookback}-K{self.min_streak}-N{self.top_n}-R{self.rebalance}-{'regime' if self.regime else 'noreg'}"
        return f"{pre}L{self.lookback}-S{self.skip}-N{self.top_n}-R{self.rebalance}-{'regime' if self.regime else 'noreg'}{'-vol' if self.vol_adj else ''}"


# 事先固定的參數組(依文獻慣例選定,不用本專案資料調參)
PREREGISTERED = Params(lookback=120, skip=10, top_n=20, rebalance=21, regime=True, vol_adj=False)

DEFAULT_GRID = [Params(l, s, n, r, g, v) for l, s, n, r, g, v in itertools.product(
    (40, 60, 120, 180, 250), (0, 10, 20), (5, 10, 20, 30), (10, 21, 42), (False, True), (False, True)) if s < l]


def _grid(family, lookbacks, skips, tops, rebs, regimes=(False, True)):
    return [Params(l, sk, n, r, g, False, family) for l, sk, n, r, g in itertools.product(lookbacks, skips, tops, rebs, regimes)]


FAMILY_GRIDS = {
    "mom": DEFAULT_GRID,
    "rev": _grid("rev", (5, 10, 21), (0,), (10, 20, 30), (5, 10, 21)),
    "lowvol": _grid("lowvol", (60, 120, 250), (0,), (20, 30, 50), (21, 42, 63)),
    "high52": _grid("high52", (252,), (0, 10), (10, 20, 30), (21, 42)),
    "combo": _grid("combo", (60, 120, 250), (0, 10), (10, 20, 30), (21, 42)),
    "timing": [Params(120, 0, 1, r, True, False, "timing") for r in (5, 10, 21)],
    "inst": [Params(l, 0, n, r, g, False, "inst", k) for l, k, n, r, g in itertools.product(
        (5, 10, 20), (3, 5), (10, 20, 30), (5, 10, 21), (False, True))],
}
FAMILY_NAMES = {"mom": "個股動能", "rev": "短期反轉", "lowvol": "低波動", "high52": "52 週高點", "combo": "動能+低波動", "timing": "全市場擇時", "inst": "法人連買"}
# 事先固定的參數(依文獻慣例,不用本專案資料調參);必須在各自的網格內
PREREGISTERED_BY_FAMILY = {
    "mom": PREREGISTERED,
    "rev": Params(21, 0, 20, 21, True, False, "rev"),
    "lowvol": Params(120, 0, 30, 42, True, False, "lowvol"),
    "high52": Params(252, 0, 20, 21, True, False, "high52"),
    "combo": Params(120, 10, 20, 21, True, False, "combo"),
    "timing": Params(120, 0, 1, 21, True, False, "timing"),
    "inst": Params(10, 0, 20, 10, True, False, "inst", 3),   # 連買 3 天 = 本專案選股器既有定義;其餘依慣例,不用資料調參
}


# ───────────────────────── 資料面板 ─────────────────────────
class Panel:
    """日期 × 股票的調整後收盤價與可交易性遮罩。"""

    def __init__(self, close: pd.DataFrame, volume: pd.DataFrame | None = None,
                 min_dollar_vol: float = 2e7, max_abs_ret: float = 0.35, inst: pd.DataFrame | None = None):
        close = close.sort_index().astype(float)
        ret = close.pct_change(fill_method=None)
        glitch = ret.abs() > max_abs_ret                           # 台股單日漲跌幅上限 ±10%,超過 35% 視為資料錯誤(分割/權息未還原等)
        # 因果式修補:該日報酬視為 0,只調整「該日之後」的價格水準;過去的價格與決策完全不受未來影響
        # (不可因為「未來」出現異常,就把整檔股票從過去的投資範圍剔除,那會洩漏未來資訊)
        factor = (1 + ret.where(glitch)).fillna(1.0).cumprod()
        close = close / factor
        self.repaired_glitches = int(glitch.to_numpy().sum())
        self.dates = close.index
        self.codes = list(close.columns)
        self.px = close.ffill().to_numpy()
        self.ret = pd.DataFrame(self.px, index=close.index).pct_change().to_numpy()
        listed = close.notna().to_numpy()
        self.vol = None
        self.inst_net = None
        if inst is not None:     # 三大法人合計買賣超(股);NaN = 當日資料未知(缺漏),不是 0
            if volume is None:
                raise ValueError("法人連買需要成交量(用來把買超換算成占成交量的比例)")
            self.inst_net = inst.reindex(index=close.index, columns=close.columns).to_numpy(dtype=float)
        if volume is not None:
            vol = volume.reindex(index=close.index, columns=close.columns)
            self.vol = vol.to_numpy(dtype=float)
            dv = (close * vol).rolling(60, min_periods=40).mean().to_numpy()
            liquid = np.nan_to_num(dv, nan=0.0) >= min_dollar_vol
        else:
            liquid = np.ones_like(listed, dtype=bool)
        self.eligible = listed & liquid
        self._cache: dict = {}
        T = len(self.dates)
        if T <= MIN_START + 2 * TRADING_DAYS:
            raise ValueError(f"歷史太短({T} 天),至少需要 {MIN_START + 2 * TRADING_DAYS} 天")
        # 等權重指數(市場寬度濾網用)
        r = np.where(self.eligible, np.nan_to_num(self.ret), np.nan)
        cnt = (~np.isnan(r)).sum(axis=1)
        idx_ret = np.where(cnt > 0, np.nansum(r, axis=1) / np.maximum(cnt, 1), 0.0)
        idx = np.cumprod(1 + np.nan_to_num(idx_ret))
        ma = pd.Series(idx).rolling(REGIME_MA).mean().to_numpy()
        self.regime_on = np.nan_to_num(idx > ma, nan=0).astype(bool)
        self.start_idx = MIN_START

    def _inst_score(self, p: "Params", key: tuple) -> np.ndarray:
        """法人連買:三大法人合計「連續買超」天數 ≥ min_streak 才有分數;分數 = 近 lookback 日買超股數 / 同期成交量(越大越強)。

        第 i 日的分數只用到 ≤ i 日的資料(法人資料當晚公布,策略隔日收盤才成交)。
        資料未知(NaN)的日子,連買天數歸零,且強度為 NaN(整段視窗內有未知就不給分數)。
        """
        if self.inst_net is None:
            raise ValueError("未提供法人資料,無法計算 inst 策略族")
        net = self.inst_net
        streak = np.zeros_like(net)
        run = np.zeros(net.shape[1])
        for t in range(net.shape[0]):
            run = np.where(net[t] > 0, run + 1, 0.0)    # NaN > 0 為 False → 連買中斷
            streak[t] = run
        L = p.lookback
        num = pd.DataFrame(net).rolling(L, min_periods=L).sum().to_numpy()
        den = pd.DataFrame(self.vol).rolling(L, min_periods=L).sum().to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(den > 0, num / den, np.nan)
        sc = np.where(streak >= p.min_streak, ratio, np.nan)
        self._cache[key] = sc
        return sc

    @staticmethod
    def score_key(p: "Params") -> tuple:
        return (p.family, p.lookback, p.skip, p.vol_adj, p.min_streak)

    def score(self, p: "Params") -> np.ndarray:
        """各策略族的分數矩陣(日期 × 股票);分數越高越想持有。只使用「當日以前」的資料。"""
        key = self.score_key(p)
        if key in self._cache:
            return self._cache[key]
        px, ret, L, S = pd.DataFrame(self.px), pd.DataFrame(self.ret), p.lookback, p.skip
        elig = pd.DataFrame(self.eligible)

        def momentum():
            m = px.shift(S) / px.shift(L) - 1
            return m / ret.rolling(L).std().shift(S).replace(0, np.nan) if p.vol_adj else m

        def lowvol():                       # 波動越低分數越高;波動近 0(價格停滯)視為無效,避免挑到殭屍股
            v = ret.rolling(L).std().shift(S)
            return -(v.where(v > 1e-4))

        if p.family == "inst":
            return self._inst_score(p, key)
        if p.family == "mom":
            sc = momentum()
        elif p.family == "rev":             # 過去報酬越差分數越高(買輸家)
            sc = -(px.shift(S) / px.shift(L) - 1)
        elif p.family == "lowvol":
            sc = lowvol()
        elif p.family == "high52":          # 越接近 L 日高點分數越高
            sc = px.shift(S) / px.rolling(L).max().shift(S)
        elif p.family == "combo":           # 動能與低波動的橫斷面排名平均(只在可交易股票之間排名)
            sc = (momentum().where(elig).rank(axis=1, pct=True) + lowvol().where(elig).rank(axis=1, pct=True)) / 2
        else:
            raise ValueError(f"未知的策略族: {p.family}")
        self._cache[key] = sc.to_numpy()
        return self._cache[key]


# ───────────────────────── 模擬引擎 ─────────────────────────
def simulate(P: Panel, target_fn, rebalance_idx: list[int], costs: Costs) -> tuple[pd.Series, float]:
    """依目標權重函式模擬。回傳 (每日報酬 Series [自第一次成交日起], 平均單次換手率)。

    target_fn(i) 以「第 i 日收盤前可得資訊」給出目標權重(總和 ≤ 1,餘為現金);於 i+LAG 日收盤成交。
    """
    px, T, N = P.px, len(P.dates), P.px.shape[1]
    r = np.zeros(T)
    w = np.zeros(N)
    cash, j_prev, turns = 1.0, None, []

    def run_segment(j_from: int, j_to: int):
        """以現有持股累積 (j_from, j_to] 的報酬,回傳 (漂移後權重, 現金權重)。"""
        sel = np.nonzero(w)[0]
        if sel.size:
            rel = px[j_from + 1: j_to + 1][:, sel] / px[j_from, sel]
            V = cash + rel @ w[sel]
        else:
            rel, V = None, np.full(j_to - j_from, cash)
        r[j_from + 1: j_to + 1] = V / np.concatenate(([1.0], V[:-1])) - 1
        drift = np.zeros(N)
        if sel.size:
            drift[sel] = w[sel] * rel[-1] / V[-1]
        return drift, cash / V[-1]

    for i in rebalance_idx:
        j = i + LAG
        if j >= T:
            break
        if j_prev is not None and j > j_prev:
            w_drift, _ = run_segment(j_prev, j)
        else:
            w_drift = np.zeros(N)
        w_new = target_fn(i)
        buys, sells = np.clip(w_new - w_drift, 0, None).sum(), np.clip(w_drift - w_new, 0, None).sum()
        cost = buys * costs.buy + sells * costs.sell
        r[j] = (1 + r[j]) * (1 - cost) - 1 if j_prev is not None else -cost
        turns.append(buys + sells)
        w, cash, j_prev = w_new, 1.0 - w_new.sum(), j
    if j_prev is not None and j_prev < T - 1:
        run_segment(j_prev, T - 1)
    start = rebalance_idx[0] + LAG
    return pd.Series(r[start:], index=P.dates[start:]), (float(np.mean(turns)) if turns else 0.0)


def strategy_target(P: Panel, p: Params):
    N = P.px.shape[1]
    if p.family == "timing":            # 全部可交易股票等權重;市場趨勢轉弱時全數轉現金(主要用來降低回撤)
        def timing(i: int) -> np.ndarray:
            w = np.zeros(N)
            ok = np.nonzero(P.eligible[i])[0]
            if ok.size >= 5 and (not p.regime or P.regime_on[i]):
                w[ok] = 1.0 / ok.size
            return w
        return timing
    score = P.score(p)

    def fn(i: int) -> np.ndarray:
        w = np.zeros(N)
        if p.regime and not P.regime_on[i]:
            return w
        s = score[i]
        ok = np.nonzero(P.eligible[i] & np.isfinite(s))[0]
        if ok.size < max(5, p.top_n // 2):
            return w
        k = min(p.top_n, ok.size)
        top = ok[np.argpartition(-s[ok], k - 1)[:k]]
        w[top] = 1.0 / p.top_n
        return w
    return fn


def run_strategy(P: Panel, p: Params, costs: Costs, start_idx: int | None = None):
    i0 = P.start_idx if start_idx is None else start_idx
    idx = list(range(i0, len(P.dates) - LAG - 1, p.rebalance))
    return simulate(P, strategy_target(P, p), idx, costs)


def run_benchmark(P: Panel, costs: Costs, start_idx: int | None = None, rebalance: int | None = None):
    """等權重買進持有。rebalance=None → 起始等權重後不再調整;否則每 N 日再平衡。"""
    i0 = P.start_idx if start_idx is None else start_idx
    N = P.px.shape[1]

    def fn(i: int) -> np.ndarray:
        ok = np.nonzero(P.eligible[i])[0]
        w = np.zeros(N)
        if ok.size:
            w[ok] = 1.0 / ok.size
        return w
    idx = [i0] if rebalance is None else list(range(i0, len(P.dates) - LAG - 1, rebalance))
    return simulate(P, fn, idx, costs)


# ───────────────────────── 績效與檢定 ─────────────────────────
def metrics(r) -> dict:
    r = np.asarray(r, float)
    eq = np.cumprod(1 + r)
    years = max(len(r) / TRADING_DAYS, 1e-9)
    total = eq[-1] - 1
    cagr = eq[-1] ** (1 / years) - 1 if eq[-1] > 0 else -1.0
    mdd = float((1 - eq / np.maximum.accumulate(eq)).max())
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return dict(cagr=float(cagr), total=float(total), mdd=mdd, vol=float(sd * math.sqrt(TRADING_DAYS)),
                sharpe=float(r.mean() / sd * math.sqrt(TRADING_DAYS)) if sd > 0 else None, years=float(years))


def criteria(ms: dict, mb: dict, ratio_target: float = 2.0) -> dict:
    ok_ret = mb["cagr"] > 0 and ms["cagr"] >= ratio_target * mb["cagr"]   # 基準報酬 ≤ 0 時「2 倍」無定義,不算達標
    ok_dd = ms["mdd"] <= mb["mdd"]
    return dict(ratio=(ms["cagr"] / mb["cagr"]) if mb["cagr"] > 0 else None, ok_return=bool(ok_ret), ok_drawdown=bool(ok_dd),
                pass_point=bool(ok_ret and ok_dd))


def evaluate(s, b, n_boot: int = 1000, block: int = 21, seed: int = 0, ratio_target: float = 2.0) -> dict:
    """策略 s 對基準 b 的評估(同長度的每日報酬)。含區塊自助法。"""
    s, b = np.asarray(s, float), np.asarray(b, float)
    assert len(s) == len(b) and len(s) > block * 4, "序列長度不足或不一致"
    ms, mb = metrics(s), metrics(b)
    out = dict(strategy=ms, benchmark=mb, **criteria(ms, mb, ratio_target))
    n, nb = len(s), math.ceil(len(s) / block)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(n_boot, nb))
    idx = ((starts[:, :, None] + np.arange(block)) % n).reshape(n_boot, -1)[:, :n]
    years = n / TRADING_DAYS
    res = {}
    for name, x in (("s", s), ("b", b)):
        eq = np.cumprod(1 + x[idx], axis=1)
        res[name] = (np.where(eq[:, -1] > 0, np.abs(eq[:, -1]) ** (1 / years) - 1, -1.0),
                     (1 - eq / np.maximum.accumulate(eq, axis=1)).max(axis=1))
    cs, ds = res["s"]
    cb, db = res["b"]
    excess = cs - cb
    out["bootstrap"] = dict(
        prob_return_ok=float(np.mean((cb > 0) & (cs >= ratio_target * cb))),
        prob_pass=float(np.mean((cb > 0) & (cs >= ratio_target * cb) & (ds <= db))),
        excess_cagr_p05=float(np.percentile(excess, 5)), excess_cagr_median=float(np.median(excess)),
        p_value_excess_le_0=float(np.mean(excess <= 0)))
    # 「通過」= 點估計達標 且 超額年化報酬在 95% 單尾信賴下為正
    out["pass_confident"] = bool(out["pass_point"] and out["bootstrap"]["excess_cagr_p05"] > 0)
    return out


# ───────────────────────── Walk-forward ─────────────────────────
def pick_best(series: dict[Params, pd.Series], bench: pd.Series, a: int, b: int) -> Params:
    """在訓練期 [a, b) 選參數:最大回撤不高於基準者中取最高年化;若無,取回撤最小者。"""
    mb = metrics(bench.iloc[a:b])
    rows = [(p, metrics(s.iloc[a:b])) for p, s in series.items()]
    ok = [(p, m) for p, m in rows if m["mdd"] <= mb["mdd"]]
    return max(ok, key=lambda x: x[1]["cagr"])[0] if ok else min(rows, key=lambda x: x[1]["mdd"])[0]


def walk_forward(P: Panel, grid: list[Params], costs: Costs | None = None, train_years: float = 4.0, test_years: float = 1.0,
                 n_boot: int = 1000, seed: int = 0, preregistered: Params = PREREGISTERED) -> dict:
    costs = costs or Costs()
    series: dict[Params, pd.Series] = {}
    key = Panel.score_key
    for k, grp in itertools.groupby(sorted(set(grid) | {preregistered}, key=key), key=key):
        for p in grp:
            series[p] = run_strategy(P, p, costs)[0]
        P._cache.pop(k, None)     # 真實資料約 3,700 日 × 1,800 檔,訊號矩陣用完即丟,避免記憶體累積
    ref = series[preregistered]
    bench_full, _ = run_benchmark(P, costs)
    n, tr, te = len(ref), int(train_years * TRADING_DAYS), int(test_years * TRADING_DAYS)
    folds, oos_parts, a = [], [], 0
    while a + tr + te <= n:
        p_best = pick_best({p: series[p] for p in grid}, bench_full, a, a + tr)
        test = series[p_best].iloc[a + tr: a + tr + te]
        folds.append(dict(train=[str(ref.index[a].date()), str(ref.index[a + tr - 1].date())],
                          test=[str(test.index[0].date()), str(test.index[-1].date())], params=asdict(p_best), label=p_best.label(),
                          train_cagr=metrics(series[p_best].iloc[a:a + tr])["cagr"], test_cagr=metrics(test)["cagr"]))
        oos_parts.append(test)
        a += te
    if not oos_parts:
        raise ValueError("歷史不足以做 walk-forward(訓練期+測試期)")
    oos = pd.concat(oos_parts)
    oos_start = P.dates.get_loc(oos.index[0])
    cut = len(oos)
    bench_oos, _ = run_benchmark(P, costs, start_idx=oos_start - LAG)
    bench_oos = bench_oos.reindex(oos.index).fillna(0.0)
    bench_rb, _ = run_benchmark(P, costs, start_idx=oos_start - LAG, rebalance=21)
    bench_rb = bench_rb.reindex(oos.index).fillna(0.0)
    fixed = series[preregistered].reindex(oos.index).fillna(0.0)

    full = {p: metrics(s) for p, s in series.items()}
    mb_full = metrics(bench_full)
    n_pass_is = sum(1 for m in full.values() if criteria(m, mb_full)["pass_point"])
    return dict(
        folds=folds,
        oos_period=[str(oos.index[0].date()), str(oos.index[-1].date())], oos_days=cut,
        walk_forward=evaluate(oos.to_numpy(), bench_oos.to_numpy(), n_boot, seed=seed),
        walk_forward_vs_rebalanced_benchmark=evaluate(oos.to_numpy(), bench_rb.to_numpy(), n_boot, seed=seed),
        preregistered=dict(params=asdict(preregistered), label=preregistered.label(),
                           oos=evaluate(fixed.to_numpy(), bench_oos.to_numpy(), n_boot, seed=seed)),
        in_sample=dict(n_params=len(full), n_pass_point=n_pass_is, benchmark=mb_full,
                       best_cagr=max(m["cagr"] for m in full.values())),
        data=dict(stocks=len(P.codes), repaired_glitches=P.repaired_glitches, days=len(P.dates),
                  start=str(P.dates[0].date()), end=str(P.dates[-1].date())),
        costs=dict(buy=costs.buy, sell=costs.sell),
    )


def default_families(P: Panel) -> list[str]:
    """沒有指定時要比較的策略族:inst(法人連買)只有在面板帶有法人資料時才納入,不會因缺資料而默默跳過或報錯。"""
    return [f for f in FAMILY_GRIDS if f != "inst" or P.inst_net is not None]


def walk_forward_families(P: Panel, families: list[str] | None = None, costs: Costs | None = None, train_years: float = 4.0,
                         test_years: float = 1.0, n_boot: int = 1000, seed: int = 0, small: bool = False) -> dict:
    """對多個策略族各做一次 walk-forward,用同一把尺(同基準、同成本、同判定)比較。

    比較的族數 K 越多,「碰巧有一個過關」的機率越高:報告提供 Bonferroni 校正後的 p 值(p × K)。
    """
    fams = families or default_families(P)
    unknown = [f for f in fams if f not in FAMILY_GRIDS]
    if unknown:
        raise ValueError(f"未知的策略族: {unknown}")
    if "inst" in fams and P.inst_net is None:
        raise ValueError("要比較 inst(法人連買)必須提供法人資料")
    out = {}
    for f in fams:
        grid = FAMILY_GRIDS[f]
        if small and f == "mom":
            grid = [g for g in grid if g.rebalance == 21 and g.top_n in (10, 20) and not g.vol_adj]
        out[f] = walk_forward(P, grid, costs, train_years, test_years, n_boot, seed, PREREGISTERED_BY_FAMILY[f])
    K = len(fams)
    for f in fams:
        wf = out[f]["walk_forward"]
        wf["bonferroni_p"] = min(1.0, wf["bootstrap"]["p_value_excess_le_0"] * K)
    return dict(families=out, n_families=K)


# ───────────────────────── 合成資料(框架自我檢驗用) ─────────────────────────
def make_synthetic_panel(n_stocks: int = 150, n_days: int = 2300, alpha: float = 0.0, seed: int = 0, rho: float = 0.995,
                         reversal: float = 0.0, lowvol_alpha: float = 0.0):
    """alpha = 個股持續性超額報酬(日)的橫斷面標準差。0 = 虛無假設(沒有任何動能)。

    每檔股票有緩慢變動的潛在漂移 a_i,t(AR(1),rho 接近 1),過去報酬因此能預測未來報酬。
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-11-27", periods=n_days)
    m = rng.normal(0.0003, 0.010, n_days)
    beta = rng.uniform(0.6, 1.4, n_stocks)
    sig = rng.uniform(0.012, 0.03, n_stocks)
    a = np.zeros((n_days, n_stocks))
    if alpha > 0:
        s_eps = alpha * math.sqrt(1 - rho ** 2)
        a[0] = rng.normal(0, alpha, n_stocks)
        for t in range(1, n_days):
            a[t] = rho * a[t - 1] + rng.normal(0, s_eps, n_stocks)
    idio = sig * rng.normal(0, 1, (n_days, n_stocks))           # 抽樣順序與舊版一致(既有測試的資料不變)
    if reversal > 0:                                              # 短期反轉:過去 10 日的個股報酬會在之後被部分回吐
        ri = np.zeros_like(idio)
        for t in range(n_days):
            ri[t] = idio[t] - (reversal * ri[max(0, t - 10):t].mean(axis=0) if t > 0 else 0.0)
        idio = ri
    drift = -lowvol_alpha * (sig - sig.mean())                    # 低波動溢酬:波動越低的股票,漂移越高
    r = beta * m[:, None] + a + drift + idio
    r = np.clip(r, -0.2, 0.2)
    close = pd.DataFrame(100 * np.cumprod(1 + r, axis=0), index=idx, columns=[f"S{i:04d}" for i in range(n_stocks)])
    volume = pd.DataFrame(rng.lognormal(13, 0.3, (n_days, n_stocks)), index=idx, columns=close.columns)
    return close, volume


def inst_sanity(P: Panel) -> dict:
    """真實資料的健全性檢查:法人買超占成交量比例,與「同日」「次日」報酬的橫斷面 Spearman 相關(逐日平均)。

    法人買超的日子股價通常上漲,真實資料的同日相關應明顯 > 0;若接近 0,代表欄位、單位或日期對齊可能有誤,
    此時策略結果不可信。次日相關是預測力,通常遠小於同日。
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(P.vol > 0, P.inst_net / P.vol, np.nan)
    X = pd.DataFrame(np.where(P.eligible, ratio, np.nan)).rank(axis=1)
    Y = pd.DataFrame(np.where(P.eligible, P.ret, np.nan)).rank(axis=1)
    same = X.corrwith(Y, axis=1).iloc[MIN_START:]
    nxt = X.iloc[:-1].reset_index(drop=True).corrwith(Y.iloc[1:].reset_index(drop=True), axis=1).iloc[MIN_START:]
    return dict(same_day=float(same.mean()), next_day=float(nxt.mean()), days=int(same.notna().sum()))


def make_synthetic_inst(close: pd.DataFrame, volume: pd.DataFrame, predictive: float = 0.0, chasing: float = 0.0,
                        seed: int = 0, horizon: int = 5) -> pd.DataFrame:
    """合成「三大法人合計買賣超(股)」。noise 是和報酬無關的買賣超;

    predictive > 0:法人「知道未來」,買超與之後 horizon 日的相對報酬正相關(有真實資訊優勢的世界);
    chasing > 0:法人「追價」,買超與過去 horizon 日的相對報酬正相關,但對未來沒有預測力(最常見的現實疑慮:連買只是動能的影子)。
    """
    rng = np.random.default_rng(seed)

    def z(x: pd.DataFrame) -> pd.DataFrame:
        x = x.sub(x.mean(axis=1), axis=0)
        return (x / x.std().replace(0, 1)).fillna(0.0)
    fwd = close.shift(-horizon) / close - 1
    past = close / close.shift(horizon) - 1
    noise = pd.DataFrame(rng.normal(0, 1, close.shape), index=close.index, columns=close.columns)
    return (0.05 * noise + predictive * z(fwd) + chasing * z(past)) * volume


# ───────────────────────── 報告 ─────────────────────────
def render_families_report(res: dict, title: str = "策略族比較研究報告") -> str:
    def pct(x):
        return "—" if x is None else f"{x * 100:.1f}%"

    def mult(x):
        return "—" if x is None else f"{x:.2f}x"
    fams = res["families"]
    first = next(iter(fams.values()))
    d, K = first["data"], res["n_families"]
    bm = first["walk_forward"]["benchmark"]
    L = [f"# {title}", "", f"資料:{d['stocks']} 檔(因果式修補單日異常報酬 {d['repaired_glitches']} 筆),{d['start']} ~ {d['end']}。",
         f"樣本外期間:{first['oos_period'][0]} ~ {first['oos_period'][1]}({first['oos_days']} 個交易日)。"]
    if res.get("inst_info"):
        ii = res["inst_info"]
        L.append(f"法人資料:{ii['complete']}/{ii['wanted']} 個交易日完整({ii['coverage']:.1%});缺漏日的法人資料視為「未知」,連買會中斷、不會當成 0。")
        if ii.get("sanity"):
            sn = ii["sanity"]
            L.append(f"法人資料健全性:買超強度與「同日」報酬的橫斷面相關 {sn['same_day']:+.3f}、與「次日」報酬 {sn['next_day']:+.3f}({sn['days']} 日平均)。"
                     "同日相關應明顯 > 0;接近 0 代表欄位/單位/日期可能有誤,法人策略結果不可信。")
    L += ["基準:本股票池起始等權重、之後不再調整的買進持有。成本:買 {:.3f}%、賣 {:.3f}%(含證交稅與滑價)。".format(first["costs"]["buy"] * 100, first["costs"]["sell"] * 100),
         f"判定標準(未更動):樣本外年化 ≥ 基準 2 倍({pct(2 * bm['cagr'])}),且最大回撤 ≤ 基準({pct(bm['mdd'])})。", "",
         "## 各策略族的樣本外結果(Walk-forward:每折只用訓練期選參數)", "",
         "| 策略族 | 年化 | 最大回撤 | Sharpe | Calmar | 對基準倍數 | 對每月再平衡倍數 | 點估計達標 | 校正後 p 值 | 樣本內達標組數 | 事先固定參數倍數 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for f, r in fams.items():
        w = r["walk_forward"]
        ms = w["strategy"]
        calmar = ms["cagr"] / ms["mdd"] if ms["mdd"] > 0 else None
        L.append(f"| {FAMILY_NAMES.get(f, f)} | {pct(ms['cagr'])} | {pct(ms['mdd'])} | {'—' if ms['sharpe'] is None else f'{ms['sharpe']:.2f}'} | "
                 f"{'—' if calmar is None else f'{calmar:.2f}'} | {mult(w['ratio'])} | {mult(r['walk_forward_vs_rebalanced_benchmark']['ratio'])} | "
                 f"{'是' if w['pass_point'] else '否'} | {w['bonferroni_p']:.3f} | {r['in_sample']['n_pass_point']}/{r['in_sample']['n_params']} | "
                 f"{mult(r['preregistered']['oos']['ratio'])} |")
    bs = bm["sharpe"]
    L += [f"| **基準:買進持有** | {pct(bm['cagr'])} | {pct(bm['mdd'])} | {'—' if bs is None else f'{bs:.2f}'} | "
          f"{'—' if bm['mdd'] <= 0 else f'{bm['cagr'] / bm['mdd']:.2f}'} | 1.00x | | | | | |", "",
          f"**多重比較提醒**:共比較 {K} 個策略族、{sum(r['in_sample']['n_params'] for r in fams.values())} 組參數。比較越多,碰巧有一個過關的機率越高;"
          "「校正後 p 值」= 超額年化報酬 ≤ 0 的機率 × 族數(越小越可信)。「樣本內達標組數」是資料挖掘的警示,不是成績。", ""]
    for f, r in fams.items():
        L += [f"### {FAMILY_NAMES.get(f, f)}:各折所選參數", "", "| 測試期 | 所選參數 | 訓練期年化 | 測試期年化 |", "|---|---|---|---|"]
        for fo in r["folds"]:
            L.append(f"| {fo['test'][0]} ~ {fo['test'][1]} | `{fo['label']}` | {pct(fo['train_cagr'])} | {pct(fo['test_cagr'])} |")
        L.append("")
    L.append("> 已知偏誤:股票池只含目前仍上市櫃者(倖存者偏差);結果不代表未來。")
    return "\n".join(L)


def render_report(res: dict, title: str = "動能輪動研究報告") -> str:
    def pct(x):
        return "—" if x is None else f"{x * 100:.1f}%"
    wf, fx = res["walk_forward"], res["preregistered"]["oos"]
    d = res["data"]
    L = [f"# {title}", "", f"資料:{d['stocks']} 檔(因果式修補單日異常報酬 {d['repaired_glitches']} 筆),{d['start']} ~ {d['end']}。",
         f"樣本外期間:{res['oos_period'][0]} ~ {res['oos_period'][1]}({res['oos_days']} 個交易日)。",
         "基準:本股票池起始等權重、之後不再調整的買進持有。成本:買 {:.3f}%、賣 {:.3f}%(含證交稅與滑價)。".format(res["costs"]["buy"] * 100, res["costs"]["sell"] * 100), "",
         "## 樣本外結果", "", "| | 年化報酬 | 最大回撤 | 倍數 | 點估計達標 | 區間信心達標 | 達標機率(自助法) |", "|---|---|---|---|---|---|---|"]
    for name, e in (("Walk-forward(每折用訓練期選參數)", wf), (f"事先固定參數 {res['preregistered']['label']}", fx)):
        ratio = e["ratio"]
        L.append(f"| {name} | {pct(e['strategy']['cagr'])} | {pct(e['strategy']['mdd'])} | {'—' if ratio is None else f'{ratio:.2f}x'} | "
                 f"{'是' if e['pass_point'] else '否'} | {'是' if e['pass_confident'] else '否'} | {pct(e['bootstrap']['prob_pass'])} |")
    L += [f"| 基準:買進持有 | {pct(wf['benchmark']['cagr'])} | {pct(wf['benchmark']['mdd'])} | 1.00x | | | |", "",
          f"對照:每月再平衡等權重基準的年化為 {pct(res['walk_forward_vs_rebalanced_benchmark']['benchmark']['cagr'])}"
          f"(策略倍數 {res['walk_forward_vs_rebalanced_benchmark']['ratio'] and round(res['walk_forward_vs_rebalanced_benchmark']['ratio'], 2)}x)。", "",
          "## 資料挖掘提醒", "",
          f"樣本內(全期間){res['in_sample']['n_params']} 組參數中,有 **{res['in_sample']['n_pass_point']}** 組在點估計上達標。"
          "若挑樣本內最佳的一組,樣本外通常會明顯變差,請以上表的樣本外數字為準。", "", "## 各折所選參數", "",
          "| 測試期 | 所選參數 | 訓練期年化 | 測試期年化 |", "|---|---|---|---|"]
    for f in res["folds"]:
        L.append(f"| {f['test'][0]} ~ {f['test'][1]} | `{f['label']}` | {pct(f['train_cagr'])} | {pct(f['test_cagr'])} |")
    L += ["", "> 已知偏誤:股票池只含目前仍上市櫃者(倖存者偏差);結果不代表未來。"]
    return "\n".join(L)


# ───────────────────────── CLI ─────────────────────────
def fetch_adjusted_panel(universe: pd.DataFrame, period: str = "15y", batch: int = 100):
    """下載「調整後」收盤與成交量(還原權息,動能才不會被除權息或分割污染)。"""
    import yfinance as yf
    tick = {f"{r.code}.TW" if r.market == "上市" else f"{r.code}.TWO": r.code for r in universe.itertuples()}
    keys, close, vol = list(tick), {}, {}
    for i in range(0, len(keys), batch):
        b = keys[i:i + batch]
        try:
            df = yf.download(b, period=period, interval="1d", group_by="ticker", auto_adjust=True, threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            print(f"batch {i} failed: {e}")
            continue
        for t in b:
            try:
                sub = (df[t] if len(b) > 1 else df).rename(columns=str.lower)[["close", "volume"]].dropna(subset=["close"])
                if len(sub) >= MIN_START:
                    sub.index = pd.DatetimeIndex(sub.index).tz_localize(None)
                    close[tick[t]], vol[tick[t]] = sub["close"], sub["volume"]
            except Exception:  # noqa: BLE001
                continue
        print(f"downloaded {min(i + batch, len(keys))}/{len(keys)}")
    return pd.DataFrame(close), pd.DataFrame(vol)


def main():
    import argparse
    from pathlib import Path
    ap = argparse.ArgumentParser(description="個股動能輪動研究(walk-forward)")
    ap.add_argument("--real", action="store_true", help="下載真實資料(需可連外)")
    ap.add_argument("--synthetic", choices=["null", "realistic", "strong", "reversal", "lowvol", "inst", "inst_chase"], help="合成資料自我檢驗")
    ap.add_argument("--families", default="all", help="以逗號分隔的策略族:" + ",".join(FAMILY_GRIDS) + ";all=全部")
    ap.add_argument("--period", default="15y")
    ap.add_argument("--limit", type=int, default=0, help="僅取前 N 檔(除錯)")
    ap.add_argument("--small-grid", action="store_true", help="使用較小的參數網格(快速)")
    ap.add_argument("--out", default="research_out")
    ap.add_argument("--inst-cache", default="", help="法人歷史資料快取資料夾;提供即納入 inst(法人連買)策略族(僅 --real)")
    ap.add_argument("--inst-years", type=float, default=8.0, help="納入法人研究時,所有策略族共用的最近 N 年(需足夠做 walk-forward)")
    ap.add_argument("--inst-budget-min", type=float, default=90, help="本次最多花幾分鐘下載法人資料(用完存檔,下次續抓)")
    ap.add_argument("--train-years", type=float, default=4.0, help="walk-forward 訓練年數(法人研究建議 3,樣本外才有足夠折數)")
    a = ap.parse_args()
    inst, inst_info = None, None
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.real:
        from . import sources
        uni = sources.fetch_universe()
        uni = uni.head(a.limit) if a.limit else uni
        close, volume = fetch_adjusted_panel(uni, a.period)
        title = "動能輪動研究報告(真實資料)"
        if a.inst_cache:
            from . import inst_history
            try:
                close, volume, inst, inst_info = inst_history.prepare(
                    close, volume, dict(zip(uni["code"], uni["market"])), a.inst_cache, years=a.inst_years, budget_seconds=a.inst_budget_min * 60)
            except inst_history.InstIncomplete as e:
                (out / "momentum_lab.md").write_text(f"# 法人資料尚未補齊\n\n{e}\n", encoding="utf-8")
                print(e)
                raise SystemExit(3)
    elif a.synthetic:
        kw = {"null": {}, "realistic": dict(alpha=0.0004), "strong": dict(alpha=0.002), "reversal": dict(reversal=0.6),
              "lowvol": dict(lowvol_alpha=0.08), "inst": {}, "inst_chase": {}}[a.synthetic]
        close, volume = make_synthetic_panel(seed=1, **kw)
        if a.synthetic.startswith("inst"):
            inst = make_synthetic_inst(close, volume, seed=2, **(dict(predictive=0.02) if a.synthetic == "inst" else dict(chasing=0.05)))
        title = f"動能輪動研究報告(合成資料:{a.synthetic},僅供框架自我檢驗)"
    else:
        ap.error("請指定 --real 或 --synthetic")
    fams = None if a.families == "all" else [f.strip() for f in a.families.split(",") if f.strip()]
    P = Panel(close, volume, inst=inst)
    res = walk_forward_families(P, fams, small=a.small_grid, train_years=a.train_years)
    if inst_info:
        res["inst_info"] = dict(inst_info, sanity=inst_sanity(P))
    (out / "momentum_lab.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    md = render_families_report(res, title.replace("動能輪動研究報告", "策略族比較研究報告"))
    (out / "momentum_lab.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
