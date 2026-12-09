import warnings

import numpy as np
import pandas as pd
import pytest

from backend.backtest import Costs
from backend.momentum_lab import (DEFAULT_GRID, LAG, PREREGISTERED, Panel, Params, TRADING_DAYS, criteria, evaluate,
                                  make_synthetic_panel, metrics, pick_best, run_benchmark, run_strategy, simulate,
                                  strategy_target, walk_forward)

warnings.filterwarnings("ignore")
ZERO = Costs(commission=0, discount=1, tax=0, slippage=0)
NOREG = Params(120, 10, 20, 21, False, False)


def panel(alpha=0.0, seed=0, n_stocks=120, n_days=1500):
    c, v = make_synthetic_panel(n_stocks=n_stocks, n_days=n_days, alpha=alpha, seed=seed)
    return Panel(c, v)


# ── 引擎正確性 ──
def test_no_lookahead_future_prices_do_not_change_todays_weights():
    c, v = make_synthetic_panel(n_stocks=120, n_days=1500, alpha=0.001, seed=3)
    i = 900
    c2 = c.copy()
    rng = np.random.default_rng(99)
    c2.iloc[i + 1:] = c2.iloc[i + 1:] * rng.uniform(0.85, 1.18, size=c2.iloc[i + 1:].shape)   # 竄改 i 之後所有價格(幅度不觸發資料修補)
    assert not np.allclose(c2.iloc[i + 5].to_numpy(), c.iloc[i + 5].to_numpy())                # 確認真的竄改了
    for p in (PREREGISTERED, NOREG, Params(60, 0, 10, 21, True, True)):
        w1 = strategy_target(Panel(c, v), p)(i)
        w2 = strategy_target(Panel(c2, v), p)(i)
        assert np.array_equal(w1, w2), p.label()
        assert w1.sum() > 0 or p.regime        # 無濾網時一定有持股,避免「兩邊都是 0」的空洞比較


def test_execution_lag_new_position_does_not_capture_the_execution_day_move():
    LAG_SPEC = 1      # 設計規格:訊號日收盤決策、「隔日」收盤成交。刻意寫死,不引用被測模組的 LAG(否則改壞模組時測試會一起被改壞)
    assert LAG == LAG_SPEC
    n = 1000
    idx = pd.bdate_range(end="2026-11-27", periods=n)
    base = np.full((n, 3), 100.0)
    P = Panel(pd.DataFrame(base, index=idx, columns=list("ABC")), None)
    i = 400
    r = np.zeros((n, 3))
    r[i + LAG_SPEC, 0] = 0.10          # A 在「成交日」上漲 10%:新部位不該賺到
    r[i + LAG_SPEC + 1:, 0] = 0.01     # 之後每天 +1%
    P.px = 100 * np.cumprod(1 + r, axis=0)
    w = np.array([1.0, 0, 0])
    s, _ = simulate(P, lambda _: w, [i], Costs())
    assert s.index[0] == P.dates[i + LAG_SPEC]
    assert abs(s.iloc[0] + Costs().buy) < 1e-12                                     # 成交當天只付成本,沒有賺到那 10%
    assert abs(s.iloc[1] - 0.01) < 1e-9 and abs(s.iloc[5] - 0.01) < 1e-9             # 隔天起才賺到報酬


def test_costs_and_cash_accounting():
    P = panel()
    flat = np.zeros(P.px.shape[1])
    s, _ = simulate(P, lambda _: flat, [400, 421], Costs())
    assert np.allclose(s.to_numpy(), 0)                                             # 全現金:沒有報酬也沒有成本
    w = np.zeros(P.px.shape[1]); w[:2] = 0.5
    s, turn = simulate(P, lambda _: w, [400], Costs())
    assert abs(s.iloc[0] + Costs().buy * 1.0) < 1e-12 and abs(turn - 1.0) < 1e-12   # 買進 100% 資金


def test_glitch_repaired_causally_and_universe_filter():
    c, v = make_synthetic_panel(n_stocks=60, n_days=1500, seed=1)
    c2 = c.copy()
    c2.iloc[700:, 5] = c2.iloc[700:, 5] * 2.0                       # 第 700 天起價格翻倍(單日 +100%,疑似資料錯誤)
    P = Panel(c2, v)
    assert P.repaired_glitches == 1 and len(P.codes) == 60            # 修補、不剔除
    assert abs(P.ret[700, 5]) < 1e-12                                 # 異常日報酬歸零
    assert np.allclose(P.px[:700, 5], c.to_numpy()[:700, 5])          # 異常日「之前」的價格完全不變(因果)
    assert abs(P.px[700, 5] / P.px[699, 5] - 1) < 1e-12                                              # 異常日整天視為資料錯誤:價格持平
    assert np.allclose(P.px[701:, 5] / P.px[700, 5], c.to_numpy()[701:, 5] / c.to_numpy()[700, 5], rtol=1e-9)   # 異常日之後的相對走勢完全保留
    P2 = Panel(c, v * 0 + 1.0)                                        # 成交值極低 → 全部不可交易
    assert not P2.eligible.any()


# ── 無偏差與有效性(統計) ──
def test_engine_is_unbiased_under_null():
    ex = []
    for sd in range(20):
        P = panel(0.0, sd)
        s, _ = run_strategy(P, NOREG, ZERO)
        b, _ = run_benchmark(P, ZERO, rebalance=21)
        ex.append(metrics(s)["cagr"] - metrics(b)["cagr"])
    ex = np.array(ex)
    se = ex.std(ddof=1) / np.sqrt(len(ex))
    assert abs(ex.mean()) < 3 * se + 0.005, (ex.mean(), se)     # 零成本、沒有優勢 → 平均超額報酬 ≈ 0


