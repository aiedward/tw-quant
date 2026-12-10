"""法人連買(inst)策略族與歷史法人資料的測試。全部使用合成資料:沙箱連不到 TWSE/TPEx,真實端點未驗證。"""
import dataclasses
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd
import pytest

from backend import inst_history as ih
from backend.backtest import Costs
from backend.momentum_lab import (FAMILY_GRIDS, PREREGISTERED_BY_FAMILY, Panel, Params, default_families, inst_sanity, make_synthetic_inst, make_synthetic_panel, metrics,
                                  render_families_report, run_benchmark, run_strategy, strategy_target, walk_forward_families)

warnings.filterwarnings("ignore")
ZERO = Costs(commission=0, discount=1, tax=0, slippage=0)
PRE = PREREGISTERED_BY_FAMILY["inst"]
NOREG = dataclasses.replace(PRE, regime=False)


def _panel(seed=1, n_stocks=120, n_days=1500, **inst_kw):
    c, v = make_synthetic_panel(n_stocks=n_stocks, n_days=n_days, seed=seed)
    return c, v, make_synthetic_inst(c, v, seed=100 + seed, **inst_kw)


# ── 結構 ──
def test_inst_grid_and_preregistered():
    g = FAMILY_GRIDS["inst"]
    assert len(g) == 108 and PRE in g
    assert (PRE.lookback, PRE.min_streak, PRE.top_n, PRE.rebalance) == (10, 3, 20, 10)      # 連買 3 天 = 專案選股器既有定義
    assert len({p.label() for p in g}) == 108                                                  # min_streak 納入標籤,否則組合會互相覆蓋
    assert Panel.score_key(dataclasses.replace(PRE, min_streak=5)) != Panel.score_key(PRE)    # 快取鍵必須區分連買天數


def test_inst_needs_data_and_volume():
    c, v, inst = _panel()
    with pytest.raises(ValueError):
        Panel(c, None, inst=inst)                                       # 沒有成交量無法換算買超強度
    P = Panel(c, v)
    with pytest.raises(ValueError):
        walk_forward_families(P, ["inst"])                               # 明確要求 inst 卻沒有法人資料:要報錯,不可默默跳過
    assert "inst" not in default_families(P) and set(default_families(P)) == set(FAMILY_GRIDS) - {"inst"}
    assert set(default_families(Panel(c, v, inst=inst))) == set(FAMILY_GRIDS)


# ── 訊號語意:連買天數與強度,逐項用手算的精確值 ──
def _crafted():
    c, v, inst = _panel(n_days=1100, n_stocks=60)
    P0 = Panel(c, v)
    i = 900
    # 先把所有股票設成「不連買」(全部 0),再手動設定 4 檔
    net = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    a, b, d, e = c.columns[0], c.columns[1], c.columns[2], c.columns[3]
    net.loc[c.index[i - 4: i + 1], a] = [10, 20, 30, 40, 50]                 # A:連買 5 天
    net.loc[c.index[i - 4: i + 1], b] = [10, 20, -5, 40, 50]                 # B:只連買 2 天(第 3 天賣超)
    net.loc[c.index[i - 4: i + 1], d] = [10, 20, np.nan, 40, 50]             # D:中間有一天資料未知 → 連買中斷
    net.loc[c.index[i - 4: i + 1], e] = [1, 1, 1, 1, 1]                      # E:連買 5 天但強度很小
    f = c.columns[4]
    net.loc[c.index[i - 4: i + 1], f] = [10, np.nan, 30, 40, 50]             # F:最近 3 天連買成立,但視窗(5 天)前段有一天未知
    return c, v, net, i, (a, b, d, e, f)


