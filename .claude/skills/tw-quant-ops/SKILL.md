---
name: tw-quant-ops
description: 台股量化儀表專案(tw-quant)的維運與協作守則。當要「手把手引導使用者部署或設定」(Cloudflare Worker、GitHub Actions/Pages、Telegram、金鑰與機密)、「撰寫或審查本專案的測試與驗證」、「排查部署/推播/401 之類的問題」、或「修改 worker/、.github/workflows/、README 的部署步驟」時使用。內容來自 2026-11-27 實際踩過的錯誤,每一條都有對應的事件編號(見 docs/WORKLOG.md)。
---

# tw-quant 維運守則

先讀這份,再動手。事件細節在 `docs/WORKLOG.md`(INC-xx)。

## 一、手把手引導使用者操作

使用者在自己的電腦上操作、我看不到他的畫面。所以指令與判讀要能讓他獨立完成,並能把結果回報給我。

1. **先確認作業系統與 shell。** 本專案使用者是 Windows + PowerShell(`C:\Users\Edward\tw-quant`)。不要假設有 `bash`、`openssl`、`curl`、`export`。需要隨機金鑰時用跨平台的 `node -e "console.log(require('crypto').randomBytes(16).toString('hex'))"`。(INC-12)
2. **機密不進對話、也不靠剪貼簿跨步驟。**
   - 在**同一個 PowerShell 視窗**用變數完成「產生 → 存入 → 驗證」:`$k = node -e "..."` → `$k | npx wrangler secret put SYNC_KEY` → `Invoke-RestMethod ... "Bearer $k"`。
   - 要把值帶進瀏覽器時,`Set-Clipboard $k` 必須是**最後一個要複製的指令**,下一步就是貼上。
   - 原因:使用者要從對話複製指令來執行,這個動作會蓋掉剪貼簿。叫他「先放進剪貼簿、中間不要複製別的」在設計上就不可能成功。(INC-10)
3. **動手前先驗證前置狀態,不要假設。**
   - 部署 Worker 前:`git log --oneline -1` 必須等於我給的預期 commit,否則先 `git pull`。使用者的本機可能落後遠端(連 `origin/main` 都沒 fetch)。(INC-11)
   - 設定檔不可留佔位字串:要求使用者用 `Select-String -Path ... -Pattern "REPLACE_WITH"` 確認無輸出。(INC-08)
   - 使用者本機改過的非機密設定(例如 KV namespace id)會讓 `git pull` 衝突:把該值提交進 repo,再讓使用者 `git checkout -- <檔案>` 後 pull。
4. **驗證「結果」,不要驗證「過程」。**
   - Cloudflare 的 `Current Version ID` **每次 deploy 都會變**,不能證明新程式上線。不可拿它當證據。(INC-10)
   - 要用行為檢查:`/health` 能打開、`Total Upload` 大小符合預期(新版應比舊版大)、特定新端點存在。
   - 數字矛盾要先質疑:這次是「Total Upload 與舊版一模一樣」揭穿了「其實部署的是舊程式」。
5. **指令與用詞要精確。** 「重跑 workflow」有三種意思(Run workflow / Re-run all jobs / Re-run failed jobs),後果不同。要明說用哪一個。URL 要寫清楚有無結尾斜線、是否含路徑。(INC-09)
6. **每一步附「預期輸出」與「判讀表」**(成功長什麼樣、失敗代表什麼),並告訴使用者回報什麼、哪些不要貼(token、金鑰)。使用者貼的輸出只有名稱沒有值時(例如 `wrangler secret list`)是安全的。
7. **診斷靠猜超過一輪,就先加診斷工具。** 這次的 `/health`(只回報「有沒有設定、長度、是否帶空白」,絕不回傳值)一次就把問題切開。(INC-10)
8. **說錯了就明說並更正**,不要悄悄換說法。
9. 使用者貼的 `/rules` 這類「以斜線開頭的單獨文字」會被當成 slash command。請他貼完整網址或整段輸出。

## 二、測試與驗證紀律

