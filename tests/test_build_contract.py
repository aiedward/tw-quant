"""資料管線輸出與前端/Worker 的契約:欄位存在、精簡檔足夠 Worker 使用。"""
import json

from backend.build_data import build
from backend.demo_data import make_demo


def test_build_outputs_stocks_and_slim_screen_file(tmp_path):
    uni, hist, inst, fund = make_demo(n=12, bars=400)
    meta = build(uni, hist, inst, demo=True, out_dir=tmp_path, fund=fund)
    full = json.loads((tmp_path / "stocks.json").read_text(encoding="utf-8"))
    slim = json.loads((tmp_path / "screen.json").read_text(encoding="utf-8"))
    assert meta["count"] == 12 and len(slim["stocks"]) == len(full["stocks"]) == 12
    assert slim["meta"]["asof"] == full["meta"]["asof"] and slim["meta"]["demo"] is True
    need = {"code", "name", "market", "close", "score", "inst_streak", "golden_d", "golden_w", "plan"}
    assert all(need <= set(r) for r in slim["stocks"])
    assert (tmp_path / "screen.json").stat().st_size < (tmp_path / "stocks.json").stat().st_size / 2   # 確實精簡
    assert all(("buy_low" in r["plan"] and "buy_high" in r["plan"]) for r in slim["stocks"] if r["plan"])
    assert (tmp_path / "hist" / f"{uni['code'].iloc[0]}.json").exists()
