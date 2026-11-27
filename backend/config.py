"""集中設定。可用環境變數覆寫。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(os.getenv("OUT_DIR", ROOT / "web" / "public" / "data"))

HIST_PERIOD = os.getenv("HIST_PERIOD", "5y")      # yfinance 歷史長度(K 線/週線/回測共用,前端只輸出最後 HIST_BARS_OUT 根)
HIST_BARS_OUT = int(os.getenv("HIST_BARS_OUT", "260"))  # 前端 K 線輸出根數
YF_BATCH = int(os.getenv("YF_BATCH", "100"))

INST_LOOKBACK_DAYS = int(os.getenv("INST_LOOKBACK_DAYS", "10"))  # 往回找幾個交易日的法人資料
GOLDEN_DAILY = (5, 20)    # 日線黃金交叉:MA5 上穿 MA20
GOLDEN_WEEKLY = (5, 10)   # 週線黃金交叉:週 MA5 上穿 週 MA10
GOLDEN_WITHIN = int(os.getenv("GOLDEN_WITHIN", "5"))  # 近幾根內算「剛交叉」

HTTP_TIMEOUT = 30
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; tw-quant-dashboard/0.1)"}
