from backend.scoring import composite, evaluate, trade_plan

BASE = dict(close=100.0, ma5=102, ma20=98, ma60=90, ma60_up=True, rsi=60, k=70, d=60, atr=2.0,
            golden_d=True, golden_w=False, avg_vol20=3_000_000, high60=112, low20=94, mdd=15,
            inst_streak=4, inst_net_3d=300_000, pe=11, pb=1.4, dy=5, rev_yoy=12)


def test_all_dims_scored_and_weights_sum_to_one():
    e = evaluate(dict(BASE))
    assert e["scores"]["news"] is None and e["score"] is not None
    assert abs(sum(e["weights_used"].values()) - 1) < 1e-3 and "news" not in e["weights_used"]
    assert all(0 <= v <= 100 for v in e["scores"].values() if v is not None)


def test_missing_dims_renormalize_not_zero():
    score, used = composite({"tech": 80, "chips": None, "fund": 80, "news": None, "risk": 80})
    assert score == 80 and abs(sum(used.values()) - 1) < 1e-3


def test_strong_beats_weak():
    weak = dict(BASE, close=80, ma5=79, ma20=90, ma60=100, ma60_up=False, rsi=30, k=20, d=30,
                golden_d=False, inst_streak=0, inst_net_3d=-500_000, pe=-5, pb=5, dy=0, rev_yoy=-30, mdd=45)
    assert evaluate(dict(BASE))["score"] > evaluate(weak)["score"] + 25


def test_trade_plan_geometry():
    p = trade_plan(dict(BASE))
    assert p["stop"] < p["buy_low"] <= p["entry"] <= p["buy_high"] <= BASE["close"] < p["target"]
    assert p["rr"] > 0 and p["target"] <= p["entry"] + 6 * BASE["atr"] + 0.01
    assert trade_plan(dict(BASE, atr=None)) is None