def test_streak_and_strength_exact():
    c, v, net, i, (a, b, d, e, f) = _crafted()
    P = Panel(c, v, inst=net)
    col = {k: P.codes.index(k) for k in (a, b, d, e, f)}
    p3 = dataclasses.replace(PRE, lookback=5, min_streak=3)
    sc = P.score(p3)[i]
    vol5 = {k: v[k].iloc[i - 4: i + 1].sum() for k in (a, b, d, e)}
    assert sc[col[a]] == pytest.approx((10 + 20 + 30 + 40 + 50) / vol5[a])      # 強度 = 近 5 日買超股數 / 同期成交量
    assert sc[col[e]] == pytest.approx(5 / vol5[e])
    assert np.isnan(sc[col[b]])                                                   # 連買只有 2 天 → 不入選
    assert np.isnan(sc[col[d]])                                                   # 視窗內有未知 → 不給分數(不是當成 0)
    assert np.isfinite(P.score(dataclasses.replace(PRE, lookback=3, min_streak=3))[i][col[f]])     # 視窗縮到 3 天(不含未知日)就有分數
    assert np.isnan(sc[col[f]])                                                   # 連買資格成立,但視窗內有未知日 → 強度不可靠,不給分數
    p2 = dataclasses.replace(PRE, lookback=5, min_streak=2)
    assert np.isfinite(P.score(p2)[i][col[b]]) and P.score(p2)[i][col[b]] == pytest.approx((10 + 20 - 5 + 40 + 50) / vol5[b])
    p6 = dataclasses.replace(PRE, lookback=5, min_streak=6)
    assert np.isnan(P.score(p6)[i][col[a]])                                       # 只連買 5 天,要求 6 天 → 不入選
    assert P.score(dataclasses.replace(PRE, lookback=5, min_streak=5))[i][col[a]] > 0   # 剛好 5 天 → 入選(邊界)


def test_selects_exactly_independent_top_n_by_strength():
    c, v, inst = _panel(n_days=1100, n_stocks=100, predictive=0.03)
    P, i = Panel(c, v, inst=inst), 900
    p = dataclasses.replace(NOREG, lookback=5, min_streak=3, top_n=5)
    # 獨立算法:逐檔用純 Python 迴圈
    net, vol = P.inst_net, P.vol
    cand = []
    for j in range(len(P.codes)):
        if not P.eligible[i, j]:
            continue
        run = 0
        for t in range(i, -1, -1):
            if net[t, j] > 0:
                run += 1
            else:
                break
        w = slice(i - 4, i + 1)
        if run >= 3 and np.isfinite(net[w, j]).all():
            cand.append((net[w, j].sum() / vol[w, j].sum(), j))
    assert len(cand) > p.top_n + 1                                                 # 前提:候選比持股數多,「挑強度最大的」才有意義
    expected = {j for _, j in sorted(cand, reverse=True)[:5]}
    w = strategy_target(P, p)(i)
    assert set(np.nonzero(w)[0]) == expected and abs(w.sum() - 1) < 1e-9


# ── 防未來資訊:竄改決策日之後的「法人、價格、成交量」,當日權重必須完全不變 ──
def test_no_lookahead_inst():
    c, v, inst = _panel(n_days=1500, n_stocks=120, predictive=0.02)
    i = 900
    rng = np.random.default_rng(5)
    c2, v2, n2 = c.copy(), v.copy(), inst.copy()
    c2.iloc[i + 1:] *= rng.uniform(0.85, 1.18, size=c2.iloc[i + 1:].shape)
    v2.iloc[i + 1:] *= rng.uniform(0.3, 3, size=v2.iloc[i + 1:].shape)
    n2.iloc[i + 1:] = rng.normal(0, 1e6, size=n2.iloc[i + 1:].shape)
    w1 = strategy_target(Panel(c, v, inst=inst), NOREG)(i)
    w2 = strategy_target(Panel(c2, v2, inst=n2), NOREG)(i)
    assert w1.sum() > 0.5 and np.array_equal(w1, w2)
    # 對照:竄改「當日以前」的法人資料,權重必須改變(證明測試有在看這份資料)
    n3 = inst.copy()
    n3.iloc[i - 3: i + 1] = -abs(n3.iloc[i - 3: i + 1])
    w3 = strategy_target(Panel(c, v, inst=n3), NOREG)(i)
    assert not np.array_equal(w1, w3)


