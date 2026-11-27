# 台股量化操盤儀表(Phase 1 MVP)

全市場選股器 + TradingView 風格 K 線 + 價格警示的 PWA。

```
GitHub Actions(每日 17:30 台灣時間)/ Colab(手動)
   └ backend/  TWSE·TPEx 官方資料 + yfinance → web/public/data/*.json
web/            Vite + React + lightweight-charts → GitHub Pages(可加入主畫面)
worker/         Cloudflare Worker:TWSE 即時報價代理(CORS)
```

## 本機試跑(離線 DEMO,合成資料)
```bash
pip install -r requirements.txt && python -m pytest -q tests
python -m backend.build_data --demo
cd web && npm install && npm run dev
```

## 正式資料
```bash
python -m backend.build_data --limit 30   # 先小量檢查官方欄位解析
python -m backend.build_data              # 全市場
```
**首次執行請檢查 log**:TWSE T86、TPEx 三大法人端點的欄位解析尚未用真實回應驗證,若改版只需調整 `backend/sources.py`。

## 部署
1. push 到 https://github.com/aiedward/tw-quant;Settings → Pages → Source 選 *GitHub Actions*。
2. `cd worker && npx wrangler deploy`,把 `ALLOW_ORIGIN` 改成你的 Pages 網域。
3. Repo → Settings → Variables 新增 `QUOTE_PROXY_URL`(Worker 網址),再重跑 workflow。
4. Colab:開 `notebooks/colab_runner.ipynb`,改 `REPO` 後依序執行。

## 回測說明
- 訊號當日收盤確認、次日開盤成交;停損以盤中最低價判斷(跳空以開盤價成交);含手續費、證交稅、滑價;漲停鎖死買不到會跳過。
- 引擎用「零漂移隨機漫步 + 隨機訊號」做過虛無假設檢驗(30 組樣本,MA 交叉 − 隨機 = +2.1%,t=0.55),確認沒有偷看未來的系統性偏差。
- **無法回測法人籌碼**(官方只提供近期資料、無歷史來源);股票池只含目前仍上市櫃者(倖存者偏差);參數固定、未最佳化。

## 消息面(新聞情緒)
- 來源:免費 RSS(Yahoo 股市、自由財經、經濟日報、鉅亨、Google 新聞)+ 成交值前 120 大個股的 Google 新聞搜尋。網址在 `backend/news.py` 的 `FEEDS`,**尚未用真實連線驗證**,執行 log 會列出每個來源抓到幾則。
- 比對:代號(括號內)與公司名;2 字名稱需有財經語境才算;ETF 與泛稱不比對。
- 評分:標題關鍵字詞典 + 否定詞處理 → 時間衰減加權(半衰期 3 天)→ 向中性收縮 → 0~100。**沒有新聞的個股消息面為「無資料」,不計入綜合分,不是 50 分。**
- 目標價:從標題抽取(「調升至 1,100 元」取終點、美元報價略過),須落在現價的 0.3~3 倍;僅供參考。
- 選配 LLM 評分:`pip install anthropic`,設定 `NEWS_LLM=1` 與 `ANTHROPIC_API_KEY` 後以 Claude 對標題打分;失敗自動退回詞典。
- 限制:只看標題、不懂反諷;詞典是啟發式,不是訓練出的模型。

## Roadmap
Phase 2 ✅ 五維評分/雷達圖/買賣區間(消息面待 Phase 5) · Phase 3 ✅ 大盤風險燈號(加權、費半、VIX、台幣、台指期基差)+ 持股集中度/最大回撤/VaR/Beta · Phase 4 回測 · Phase 5 ✅ 新聞情緒/新聞目標價 · Telegram 推播

> 量化模型輸出僅供研究參考,不構成投資建議。
