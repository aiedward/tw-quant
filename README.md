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
- 比對:代號(括號內)與公司名;2 字名稱需有財經語境才算;泛稱(如「中華」「台灣」)不比對。**ETF(`00` 開頭,如 0050、00878、006208、00679B)與一般股票同樣以名稱與括號內代號比對**;沒有括號或後綴的裸數字(如「0050」「2026」)一律不比對,以免誤判年份。
- 評分:標題關鍵字詞典 + 否定詞處理 → 時間衰減加權(半衰期 3 天)→ 向中性收縮 → 0~100。**沒有新聞的個股消息面為「無資料」,不計入綜合分,不是 50 分。**
- 目標價:從標題抽取(「調升至 1,100 元」取終點、美元報價略過),須落在現價的 0.3~3 倍;僅供參考。
- 選配 LLM 評分:`pip install anthropic`,設定 `NEWS_LLM=1` 與 `ANTHROPIC_API_KEY` 後以 Claude 對標題打分;失敗自動退回詞典。
- 限制:只看標題、不懂反諷;詞典是啟發式,不是訓練出的模型。

## Telegram 推播設定(Phase 6)
推播由 Cloudflare Worker 排程執行(App 關閉也會通知):盤中每 5 分鐘檢查價格警示、持股停損/停利、漲跌停、爆量;收盤後推播大盤燈號變色與選股摘要。規則由 App 同步到 Worker。

1. **建立 Bot**:Telegram 搜尋 `@BotFather` → `/newbot` → 取得 token(長得像 `123456:ABC-...`)。**token 等同密碼,不要貼到聊天、issue 或 repo。**
2. 對你的新 Bot 傳任意一句話(否則 Bot 不能主動傳訊給你)。
3. **取得 chat id**:瀏覽器開 `https://api.telegram.org/bot<你的TOKEN>/getUpdates`,找 `"chat":{"id":123456789,...}` 的數字。
4. **部署 Worker**(在 `worker/` 目錄)。以下以 **Windows PowerShell** 為準;macOS/Linux 把變數寫法改成 `k=$(...)` 與 `printf '%s' "$k" | ...`。

   **先確認本機是最新版**(落後會部署到舊程式):
   ```powershell
   git pull
   git log --oneline -1          # 對照 GitHub 上最新的 commit
   ```
   ```powershell
   cd worker
   npx wrangler login
   npx wrangler kv namespace create ALERTS      # 本 repo 的 wrangler.toml 已含作者的 KV id;若你自己建立新的 namespace,才需把輸出的 id 填進去
   Select-String -Path wrangler.toml -Pattern "REPLACE_WITH"    # 不應有任何輸出
   npx wrangler deploy                          # 先部署;機密在部署後設定,設定後立即生效
   ```
   存兩個 Telegram 機密(提示出現時貼上,畫面不顯示是正常的):
   ```powershell
   npx wrangler secret put TELEGRAM_TOKEN
   npx wrangler secret put TELEGRAM_CHAT_ID
   ```
   **SYNC_KEY 請用變數 + 管線,不要靠剪貼簿**(從文件複製指令會蓋掉剪貼簿)。在**同一個視窗**依序執行:
   ```powershell
   $k = node -e "console.log(require('crypto').randomBytes(16).toString('hex'))"
   $k.Length                                    # 應為 32
   $k | npx wrangler secret put SYNC_KEY
   Invoke-RestMethod -Uri "https://<你的Worker網址>/rules" -Headers @{Authorization="Bearer $k"}   # 成功會印出 rules;401 請等 30 秒再試
   ```
   要把同一把金鑰帶進 App:最後執行 `Set-Clipboard $k`,**之後不要再複製任何東西**,直接到 App 的「警示」頁貼上。

   部署後**用行為確認新版上線**:瀏覽器開 `https://<你的Worker網址>/health`,看到 JSON 才算。`Current Version ID` 每次部署都會變,**不能**拿來判斷程式有沒有更新;也可看 `Total Upload` 大小是否符合預期。
