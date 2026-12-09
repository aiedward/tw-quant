# 工作日誌(WORKLOG)

專案:台股量化操盤儀表(`aiedward/tw-quant`)
網站:https://aiedward.github.io/tw-quant/ ・ Worker:https://tw-quote-proxy.aiedward-tw.workers.dev
維護原則:每次發生事件(錯誤、誤判、部署問題)就在「事件紀錄」新增一筆,並同步更新 `.claude/skills/tw-quant-ops/SKILL.md` 的對應守則。

---

## 一、時間線(2026-11-27)

| Commit | 內容 |
|---|---|
| `1bc5bf9` | Phase 1:TWSE/TPEx/yfinance 資料管線、選股器、K 線頁、PWA、報價代理 |
| `ce8b9cb` | Phase 2:五維評分/雷達圖、買進區間/停利/停損/風險報酬比 |
| `29fcace` | Phase 3:大盤風險燈號、持股集中度/最大回撤/VaR/Beta |
| `9340232` | CI:actions 升級到 Node 24 版本 |
| `4431a5e` | Phase 4:策略回測(5 種策略、組合層、含成本) |
| `36bc854` | Phase 5:新聞情緒、個股比對、新聞目標價、消息面計分 |
| `b25d355` | Phase 6:Telegram 推播(Cloudflare Worker,規則同步 + 盤中/收盤後排程) |
| `febfc0d` | 修正:手機版回測頁橫向溢出;README 狀態表與已知缺口 |
| `a435aa8` | CI:Pages 成品名稱含 `run_attempt`(修正重跑時的重複成品錯誤) |
| `f28adb6` | Worker:容忍金鑰空白、新增 `/health` 診斷;提交 KV namespace id |
| `4cd62b6` | 2026-12-09:取消新聞比對對 ETF(`00` 開頭)的排除;代號比對支援 ETF 5~6 碼(INC-15) |

---

## 二、事件紀錄

格式:現象 → 根因 → 修正 → 預防。「我的錯」代表是我(助理)的判斷或指示有問題。

### INC-01 第一次部署 Pages 回 404
- **現象**:`deploy` 失敗,`Failed to create deployment (status: 404)`。
- **根因**:repo 尚未啟用 GitHub Pages(使用者端設定)。
- **修正**:Settings → Pages → Source 選 GitHub Actions,重跑 deploy。
- **預防**:README 部署第 1 步已寫明。

### INC-02 Node.js 20 棄用警告
- **現象**:每次 run 都有 "Node.js 20 is deprecated" 警告。
- **修正**:讀各 action 的 `action.yml` 確認 `runs.using`,升級為 checkout v7、setup-python v7、setup-node v7、upload-pages-artifact v5、deploy-pages v5(deploy-pages v4 仍是 node20)。
- **預防**:升級前先讀 `action.yml` 與破壞性變更說明,不憑記憶判斷版本。

### INC-03 README 路線圖標記遺失(我的錯)
- **現象**:README 的 Phase 4 沒有 ✅。
- **根因**:用 `sed` 做字串替換,目標字串不吻合,**靜默失敗**,我沒有檢查。
- **修正**:改寫為「功能與狀態」表格。
- **預防**:腳本化修改一律 `assert` 目標字串存在(Skill 二-6)。

### INC-04 手機版「回測」頁橫向溢出(我的錯:檢查方式誤判)
- **現象**:手機寬度 390px 時整頁被撐到 686px。
- **根因**:「逐年報酬」表格放在卡片內、沒有捲動容器,而全站 CSS 給所有 `table` 設了 `min-width: 640px`。
- **為什麼我第一次沒發現**:用 `isMobile` 模擬,並以 `scrollWidth <= innerWidth` 判斷。內容太寬時模擬視窗會被一起撐大,兩個數字相等,於是顯示 ✓。
- **修正**:該表格加 `compact` class(`min-width: 0`);改用固定寬度 viewport 量測 `scrollWidth` 與 `clientWidth`,測 320/360/390/768/1280 × 6 個頁面,全數通過。
- **預防**:Skill 二-5。

### INC-05 測試本身的品質問題(我的錯),以及變異測試的發現
- **現象**:重讀測試時發現三處不及格:
  1. `assert sentiment(x) == sentiment(x)`(恆真式);
  2. `assert.equal((await f(), 502).status ?? 502, 502)`(逗號運算子,恆真);
  3. `assert.match(skipped ?? 'sent', /sent|holiday/)`(過寬,任何結果都過)。