1. **標明驗證層級**:單元測試 / 假資料端對端 / 真實環境。這個沙箱連不到 TWSE、TPEx、Yahoo、Telegram、Cloudflare 等外部服務,凡是只能靠使用者在真實環境確認的,一律寫「未驗證」,不可寫「完成」。
2. **重要邏輯做變異測試**:故意弄壞一處(拿掉長度檢查、拿掉 trim、讓 health 洩漏值),確認測試會失敗。這次因此抓到「真實金鑰的前綴會通過授權」的缺口。(INC-05)
3. **斷言必須具體**。寫完每個測試自問:「功能壞了,它會失敗嗎?」禁止:
   - 恆真式(`assert x == x`、`(await f(), 502).status ?? 502`);
   - 過寬的比對(`/sent|holiday/`);
   - 與產品行為不符的假設(「重設」其實回到預設篩選,不是清空)。
   - **被測的值不可出現在測試的預期值裡**:成交延遲的測試若從模組匯入 `LAG` 來算預期位置,把 `LAG` 改成 0,測試會一起被改壞而通過。預期值要寫死為設計規格。(INC-16)
   - **構造資料的測試要先斷言前提**(例如「基準年化為正」「策略超過 2 倍且回撤更小」),否則前提不成立時斷言會變空洞。(INC-16)
   - 輸入根本不會觸發被測條件的斷言(例:用「台灣50」斷言「ETF 不比對」,但它本來就不含「元大台灣50」,有沒有排除機制都會過)。改完邏輯後,要確認**舊版會失敗、新版會通過**。(INC-15)
4. **用負向對照驗證回測沒有偷看未來**:零漂移隨機漫步 + 隨機進出場作為虛無假設,策略不應顯著優於隨機(本專案:30 組樣本,MA 交叉 − 隨機 = +2.1%,t=0.55)。(WORKLOG 驗證紀錄)
5. **版面溢出要用正確方式量**:不要用 `isMobile` 模擬再比較 `scrollWidth <= innerWidth`(內容太寬時視窗會被一起撐大,兩者相等,造成誤判通過)。用固定寬度的一般 viewport,比較 `scrollWidth` 與 `clientWidth`,涵蓋 320 / 360 / 390 / 768 / 1280,並使用「有資料」的狀態(持股、新聞)。(INC-04)
6. **腳本化修改檔案一律 `assert` 目標字串存在**,避免 `sed`/`replace` 靜默失敗(README 的 Phase 4 標記就這樣遺失過)。
   - **防重複的檢查要在任何修改之前做**:我曾在插入含關鍵字的內容之後才檢查「關鍵字不存在」,必然失敗。
   - **`set -e` 不可靠**(在這個環境沒有擋住後續指令)。提交前要**明確驗證結果**,例如 `grep -c` 確認新內容真的寫入、`git diff --stat` 確認改動檔案符合預期,再 `commit`。(INC-03、INC-15)
7. **完整性檢查 = 全新 clone + 乾淨 venv 安裝 requirements + `npm ci` + 以正式路徑(`BASE_PATH=/tw-quant/`)建置 + 瀏覽器走完所有頁面**。只在自己的工作目錄測會漏掉「沒提交的檔案」。
8. **啟發式模型要做對抗式測試**:情緒詞典曾把名詞「獲利」當利多、否定詞只看前一字。(INC-06)

## 二之二、研究與回測類程式的必要檢驗

寫策略研究/回測框架時,下列檢驗缺一不可(`backend/momentum_lab.py` 已全部具備,新增類似程式請照做):
1. **虛無假設無偏差**:沒有任何優勢的資料、零成本時,多組隨機種子平均的「策略 − 基準」應約為 0(以標準誤判斷)。單一樣本的大差距常是雜訊,不要據此懷疑引擎。
2. **單調性**:植入的優勢越強,結果應越好。
3. **防未來資訊**:竄改「決策日之後」的資料,決策日當天的訊號/權重必須完全不變。資料清理也要因果式(不可用整段歷史去剔除過去的標的)。
4. **成交時點**:訊號日決策、隔日成交,用寫死的規格測;並以變異測試確認取消延遲會失敗。
5. **判定邏輯單獨測**:通過/不通過/報酬達標但風險超標/基準為負,各一個案例。
6. **不挑最佳**:用 walk-forward 與事先固定參數,並報告樣本內有多少組「達標」作為資料挖掘警示。
7. **誠實標示**:沙箱沒有真實行情時,結果一律標「合成資料,未在真實資料驗證」。(INC-16)
8. **方向類測試用「獨立計算的精確預期」,不用憑感覺的百分位邊界**:先量測實際的持股比例/可交易股票數再設邊界;更好的做法是獨立算出「應該選哪 N 檔」,要求引擎選的集合與它相同。測試失敗時**先獨立驗證引擎是否正確,再決定改測試**,不要直接放寬邊界。(INC-17)
9. **多個策略族/參數同時比較時要做多重比較校正**(p × 族數),並報告樣本內達標組數作為挖掘警示。(INC-17)