# ── 世界檢驗(零成本,6 組種子平均)──
@lru_cache(maxsize=None)
def _excess(world: tuple) -> tuple[float, float]:
    kw, d = dict(world), []
    for sd in range(6):
        c, v, inst = _panel(seed=sd, **kw)
        P = Panel(c, v, inst=inst)
        d.append(metrics(run_strategy(P, NOREG, ZERO)[0])["cagr"] - metrics(run_benchmark(P, ZERO, rebalance=21)[0])["cagr"])
    d = np.array(d) * 100
    return float(d.mean()), float(d.std(ddof=1) / np.sqrt(len(d)))


def test_engine_unbiased_when_flows_are_noise_or_just_chase_prices():
    for w in ((), (("chasing", 0.05),)):
        m, se = _excess(w)
        assert abs(m) < max(3 * se, 0.5) + 1.0, (w, m, se)            # 實測:虛無 +0.70±1.43、追價 +0.07±0.92(百分點)


def test_inst_family_exploits_real_information_monotonically():
    n, _ = _excess(())
    lo, _ = _excess((("predictive", 0.02),))
    hi, _ = _excess((("predictive", 0.05),))
    assert lo - n > 20 and hi - lo > 30                              # 實測:+0.7 → +53.5 → +121.7


def test_costs_matter_for_inst():
    c, v, inst = _panel(predictive=0.02)
    P = Panel(c, v, inst=inst)
    assert metrics(run_strategy(P, NOREG, ZERO)[0])["cagr"] - metrics(run_strategy(P, NOREG, Costs())[0])["cagr"] > 0.05   # 高週轉:成本至少吃掉 5 個百分點


# ── 與其他策略族一起比較、報告 ──
def test_walk_forward_with_inst_and_bonferroni():
    c, v, inst = _panel(n_days=2000, n_stocks=100, predictive=0.02)
    res = walk_forward_families(Panel(c, v, inst=inst), ["mom", "inst"], n_boot=100, small=True, train_years=2.0)
    assert res["n_families"] == 2 and set(res["families"]) == {"mom", "inst"}
    wf = res["families"]["inst"]["walk_forward"]
    assert abs(wf["bonferroni_p"] - min(1.0, wf["bootstrap"]["p_value_excess_le_0"] * 2)) < 1e-12
    assert res["families"]["inst"]["in_sample"]["n_params"] == 108
    assert "法人連買" in render_families_report(res)
    # 有資訊優勢的世界裡,walk-forward 選出的參數應明顯贏過基準(實測約 16 倍)。
    # 事先固定參數(含市場濾網)在這個隨機漫步的市場裡,濾網有 40% 時間空手,所以不拿來斷言;這正是報告要並列呈現兩者的原因。
    assert res["families"]["inst"]["walk_forward"]["ratio"] > 3


# ───────────────────────── 歷史法人資料(inst_history) ─────────────────────────
def _fakes(calls, tw_by_date=None, otc_by_date=None):
    def tw(d):
        calls.append(("tw", d))
        return (tw_by_date or {}).get(d, {"2330": 100.0, "1101": -50.0})

    def otc(d):
        calls.append(("otc", d))
        return (otc_by_date or {}).get(d, {"6488": 30.0})
    return tw, otc


DATES = pd.bdate_range("2026-03-02", periods=4)