- **變異測試結果**:故意拿掉 Worker 金鑰比對的長度檢查,**測試沒有失敗**。這代表「真實金鑰的前綴」會被授權通過。
- **修正**:三處斷言改為具體;新增「金鑰前綴 / 比金鑰更長」的授權測試,再重跑同一個變異,確認會失敗。後續對 `trim` 與 `/health` 也做了變異(拿掉 trim、health 謊報、health 洩漏金鑰),均被抓到。
- **預防**:Skill 二-2、二-3。

### INC-06 情緒詞典缺陷(測試抓到)
- **現象**:`獲利不如預期` 只有 -0.66(應明顯偏空);`營收未見衰退` 判成負面;`鴻海 財測不佳 下修` 沒比對到公司。
- **根因**:
  - 「獲利」「訂單」是名詞,本身沒有方向,卻被當成利多詞;
  - 否定偵測只看情緒詞的前一個字,「未**見**衰退」中間隔了一字;
  - 2 字公司名稱需有財經語境才比對,語境詞表漏了「財測」「下修」等。
- **修正**:移除名詞;否定改為往前看 3 字、遇標點/空白截斷、排除「未來」「不僅」;補齊語境詞。
- **預防**:Skill 二-8。

### INC-07 回測「零成本下賺 30%」的疑慮(虛驚,已查清)
- **現象**:在零漂移隨機漫步上,趨勢策略零成本仍賺約 30%,懷疑引擎偷看未來。
- **查證**:價格的算術期望值為正(約 σ²/2),隨機訊號本身也賺 17%、買進持有 15%;加大到 30 組樣本,MA 交叉 − 隨機 = +2.1%,t = 0.55,無顯著差異。
- **結論**:引擎沒有偷看未來的系統性偏差;正報酬來自資料的正漂移。
- **預防**:Skill 二-4(回測一律與隨機訊號對照)。

### INC-08 `wrangler deploy` 失敗:KV id 還是佔位字串(我的錯)
- **現象**:`KV namespace 'REPLACE_WITH_KV_NAMESPACE_ID' is not valid`。
- **根因**:我在 `wrangler.toml` 留了佔位字串,指示又沒要求使用者確認已替換。
- **修正**:提供 `Select-String` 檢查指令;之後把真實 KV id(非機密)提交進 repo。
- **預防**:Skill 一-3。

### INC-09 `Multiple artifacts named "github-pages"`(我的錯:用詞模糊 + workflow 不抗重跑)
- **現象**:`deploy` 失敗,同一個 run 內出現 2 個同名成品。
- **查證**:讀 `upload-pages-artifact@v5` 的 `action.yml`,確認它每次呼叫只上傳一份;我們只呼叫一次。所以必然是 `build` 在同一個 run 被重跑。
- **根因**:我叫使用者「重跑 workflow」,沒有區分 *Run workflow* 與 *Re-run all jobs*;且 workflow 本身對重跑不穩健。
- **修正**:成品名稱改為 `github-pages-${{ github.run_attempt }}`,由 `build.outputs.artifact` 傳給 `deploy`(只重跑 deploy 時 `run_attempt` 會變,所以不能在 deploy 重算)。使用者回報部署成功。
- **預防**:Skill 一-5、三。

### INC-10 SYNC_KEY 長時間 401(我的錯:多重)
- **現象**:App「測試推播」回「同步金鑰錯誤」,後續用指令直接驗證也回 401。
- **過程與錯誤**:
  1. 我設計的驗證流程是「金鑰放剪貼簿、中間不要複製別的」,但使用者必須從對話**複製指令**才能執行,剪貼簿因此被覆蓋,`Get-Clipboard` 讀到的不是金鑰。**這個流程在設計上就不可能成功。**
  2. 我說「`Current Version ID` 與上次不同,就代表新版上線」。**錯誤**:每次 deploy 都會產生新的版本 ID。
  3. 使用者本機停在 `b25d355`(也沒 fetch),部署的其實是舊程式碼;線索是 `Total Upload: 16.50 KiB` 與第一次部署完全相同(新版原始碼比舊版多約 0.7 KiB)。