5. repo → Settings → Secrets and variables → Actions → **Variables** 新增 `QUOTE_PROXY_URL` = Worker 網址(`https://tw-quote-proxy.<你的子網域>.workers.dev`,**結尾不要加斜線或路徑**),然後到 Actions 選 **Run workflow**(開一個全新的 run;網址是建置時寫進網站的,不重跑不會生效)。
6. 網站 →「警示」頁 → 貼上同樣的 **同步金鑰** → 按「測試推播」。之後新增警示/持股/自選股會自動同步。

**`/health` 欄位判讀**(不需授權,只回報狀態、不含機密的值):

| 欄位 | 正常 | 異常代表 |
|---|---|---|
| `sync_key.set` | `true` | `false`:`SYNC_KEY` 沒存進 Worker |
| `sync_key.length` | 32 | 貼上時多/少字元 |
| `sync_key.long_enough` | `true` | `false`:少於 16 字元,Worker 一律拒絕 |
| `sync_key.had_whitespace` | `false` | `true`:機密帶空白或換行(Worker 已自動忽略) |
| `telegram_token_set` / `telegram_chat_id_set` / `kv_bound` | `true` | 對應機密或 KV 未設定 |

**常見錯誤**:`同步金鑰錯誤` → 兩邊金鑰不同,或瀏覽器自動填入了別的密碼(清空欄位再貼);`telegram 400 ... chat not found` → chat id 錯或沒先對 Bot 傳過訊息;`telegram 401` → token 錯。

安全:`/rules`、`/test` 需 `Authorization: Bearer <SYNC_KEY>`,金鑰只放標頭、不放網址;Telegram token 只存在 Worker 機密,不會進入網頁或日誌。同一規則同一天只通知一次;休市日自動略過。
測試:`node --test worker/*.test.mjs`(判斷邏輯 + 假的 KV/Telegram 整合測試)。

## 維運注意事項
- **重跑 workflow**:要全新資料與部署,用 **Run workflow**(開新的 run)。**Re-run failed jobs** 只重跑失敗的 job;**Re-run all jobs** 會重跑整個 run。Pages 成品名稱含 `run_attempt`,所以重跑不會再出現 "Multiple artifacts named github-pages"。
- **更新 Worker**:先 `git pull` 並確認 `git log --oneline -1`,再 `npx wrangler deploy`,最後用 `/health` 驗證。
- 事件與教訓:`docs/WORKLOG.md`;協作守則:`.claude/skills/tw-quant-ops/SKILL.md`。

## 功能與狀態
| 階段 | 內容 | 狀態 |
|---|---|---|
| 1 | 全市場資料管線、選股器、K 線頁、PWA | ✅ |
| 2 | 五維評分/雷達圖、買進區間/停利/停損/風險報酬比 | ✅ |
| 3 | 大盤風險燈號(加權、費半、VIX、台幣、台指期基差)、持股集中度/最大回撤/VaR/Beta | ✅ |
| 4 | 策略回測(5 種價格型策略、組合層、含交易成本) | ✅ |
| 5 | 新聞情緒、新聞目標價、消息面計分 | ✅ |
| 6 | Telegram 推播(盤中警示 + 收盤後摘要) | ✅ 需自行部署 Worker |
| 7 | 策略研究框架:7 個策略族(個股動能、短期反轉、低波動、52 週高點、複合、全市場擇時、**法人連買**)以同一把尺做 walk-forward 比較,目標「樣本外年化 ≥ 買進持有 2 倍且回撤不高於基準」,含多重比較校正,見 `docs/RESEARCH_MOMENTUM.md`;法人連買需下載歷史法人資料,用 Actions → *Institutional-flow research*(可續抓) | ✅ 框架;**個股動能已在真實資料驗證不達標(RES-02)**,其他策略族待在真實資料執行;法人歷史端點未驗證 |

### 已知缺口(尚未實作)
- **產業面**:沒有產業分類,因此沒有產業新聞情緒與「產業集中度」。
- **外資期貨未平倉量**:大盤風險燈號目前只用台指期基差。
- **FinMind**:未整合(基本面改用 TWSE/TPEx 開放資料)。
- **法人籌碼回測**:缺歷史資料來源,無法回測。
- **官方端點解析**沒有自動化測試(無法取得真實回應當測試資料);端點改版時 build 會顯示警告但不一定失敗,建議留意 Actions 日誌的 `wrote N stocks` 與各 `skipped` 警告。

> 量化模型輸出僅供研究參考,不構成投資建議。