## 三、本專案已知的陷阱(改動前先看)

- **GitHub Pages 成品名稱**含 `github.run_attempt`,由 `build` 的 `outputs` 傳給 `deploy`。不要改回固定的 `github-pages`,否則整個 run 被重跑會出現 "Multiple artifacts named github-pages"。只重跑 deploy 時,名稱必須來自 build 的輸出而不是在 deploy 重算。(INC-09)
- **Worker 授權**(`worker/quote-proxy.js`):金鑰需 ≥16 字元;機密與標頭都先 `trim`;比對保留長度檢查(拿掉會讓前綴通過);`/health` 只能回報布林與長度,**不得回傳機密的值**,測試已覆蓋。
- **Cloudflare 免費方案 CPU 時間有限**:收盤後排程讀精簡的 `screen.json`,不要改讀完整的 `stocks.json`。
- **每次 Actions 都用新資料整站覆蓋**。官方端點解析沒有自動化測試,端點改版時 build 可能「成功但資料不完整」。(待辦:資料品質閘門)
- **回測**:DEMO/隨機資料帶有正漂移,不可把零成本下的正報酬當成偷看的證據,先跟隨機訊號比。
- **消息面**:沒有新聞的個股是「無資料」,不得當成 50 分;權重要重新正規化(與其他維度一致)。
- **Colab/Drive**(`notebooks/colab_runner.ipynb`):程式碼固定放 `/content/drive/MyDrive/tw-quant`。判斷「要 clone 還是 pull」必須看 `.git`,不能只看資料夾是否存在(使用者常會先建空資料夾);非空且非 repo 時要報錯、不可覆蓋。Drive 掛載路徑寫入大量小檔可能很慢,資料輸出可用 `OUT_DIR` 指到本機。(INC-13)
- **設定檔中的非機密 ID**(KV namespace id)已提交進 repo;機密(`TELEGRAM_TOKEN`、`TELEGRAM_CHAT_ID`、`SYNC_KEY`)只用 `wrangler secret put`,不得出現在 repo、對話或日誌。

## 四、結束前檢查清單

- [ ] 我說「完成/已驗證」的每一項,是哪一層驗證?沙箱做不到的有標「未驗證」嗎?
- [ ] 給使用者的指令是 PowerShell 可直接執行的嗎?有沒有依賴剪貼簿或 `openssl`?
- [ ] 每一步有預期輸出與失敗判讀嗎?有說哪些不要貼嗎?
- [ ] 部署類指令之前,有先確認本機版本(`git log --oneline -1`)與設定檔無佔位字串嗎?
- [ ] 新增/修改的測試,拿掉功能後真的會失敗嗎?
- [ ] 專案檔案是否位於工作階段的**主要工作目錄**之下?(環境訊息的 "Primary working directory" 若改變,先確認)
- [ ] 有更新 `docs/WORKLOG.md` 的事件紀錄與驗證狀態嗎?

## 五、環境與路徑

- **在主要工作目錄工作。** 雲端工作階段的專案位置是 `/home/user/tw-quant`(環境訊息的 "Primary working directory")。Claude App 只能開啟主要工作目錄、暫存目錄內的檔案;放在別處,使用者看不到。每次環境更新訊息顯示主要目錄改變時,第一件事是確認專案是否在其下。(INC-14)
- 授權 GitHub 後系統會 clone 一份空的目錄當主要目錄。在空的 clone 裡取得內容:`git fetch --depth=1 origin '+refs/heads/main:refs/remotes/origin/main'` → `git checkout -B main origin/main`;空 clone 沒有設定 fetch refspec,所以只寫 `git fetch origin main` 不會建立 `origin/main`,要補 `git config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'` 後才能 `--set-upstream-to`。
- 雲端副本與使用者本機是**兩個不同的東西**:使用者電腦在 `C:\Users\Edward\tw-quant`,沒有電腦連線時我無法驗證其內容或是否最新;要請他用 `git fetch` / `git status -sb` / `git log --oneline -1` 回報。
- 清理或刪除舊副本前先問,不要自行刪除。