- **修正**:Worker 新增 `/health`(只回報是否設定、長度、是否帶空白,不回傳值);金鑰比對前先 `trim`;改用「同一個 PowerShell 視窗的變數 + `$k | wrangler secret put`」的流程;錯誤訊息附 `/health` 連結。使用者驗證:`/health` 正常、指令驗證成功、App 同步成功、Telegram 收到測試訊息。
- **未完全確定的部分**:最初(使用者手動輸入金鑰時)那次 401 的確切原因沒有被定位,可能是兩邊金鑰不一致或瀏覽器自動填入;最後以「重新產生金鑰並全程用變數」解決。
- **預防**:Skill 一-2、一-4、一-7、一-8。

### INC-11 本機落後遠端卻直接部署(我的錯)
- **現象**:使用者 `git log` 為 `b25d355`,而 `origin/main` 在他本機也停在同一點。
- **根因**:我給了「`git pull` → 部署」的步驟,但沒有要求他**確認 commit** 再往下,也沒有先處理他本機修改過的 `wrangler.toml` 會讓 pull 衝突的問題。
- **修正**:`git checkout -- worker/wrangler.toml` 後 `git pull`,並以 `git log --oneline -1` 對照預期 commit。
- **預防**:Skill 一-3。

### INC-12 指令假設為 bash(我的錯)
- **現象**:README 與指引中用了 `openssl rand -hex 16`;使用者是 Windows + PowerShell。
- **修正**:改用 `node -e "console.log(require('crypto').randomBytes(16).toString('hex'))"`;README 已更新。
- **預防**:Skill 一-1。

### INC-13 Colab notebook:資料夾已存在但不是 repo 時會失敗(稽核時主動發現)
- **現象**:cell 2 只用 `os.path.exists(WORK)` 判斷要 clone 或 pull。若你先在 Drive 手動建好空的 `MyDrive/tw-quant`,會走 `git pull` 分支,得到 `fatal: not a git repository`,接著 `requirements.txt` 也找不到。(已在本機實際重現。)
- **確認項**:clone 位置 `WORK = '/content/drive/MyDrive/tw-quant'` 本來就正確,全檔案只有這一處設定。
- **修正**:改為判斷是否有 `.git`:已是 repo → `pull --ff-only`;不存在或是空資料夾 → clone;**非空且不是 repo → 報錯,不動你的檔案**。快速檢查 cell 加上 `--no-backtest --no-news`。四種資料夾狀態都用真實 `git clone` 測過。
- **未驗證**:沒有在真正的 Colab 執行(沙箱無法掛載 Drive)。尚未量測 Drive 掛載路徑上寫入約 2,000 個小檔(`web/public/data/hist/`)的速度;若很慢,可設定環境變數 `OUT_DIR` 指向本機 `/content/out`,最後再壓縮存回 Drive。
- **預防**:Skill 三(Colab/Drive)。

### INC-14 專案放在工作階段「主要工作目錄」之外(我的錯,2026-12-09 處理)
- **現象**:使用者在 Claude App 看不到專案檔案(`README.md`、`docs/WORKLOG.md` 等)。
- **根因**:我從頭到尾在 `/home/user/tw-quant-dashboard` 工作;使用者授權 GitHub 後,系統把 `/home/user/tw-quant`(當時是空的 clone)設為工作階段的**主要工作目錄**。App 只能開啟主要工作目錄內的檔案,所以專案檔案不在它看得到的範圍。我在環境更新訊息裡看到主要目錄改變,卻沒有確認專案是否仍在其下。
- **發現**:使用者要求「檢查本專案放在本機的路徑」時才查出。
- **修正**:在主要工作目錄 fetch 並檢出 `main`(`e3feece`),與舊副本逐檔比對 55 個已追蹤檔案內容完全一致;補設追蹤分支;在新位置跑 Python 37、Worker 22、前端 8 項測試全過。之後一律在 `/home/user/tw-quant` 工作。舊副本 `/home/user/tw-quant-dashboard` 內容相同、**未刪除**,不要再用它,以免兩份分歧。
- **範圍說明**:這只處理雲端工作階段內的路徑。使用者 Windows 電腦上的 `C:\Users\Edward\tw-quant` 我無法驗證(沒有電腦連線到這個工作階段)。
- **預防**:Skill 五。

