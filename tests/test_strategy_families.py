import dataclasses
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd
import pytest

from backend.backtest import Costs
from backend.momentum_lab import (FAMILY_GRIDS, FAMILY_NAMES, PREREGISTERED_BY_FAMILY, Panel, Params, metrics, render_families_report,
                                  run_benchmark, run_strategy, strategy_target, make_synthetic_panel, walk_forward_families)

warnings.filterwarnings("ignore")
FAMS = [f for f in PREREGISTERED_BY_FAMILY if f != "inst"]      # inst 需要法人資料,另見 test_inst_family.py


def _noreg(p: Params) -> Params:
    return dataclasses.replace(p, regime=False)


# ── 結構 ──
def test_grids_are_well_formed():
    assert set(FAMILY_GRIDS) == set(PREREGISTERED_BY_FAMILY) == set(FAMILY_NAMES)
    for f, g in FAMILY_GRIDS.items():
        assert len(g) == len(set(g)) and all(p.family == f for p in g), f
        assert PREREGISTERED_BY_FAMILY[f] in g, f
    labels = [p.label() for g in FAMILY_GRIDS.values() for p in g]
    assert len(labels) == len(set(labels))                       # 標籤全域唯一(報告用標籤辨識參數)


# ── 防未來資訊:每個策略族都要測 ──
@pytest.mark.parametrize("family", FAMS)
def test_no_lookahead_every_family(family):
    c, v = make_synthetic_panel(n_stocks=120, n_days=1500, alpha=0.001, seed=3)
    i = 900
    c2 = c.copy()
    c2.iloc[i + 1:] = c2.iloc[i + 1:] * np.random.default_rng(99).uniform(0.85, 1.18, size=c2.iloc[i + 1:].shape)   # 竄改 i 之後的價格
    p = _noreg(PREREGISTERED_BY_FAMILY[family])
    w1, w2 = strategy_target(Panel(c, v), p)(i), strategy_target(Panel(c2, v), p)(i)
    assert w1.sum() > 0.5                                        # 非空洞:有實際持股
    assert np.array_equal(w1, w2), family


# ── 方向:每個策略族要選它聲稱要選的東西(防止符號寫反) ──
# 用「獨立」的方式算出每個族「應該選哪 N 檔」,要求引擎的選擇與它完全相同(集合相等),不使用經驗性的百分位邊界。
def _expected_top(P, i, p):
    L, S = p.lookback, p.skip
    el = np.nonzero(P.eligible[i])[0]
    past = (P.px[i - S] / P.px[i - L] - 1)[el]
    vol = np.nanstd(P.ret[i - S - L + 1: i - S + 1], axis=0, ddof=1)[el]
    prox = (P.px[i - S] / P.px[i - S - L + 1: i - S + 1].max(axis=0))[el]
    if p.family == "mom":
        score = past
    elif p.family == "rev":
        score = -past                                   # 過去跌最多者分數最高
    elif p.family == "lowvol":
        score = -vol                                    # 波動最小者分數最高
    elif p.family == "high52":
        score = prox
    else:                                               # combo:動能排名與低波動排名的平均
        rank = lambda x: pd.Series(x).rank(pct=True).to_numpy()  # noqa: E731
        score = (rank(past) + rank(-vol)) / 2
    return set(el[np.argsort(-score)[:p.top_n]])


def test_each_family_selects_exactly_what_it_claims():
    c, v = make_synthetic_panel(n_stocks=120, n_days=1500, alpha=0.002, seed=1)
    P, i = Panel(c, v), 900
    el = np.nonzero(P.eligible[i])[0]
    assert len(el) > 40                                  # 前提:可交易的股票夠多,選擇才有意義
    chosen = {}
    for family in ("mom", "rev", "lowvol", "high52", "combo"):
        p = _noreg(PREREGISTERED_BY_FAMILY[family])
        w = strategy_target(P, p)(i)
        picked = set(np.nonzero(w)[0])
        assert len(picked) == p.top_n and abs(w.sum() - 1) < 1e-9, family
        assert picked == _expected_top(P, i, p), family
        chosen[family] = picked
    # 各族的選擇彼此確實不同(否則上面的相等比對可能是巧合),且反向的族幾乎不重疊
    assert chosen["mom"] != chosen["rev"] and len(chosen["mom"] & chosen["rev"]) <= 3
    assert len({frozenset(s) for s in chosen.values()}) == 5