def test_update_cache_incremental_and_resumable(tmp_path):
    calls = []
    tw, otc = _fakes(calls)
    r = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert (r["fetched"], r["complete"], r["missing"]) == (4, 4, 0) and len(calls) == 8
    calls.clear()
    r2 = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert r2["fetched"] == 0 and calls == []                                   # 已完整的日期不重抓
    more = DATES.append(pd.bdate_range("2026-03-09", periods=1))
    r3 = ih.update_cache(more, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert r3["fetched"] == 1 and r3["complete"] == 5


def test_empty_response_is_missing_not_holiday_and_is_retried(tmp_path):
    calls = []
    blocked = {DATES[1].date()}
    tw, otc = _fakes(calls, tw_by_date={d.date(): {} for d in DATES[1:2]}, otc_by_date={d.date(): {} for d in DATES[1:2]})
    r = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert r["missing"] == 1 and r["complete"] == 3                             # 被限流/空回應 ≠ 假日:標為缺漏
    calls.clear()
    tw2, otc2 = _fakes(calls)
    r2 = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw2, fetch_tpex=otc2)
    assert r2["fetched"] == 1 and r2["missing"] == 0 and {c[1] for c in calls} == blocked


def test_partial_day_is_retried_until_both_markets_present(tmp_path):
    calls = []
    only_tw = {DATES[0].date(): {}}                                              # 第 1 天上櫃端點空回應(例如被限流),上市正常
    tw, otc = _fakes(calls, otc_by_date=only_tw)
    r = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert r["complete"] == 3 and r["missing"] == 1
    calls.clear()
    tw2, otc2 = _fakes(calls)
    r2 = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw2, fetch_tpex=otc2)
    assert r2["fetched"] == 1 and r2["missing"] == 0 and {c[1] for c in calls} == {DATES[0].date()}   # 只重抓不完整的那一天


def test_budget_stops_and_progress_is_saved(tmp_path):
    ticks = iter(range(0, 1000, 10))
    tw, otc = _fakes([])
    r = ih.update_cache(DATES, tmp_path, budget_seconds=25, sleep=0, fetch_twse=tw, fetch_tpex=otc, clock=lambda: next(ticks))
    assert r["stopped_by_budget"] and 0 < r["fetched"] < 4
    got = r["fetched"]
    r2 = ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert r2["fetched"] == 4 - got and r2["missing"] == 0                      # 下次接著抓


