import numpy as np
import pandas as pd

from backend.market import compute_market_risk, lin


def series(path, start=100.0):
    idx = pd.bdate_range(end="2026-11-27", periods=len(path))
    return pd.Series(start * np.cumprod(1 + np.asarray(path)), index=idx)


def test_lin_both_directions_and_clip():
    assert lin(3, 3, -5) == 0 and lin(-5, 3, -5) == 100 and lin(-20, 3, -5) == 100
    assert lin(12, 12, 35) == 0 and abs(lin(23.5, 12, 35) - 50) < 1e-9


def test_calm_uptrend_is_green():
    rng = np.random.default_rng(1)
    t = series(rng.normal(0.0008, 0.004, 200))
    r = compute_market_risk(t, series(rng.normal(0.001, 0.008, 200)), series([0] * 200, 14), series([0] * 200, 31), 0.1)
    assert r["light"] == "green" and r["score"] < 35


def test_crash_is_red():
    rng = np.random.default_rng(2)
    path = np.r_[rng.normal(0.0005, 0.006, 150), rng.normal(-0.012, 0.02, 50)]
    sox = series(np.r_[np.zeros(190), [-0.04] * 10], 5000)
    r = compute_market_risk(series(path), sox, series([0] * 200, 35), series(np.r_[np.zeros(195), [0.004] * 5], 31), -1.2)
    assert r["light"] == "red" and r["score"] >= 60


def test_missing_factors_renormalize_and_insufficient():
    rng = np.random.default_rng(3)
    t = series(rng.normal(0.0005, 0.006, 200))
    r = compute_market_risk(t)  # 只有 trend/dd/vol
    assert abs(sum(f["weight"] for f in r["factors"]) - 1) < 1e-2 and len(r["missing"]) == 4
    assert compute_market_risk(t.tail(30))["light"] == "unknown"