def test_timing_family_follows_regime_and_is_equal_weight():
    c, v = make_synthetic_panel(n_stocks=100, n_days=1500, seed=2)
    P, i = Panel(c, v), 900
    fn = strategy_target(P, PREREGISTERED_BY_FAMILY["timing"])
    P.regime_on[i] = True
    w = fn(i)
    el = np.nonzero(P.eligible[i])[0]
    assert abs(w.sum() - 1) < 1e-9 and np.allclose(w[el], 1 / len(el)) and (w[~P.eligible[i]] == 0).all()
    P.regime_on[i] = False
    assert fn(i).sum() == 0                                        # 趨勢轉弱 → 全數現金


# ── 每個策略族在「它該有效的世界」要有反應(相對於虛無假設) ──
@lru_cache(maxsize=None)
def _excess(family: str, world: tuple) -> float:
    """策略族(事先固定參數)年化 − 每月再平衡基準年化,3 組種子平均(百分點)。"""
    kw, d = dict(world), []
    for sd in range(3):
        c, v = make_synthetic_panel(n_stocks=120, n_days=1500, seed=sd, **kw)
        P = Panel(c, v)
        d.append(metrics(run_strategy(P, PREREGISTERED_BY_FAMILY[family], Costs())[0])["cagr"]
                 - metrics(run_benchmark(P, Costs(), rebalance=21)[0])["cagr"])
    return float(np.mean(d) * 100)


NULL, MOMW, REVW, LVW = (), (("alpha", 0.002),), (("reversal", 0.6),), (("lowvol_alpha", 0.08),)


def test_families_respond_to_their_own_structure():
    assert _excess("mom", MOMW) - _excess("mom", NULL) > 12              # 動能世界裡動能策略大幅改善(實測約 +23)
    assert _excess("high52", MOMW) - _excess("high52", NULL) > 12
    assert _excess("rev", MOMW) < _excess("rev", NULL) - 6               # 反轉策略在動能世界裡明顯變差(實測約 −14)
    assert _excess("rev", REVW) - _excess("rev", NULL) > 3               # 反轉世界裡反轉策略改善(實測約 +7)
    assert _excess("lowvol", LVW) - _excess("lowvol", NULL) > 1.5        # 低波動世界裡低波動策略改善(實測約 +4)
    assert _excess("combo", MOMW) - _excess("combo", NULL) > 8           # 複合策略在動能與低波動世界都受益
    assert _excess("combo", LVW) - _excess("combo", NULL) > 1.5


def test_timing_has_no_alpha_in_any_world():
    for w in (NULL, MOMW, REVW, LVW):
        assert abs(_excess("timing", w) - _excess("timing", NULL)) < 3     # 擇時只改變曝險,不應憑空產生選股優勢


# ── 跨策略族比較與報告 ──
def test_walk_forward_families_and_report():
    c, v = make_synthetic_panel(n_stocks=120, n_days=2000, alpha=0.001, seed=1)
    res = walk_forward_families(Panel(c, v), ["mom", "lowvol", "timing"], n_boot=200, small=True)
    assert res["n_families"] == 3 and set(res["families"]) == {"mom", "lowvol", "timing"}
    for f, r in res["families"].items():
        wf = r["walk_forward"]
        assert abs(wf["bonferroni_p"] - min(1.0, wf["bootstrap"]["p_value_excess_le_0"] * 3)) < 1e-12, f      # 多重比較校正 = p × 族數
        assert r["preregistered"]["label"] == PREREGISTERED_BY_FAMILY[f].label()
    md = render_families_report(res)
    assert all(FAMILY_NAMES[f] in md for f in ("mom", "lowvol", "timing")) and "多重比較提醒" in md and "共比較 3 個策略族" in md
    assert "基準:買進持有" in md and "判定標準(未更動)" in md
    with pytest.raises(ValueError):
        walk_forward_families(Panel(c, v), ["no_such_family"])
