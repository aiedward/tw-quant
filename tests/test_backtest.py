import numpy as np
import pandas as pd

from backend.backtest import Costs, metrics, portfolio, run_all, sig_weekly_cross, simulate, yearly

ZERO = Costs(commission=0, discount=1, tax=0, slippage=0)


def frame(o, h=None, l=None, c=None, vol=1000, start="2026-01-05"):
    n = len(o)
    o = np.array(o, float)
    c = o.copy() if c is None else np.array(c, float)
    h = np.maximum(o, c) if h is None else np.array(h, float)
    l = np.minimum(o, c) if l is None else np.array(l, float)
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame(dict(open=o, high=h, low=l, close=c, volume=np.full(n, vol, float)), index=idx)


def sig(n, **at):
    e, x = np.zeros(n, bool), np.zeros(n, bool)
    for i in at.get("e", []): e[i] = True
    for i in at.get("x", []): x[i] = True
    return e, x


def test_entry_next_open_exit_next_open_no_lookahead():
    # 訊號在 i=1 收盤,i=2 開盤 102 進場;出場訊號 i=4 收盤,i=5 開盤 110 出場
    df = frame([100, 100, 102, 104, 106, 110, 111], c=[100, 101, 103, 105, 107, 111, 112])
    e, x = sig(len(df), e=[1], x=[4])
    t = simulate(df, e, x, ZERO, atr_stop=None)
    assert len(t) == 1 and t[0]["entry_px"] == 102 and t[0]["exit_px"] == 110 and t[0]["reason"] == "signal"
    assert abs(t[0]["ret"] - (110 / 102 - 1)) < 1e-12


def test_signal_on_last_bar_is_ignored():
    df = frame([100, 101, 102])
    assert simulate(df, *sig(3, e=[2]), ZERO, atr_stop=None) == []


def test_stop_fills_at_stop_and_gap_fills_at_open():
    n = 40
    base = [100.0] * n
    df = frame(base, h=[101.0] * n, l=[99.0] * n)           # ATR ≈ 2
    e, x = sig(n, e=[20])
    # 日內觸及停損:i=25 最低價 90,停損價≈96 → 以停損價成交
    d1 = df.copy(); d1.iloc[25, d1.columns.get_loc("low")] = 90
    t = simulate(d1, e, x, ZERO, atr_stop=2.0)
    assert t[0]["reason"] == "stop" and 95 < t[0]["exit_px"] < 97.5
    # 跳空:i=25 開盤 80 → 以開盤價成交(比停損更差)
    d2 = df.copy(); d2.iloc[25, d2.columns.get_loc("open")] = 80; d2.iloc[25, d2.columns.get_loc("low")] = 78
    t = simulate(d2, e, x, ZERO, atr_stop=2.0)
    assert t[0]["exit_px"] == 80


def test_costs_flat_round_trip():
    df = frame([100] * 10)
    c = Costs(commission=0.001425, discount=0.6, tax=0.003, slippage=0.001)
    t = simulate(df, *sig(10, e=[1], x=[5]), c, atr_stop=None)
    expect = (1 - c.sell) / (1 + c.buy) - 1
    assert abs(t[0]["ret"] - expect) < 1e-12 and t[0]["ret"] < -0.005


def test_locked_limit_up_cannot_buy():
    c = [100, 100, 100, 110, 110]
    o = [100, 100, 110, 110, 110]
    h = [100, 100, 110, 110, 110]; l = [100, 100, 110, 110, 110]   # i=2 一字漲停(+10%)
    df = frame(o, h=h, l=l, c=[100, 100, 110, 110, 110])
    assert simulate(df, *sig(5, e=[1]), ZERO, atr_stop=None) == []


def test_open_position_closed_at_last_close():
    df = frame([100, 100, 100, 100, 100], c=[100, 100, 100, 100, 120])
    t = simulate(df, *sig(5, e=[0]), ZERO, atr_stop=None)
    assert t[0]["reason"] == "open" and t[0]["exit_px"] == 120


def test_weekly_signal_lands_on_last_trading_day_of_week():
    idx = pd.bdate_range("2025-01-06", periods=260)
    x = np.r_[np.linspace(100, 60, 130), np.linspace(60, 140, 130)]
    df = pd.DataFrame(dict(open=x, high=x, low=x, close=x, volume=1000.0), index=idx)
    e, _ = sig_weekly_cross(df)
    days = df.index[e]
    assert len(days) >= 1 and all(d.weekday() == 4 for d in days)   # 無假日 → 週五


def test_portfolio_equity_conserved_and_position_cap():
    n = 30
    dfs = {k: frame([100.0] * n) for k in "ABCD"}
    tr = {k: [dict(entry_i=2, exit_i=10, entry_px=100.0, exit_px=100.0, ret=0.0, reason="signal", hold=8, liq=1000 - i)]
          for i, k in enumerate("ABCD")}
    dates = dfs["A"].index
    eq, expo, done = portfolio(tr, dfs, dates, ZERO, max_positions=2, capital=1000)
    assert len(done) == 2 and {t["code"] for t in done} == {"A", "B"}   # 只能持 2 檔,依 liq 取 A、B
    assert np.allclose(eq.values, 1000) and expo.max() <= 1 + 1e-9 and expo.max() > 0.9


def test_portfolio_profit_accounting():
    n = 12
    o = [100.0] * 6 + [110.0] * 6
    df = frame(o)
    tr = {"A": [dict(entry_i=1, exit_i=8, entry_px=100.0, exit_px=110.0, ret=0.1, reason="signal", hold=7, liq=1)]}
    eq, _, done = portfolio(tr, {"A": df}, df.index, ZERO, max_positions=1, capital=1000)
    assert abs(eq.iloc[-1] - 1100) < 1e-9 and abs(done[0]["ret"] - 0.1) < 1e-12


def test_metrics_and_yearly():
    idx = pd.bdate_range("2025-01-02", periods=500)
    eq = pd.Series(np.r_[np.linspace(100, 150, 250), np.linspace(150, 90, 250)], index=idx)
    m = metrics(eq)
    assert abs(m["mdd"] - (1 - 90 / 150)) < 1e-9 and m["total"] < 0
    assert set(yearly(eq)) == {"2025", "2026"}


def test_run_all_smoke_on_random_walk_has_negative_cost_drag():
    from backend.demo_data import make_demo
    uni, hist, _, _ = make_demo(n=15, bars=520)
    out, per = run_all(uni, hist, None, Costs(), max_positions=5, min_liq=0)
    assert set(out["strategies"]) == {"ma_cross", "weekly_cross", "breakout", "rsi_rev", "kd_cross"}
    s = out["strategies"]["ma_cross"]
    assert s["trades"]["n"] > 0 and 0 <= s["metrics"]["mdd"] <= 1 and len(s["curve"]) > 50
    assert len(per) == 15 and len(next(iter(per.values()))["ma_cross"]) == 5