def test_costs_reduce_returns_materially():
    d = []
    for sd in range(8):
        P = panel(0.0, sd)
        d.append(metrics(run_strategy(P, NOREG, ZERO)[0])["cagr"] - metrics(run_strategy(P, NOREG, Costs())[0])["cagr"])
    assert np.mean(d) > 0.01          # 每月輪動 20 檔,成本拖累應 > 1%/年


def test_stronger_momentum_gives_better_results():
    def avg_ratio(alpha):
        r = []
        for sd in range(4):
            P = panel(alpha, sd)
            r.append(metrics(run_strategy(P, PREREGISTERED, Costs())[0])["cagr"] - metrics(run_benchmark(P, Costs(), rebalance=21)[0])["cagr"])
        return np.mean(r)
    null, mid, strong = avg_ratio(0.0), avg_ratio(0.002), avg_ratio(0.006)
    assert null < mid < strong and strong > 0.05


# ── 判定邏輯(以構造的序列直接測) ──
def _series(mu, sd, n=1500, seed=0):
    return np.random.default_rng(seed).normal(mu, sd, n)


def test_evaluate_pass_and_fail_cases():
    b = _series(0.0008, 0.008, seed=1)
    good = _series(0.0020, 0.005, seed=2)                 # 年化約 5 倍、回撤遠小於基準
    risky = _series(0.0030, 0.03, seed=3)                  # 報酬極高,但回撤遠大於基準
    mb, mg, mr = metrics(b), metrics(good), metrics(risky)
    # 先確認前提成立(否則下面的斷言會變成空洞):基準為正、good 超過 2 倍且回撤更小、risky 超過 2 倍但回撤更大
    assert mb["cagr"] > 0 and mg["cagr"] > 2 * mb["cagr"] and mg["mdd"] < mb["mdd"]
    assert mr["cagr"] > 2 * mb["cagr"] and mr["mdd"] > mb["mdd"]

    e = evaluate(good, b, n_boot=300)
    assert e["pass_point"] and e["pass_confident"] and e["ratio"] > 2 and e["bootstrap"]["prob_pass"] > 0.9
    same = evaluate(b * 0.95, b, n_boot=300)               # 稍差於基準 → 不通過
    assert not same["pass_point"] and not same["ok_return"] and same["ratio"] < 1
    r = evaluate(risky, b, n_boot=300)                     # 報酬達標但回撤超標 → 不通過(不能只靠承擔更大風險)
    assert r["ok_return"] and not r["ok_drawdown"] and not r["pass_point"] and r["bootstrap"]["prob_pass"] < 0.5
    neg = criteria(mg, dict(mb, cagr=-0.05))               # 基準為負:倍數無定義,不可輕易「達標」
    assert neg["ratio"] is None and not neg["ok_return"] and not neg["pass_point"]


def test_bootstrap_is_deterministic_and_noise_not_confident():
    b = _series(0.0003, 0.012, seed=4)
    noise_edge = b + np.random.default_rng(5).normal(0, 0.004, len(b))       # 只有雜訊、沒有優勢
    a1, a2 = evaluate(noise_edge, b, n_boot=300, seed=7), evaluate(noise_edge, b, n_boot=300, seed=7)
    assert a1["bootstrap"] == a2["bootstrap"]
    assert not a1["pass_confident"]


# ── Walk-forward 結構與防洩漏 ──
def test_pick_best_uses_only_training_window():
    idx = pd.bdate_range("2020-01-01", periods=1000)
    rng = np.random.default_rng(0)
    bench = pd.Series(rng.normal(0.0003, 0.01, 1000), index=idx)
    A, B = Params(60, 0, 10), Params(120, 0, 10)
    sA, sB = pd.Series(rng.normal(0.0010, 0.004, 1000), index=idx), pd.Series(rng.normal(0.0002, 0.004, 1000), index=idx)
    pick1 = pick_best({A: sA, B: sB}, bench, 0, 500)
    sB2 = sB.copy(); sB2.iloc[500:] = 0.05                   # 竄改訓練期之外的資料
    sA2 = sA.copy(); sA2.iloc[500:] = -0.05
    assert pick_best({A: sA2, B: sB2}, bench, 0, 500) == pick1 == A


def test_walk_forward_folds_do_not_overlap_and_report_is_complete():
    P = panel(0.002, 1, n_days=2000)
    grid = [p for p in DEFAULT_GRID if p.rebalance == 21 and p.top_n in (10, 20) and not p.vol_adj and p.lookback in (60, 120)]
    res = walk_forward(P, grid, n_boot=200)
    folds = res["folds"]
    assert len(folds) >= 2
    for a, b in zip(folds, folds[1:]):
        assert a["test"][1] < b["test"][0]                    # 測試期互不重疊、依序
    for f in folds:
        assert f["train"][1] < f["test"][0]                   # 訓練期嚴格早於測試期
    assert res["oos_days"] == len(folds) * TRADING_DAYS
    assert {"walk_forward", "preregistered", "in_sample", "walk_forward_vs_rebalanced_benchmark"} <= set(res)
    assert res["in_sample"]["n_params"] >= len(grid)


def test_grid_is_well_formed():
    assert len(DEFAULT_GRID) == len(set(DEFAULT_GRID)) and all(p.skip < p.lookback for p in DEFAULT_GRID)
    assert PREREGISTERED in DEFAULT_GRID
