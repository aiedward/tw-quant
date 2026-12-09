# 專案守則

- 台股量化儀表(`aiedward/tw-quant`)。語言:繁體中文。
- **協助使用者部署/設定/排查前,先讀 `.claude/skills/tw-quant-ops/SKILL.md`**(含 Windows PowerShell、機密處理、驗證方式、本專案已知陷阱)。
- 發生錯誤或誤判時:在 `docs/WORKLOG.md` 新增 `INC-xx` 事件,並更新上述 Skill 的對應守則。
- 沙箱連不到 TWSE/TPEx/Yahoo/Telegram/Cloudflare:凡只能在真實環境確認的,一律標「未驗證」。
- 機密(`TELEGRAM_TOKEN`、`TELEGRAM_CHAT_ID`、`SYNC_KEY`)只用 `wrangler secret put`,不得出現在 repo、對話或日誌。
- 測試:`python -m pytest -q tests`、`node --test worker/*.test.mjs`、`cd web && npm test`。
- 雲端工作階段請在「主要工作目錄」(`/home/user/tw-quant`)工作,Claude App 只能開啟該目錄內的檔案。使用者本機路徑為 `C:\Users\Edward\tw-quant`(Windows/PowerShell)。