### INC-15 取消 ETF(`00` 開頭)篩選;順帶發現一個空洞測試與一個代號比對缺口(2026-12-09)
- **需求**:取消 ETF「00 開頭」的篩選機制。
- **查證**:全專案只有**一處**在排除 `00` 開頭標的:`backend/news.py` 建立公司名稱索引時略過它們。`backend/sources.py` 的 `_is_equity` 反而是**放行** ETF(只排除權證、特別股等),所以資料管線、評分、回測、選股器本來就包含 ETF,這部分未更動。
- **影響**:新聞標題裡的 ETF 名稱(「元大台灣50」「國泰永續高股息」)比對不到;成交值前 120 大(多為 ETF)的 Google 新聞搜尋結果因此被浪費。
- **修正**:移除該排除條件(`4cd62b6`)。
- **順帶發現的缺口(我先前的疏漏)**:代號比對只認 4 位數,5~6 碼的 ETF 代號(`00878`、`006208`、`00679B`)連括號代號都比對不到。已改為同時支援 ETF 格式。
- **我的測試有漏洞**:`test_news.py` 原本用「台灣50」斷言「ETF 不比對」,但該字串本來就不含「元大台灣50」,不論有沒有排除機制都會通過,是**空洞的斷言**。已改為有效的測試。
- **驗證**:改動前後比對同一批標題,ETF 名稱與代號都能比對到,一般股票與「年份不誤判」行為不變;變異測試(恢復排除、代號只認 4 碼、股票池排除 ETF)皆被抓到;測試 37 → 57 項。
- **行為變化(預期內)**:提到 ETF 的新聞改歸屬該 ETF,不再算入「市場新聞情緒」;ETF 沒有本益比等基本面,基本面維度為「無資料」並重新正規化權重(與其他缺資料的標的一致)。
- **未驗證**:未在真實新聞來源上跑過;真實資料下 ETF 的新聞比對品質(是否有誤判)要看下一次 Actions 的 `news: N 則、比對到 M 檔`。
- **流程失誤(我的錯)**:更新文件的腳本犯了兩個錯。(1) 防重複的檢查(`"INC-15" not in s`)放在我剛插入含「INC-15」字樣的內容**之後**,所以必然失敗,連續兩次;(2) 第一次失敗後,指令之間沒有串接,仍照常 `commit`/`push`,導致 `4cd62b6` 只含程式、測試與 README,日誌與 Skill 漏掉。第二次嘗試時我宣稱用 `set -e` 串接,但它**沒有真的擋住**後續指令。本次改為:先做所有檢查再修改,並在提交前明確驗證寫入結果。
- **預防**:Skill 二-3、二-6。

---

## 三、驗證狀態

| 項目 | 層級 | 狀態 |
|---|---|---|
| Python 37、Worker 22、前端 8 項測試 | 單元/整合(假資料) | ✅ |
| 全新 clone + 乾淨 venv + `npm ci` + `/tw-quant/` 路徑建置 | 完整性 | ✅ |
| 6 個頁面 × 5 種寬度無橫向溢出;PWA 離線 | 瀏覽器(DEMO 資料) | ✅ |
| Phase 1–5 在真實資料上運作 | 真實環境 | ✅ 使用者已確認 |
| Pages 部署(成品名稱修正後) | 真實環境 | ✅ 使用者已確認 |
| Worker 部署、機密設定、`/health` | 真實環境 | ✅ |
| 規則同步、手動測試推播 | 真實環境 | ✅ 使用者在 Telegram 收到 |
| 收盤後自動推播(選股摘要) | 真實環境 | ⏳ 尚未回報 |
| 盤中自動推播(警示/停損停利/漲跌停/爆量) | 真實環境 | ⏳ 需交易日盤中;TWSE 即時報價欄位未用真實回應驗證 |
| Colab notebook 的 clone 邏輯(四種資料夾狀態) | 本機真實 git clone | ✅ 邏輯;❌ 未在真正 Colab 執行 |
| 官方端點解析(T86、TPEx、基本面、期交所基差、新聞 RSS) | — | 無自動化測試,依賴使用者回報 |

---

## 四、待辦

1. **資料品質閘門**(優先):workflow 檢查股票數、資料日;失敗則保留上一版網站,並以 Telegram 通知。
2. 產業分類與產業集中度;產業新聞情緒。
3. 外資期貨未平倉量(大盤燈號)。
4. FinMind 整合(原需求的資料來源之一,目前未使用)。
5. 驗證收盤後與盤中的自動推播;若異常以 `npx wrangler tail` 取得日誌。
