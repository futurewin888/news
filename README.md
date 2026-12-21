# YouTube 多頻道最新解析（獨立架構程式碼包）

此壓縮檔包含部署於 `https://futurewin888.github.io/news` 的靜態前端頁面與獨立 Google Apps Script（GAS）骨架，與現有雷達資料完全分離、互不干擾。

## 檔案清單

- `index.html`：多頻道最新影片解析網頁（支援頻道篩選、關鍵字搜尋、自動讀取 `data.json` 與備援資料）。
- `data.json`：已整理之 3 個頻道（金唬男【美股】唬口直斷、鈔錢部署–華視優選、李永年）初始資料。
- `gas/Code.gs`：獨立 GAS 專案程式碼（支援 `doPost` 接收分析寫入、`doGet` 健康檢查、`pollEnabledChannels` 多頻道不定時更新 RSS 巡檢）。
- `README.md`：本說明檔。

## 快速部署步驟

### 1. 部署網頁至 GitHub Pages
1. 將 `index.html` 與 `data.json` 上傳至 `futurewin888/news` 儲存庫根目錄。
2. 確認 GitHub Pages 已啟用（`main` 分支根目錄），即可透過 `https://futurewin888.github.io/news` 瀏覽。

### 2. 建立獨立 GAS 與獨立試算表
1. 建立一份全新的 Google Sheet（勿與現有雷達共用），複製網址中的 `Spreadsheet ID`。
2. 建立新的 Google Apps Script 專案，貼上 `gas/Code.gs` 內容，將 `CONFIG.SPREADSHEET_ID` 替換為新建試算表 ID。
3. 在「專案設定 → 指令碼屬性」新增 `ANALYSIS_WEBHOOK_TOKEN` 作為 POST 驗證密鑰（選填但建議）。
4. 部署為 Web App（執行身分：我；存取權限依呼叫端需求設定）。
5. 若需因應不定時更新，請在 GAS「觸發條件」新增時間驅動觸發器，定期執行 `pollEnabledChannels`（例如每 1～3 小時）。

### 3. 新增其他頻道
於獨立試算表的 `Channels` 分頁新增一列，填入 `channel_key`、`channel_name`、`channel_id`（`UC` 開頭）、`channel_url`、`enabled`（`TRUE`）。