def test_matrix_unknown_vs_zero_and_market_mask(tmp_path):
    calls = []
    # 第 2 天:上櫃端點沒資料(只有上市);第 3 天:上市有資料但 1101 沒被列出(= 當日無買賣)
    tw, otc = _fakes(calls, tw_by_date={DATES[2].date(): {"2330": 7.0}},
                     otc_by_date={DATES[1].date(): {}})
    ih.update_cache(DATES, tmp_path, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    M = ih.build_matrix(tmp_path, DATES, ["2330", "1101", "6488"], {"2330": "上市", "1101": "上市", "6488": "上櫃"})
    assert M.loc[DATES[0], "2330"] == 100.0 and M.loc[DATES[0], "1101"] == -50.0 and M.loc[DATES[0], "6488"] == 30.0
    assert np.isnan(M.loc[DATES[1], "6488"]) and M.loc[DATES[1], "2330"] == 100.0   # 上櫃當天缺資料 → 未知;上市不受影響
    assert M.loc[DATES[2], "1101"] == 0.0                                              # 市場有資料、未列出 → 0
    assert M.loc[DATES[2], "2330"] == 7.0
    # 不在快取內的日期 → 兩個市場都未知
    far = ih.build_matrix(tmp_path, [pd.Timestamp("2026-06-01")], ["2330", "6488"], {"2330": "上市", "6488": "上櫃"})
    assert far.isna().all().all()


def test_unknown_day_breaks_streak_in_signal(tmp_path):
    # 端到端:快取缺漏 → 矩陣 NaN → 連買中斷 → 不入選
    c, v, _ = _panel(n_days=1100, n_stocks=60)
    i = 900
    net = pd.DataFrame(0.0, index=c.index, columns=c.columns)
    a = c.columns[0]
    net.loc[c.index[i - 4: i + 1], a] = [5, 5, 5, 5, 5]
    ok = Panel(c, v, inst=net)
    net2 = net.copy()
    net2.loc[c.index[i - 2], a] = np.nan
    bad = Panel(c, v, inst=net2)
    p = dataclasses.replace(PRE, lookback=5, min_streak=3)
    j = ok.codes.index(a)
    assert np.isfinite(ok.score(p)[i][j]) and np.isnan(bad.score(p)[i][j])


# ── prepare():裁切期間、資料不完整時必須擋下 ──
def test_prepare_trims_window_and_blocks_incomplete_data(tmp_path):
    c, v, _ = _panel(n_days=1500, n_stocks=20)
    market = {k: "上市" for k in c.columns}
    calls = []
    tw, otc = _fakes(calls)
    c2, v2, M, info = ih.prepare(c, v, market, tmp_path, years=3, sleep=0, fetch_twse=tw, fetch_tpex=otc)
    assert c2.index[0] >= c.index[-1] - pd.DateOffset(years=3) and len(c2) < len(c) and M.shape == c2.shape
    assert info["coverage"] == 1.0 and info["wanted"] == len(c2)
    # 官方端點持續失敗 → 不可產出結論
    bad_tw, bad_otc = (lambda d: {}), (lambda d: {})
    with pytest.raises(ih.InstIncomplete):
        ih.prepare(c, v, market, tmp_path / "x", years=3, sleep=0, fetch_twse=bad_tw, fetch_tpex=bad_otc)
    # 門檻邊界:缺 1 天但覆蓋率仍高於門檻 → 允許(缺漏日是 NaN,不會被當成 0)
    some = {c2.index[10].date()}
    tw3, otc3 = _fakes([], tw_by_date={d: {} for d in some}, otc_by_date={d: {} for d in some})
    *_, info3 = ih.prepare(c, v, market, tmp_path / "y", years=3, sleep=0, fetch_twse=tw3, fetch_tpex=otc3, min_coverage=0.99)
    assert info3["missing"] == 1 and info3["coverage"] < 1.0
    with pytest.raises(ih.InstIncomplete):
        ih.prepare(c, v, market, tmp_path / "z", years=3, sleep=0, fetch_twse=tw3, fetch_tpex=otc3, min_coverage=1.0)


def test_report_shows_inst_coverage():
    c, v, inst = _panel(n_days=2000, n_stocks=100, predictive=0.02)
    res = walk_forward_families(Panel(c, v, inst=inst), ["inst"], n_boot=50, small=True, train_years=2.0)
    assert "法人資料" not in render_families_report(res)
    res["inst_info"] = dict(complete=1990, wanted=2000, coverage=0.995)
    md = render_families_report(res)
    assert "法人資料:1990/2000 個交易日完整(99.5%)" in md


# ── 真實資料健全性診斷:要能分辨「雜訊 / 追價 / 有預測力」,否則真實資料上的數字沒有意義 ──
def test_inst_sanity_separates_noise_chasing_and_predictive():
    got = {}
    for name, kw in (("null", {}), ("chase", dict(chasing=0.05)), ("pred", dict(predictive=0.02))):
        c, v, inst = _panel(seed=0, **kw)
        got[name] = inst_sanity(Panel(c, v, inst=inst))
    assert abs(got["null"]["same_day"]) < 0.03 and abs(got["null"]["next_day"]) < 0.03     # 實測 +0.003 / +0.003
    assert got["chase"]["same_day"] > 0.15 and abs(got["chase"]["next_day"]) < 0.03          # 實測 +0.298 / +0.002
    assert got["pred"]["next_day"] > 0.08 and abs(got["pred"]["same_day"]) < 0.03           # 實測 +0.003 / +0.158
    assert got["null"]["days"] > 500


def test_report_shows_sanity_line():
    c, v, inst = _panel(n_days=2000, n_stocks=100, predictive=0.02)
    P = Panel(c, v, inst=inst)
    res = walk_forward_families(P, ["inst"], n_boot=50, small=True, train_years=2.0)
    res["inst_info"] = dict(complete=2000, wanted=2000, coverage=1.0, sanity=inst_sanity(P))
    md = render_families_report(res)
    assert "法人資料健全性" in md and "同日" in md and "次日" in md
