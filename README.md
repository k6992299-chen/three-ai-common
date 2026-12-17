# three-ai-common

三大 AI 台股官方數據核實的共同位置（公開、純文字、單向發布）。

## 放什麼
- `00_protocol/`：協議。三大 AI 統一數據指令 v3（定稿），2026/12/15 生效。
- `01_test/`：存取測試與官方端點預檢。
- `02_data/`：官方數據包產出（純文字版，省 token）。
- `tools/`：抓取腳本。`fetch_stock_trades.py`＝個股成交資料（上市 TWSE STOCK_DAY_ALL、上櫃 TPEx 每日收盤行情；代號／名稱／收盤價／成交股數／成交金額），上市＋上櫃合併，ETF 與股票成交值各排前 10 大（類別依代號規則：00 開頭＝ETF、4 碼數字＝股票）。資料日期須等於目標交易日，舊快照不用；抓不到標「不能」並寫原因，不推估補值。已排程：GitHub Actions「ETF與股票成交值前十大-每日」（`.github/workflows/stock_trades_daily.yml`），週一至週五台北 22:40 自動執行，寫入 `02_data/產出日_寇德_ETF與股票成交值前十大_數據基準日.txt`；週末與 TWSE 官方休市日不產出；當日資料未到會隔 15 分鐘重試，最多 3 次。手動：`python3 tools/fetch_stock_trades.py --date YYYY-MM-DD --out 02_data/檔名.txt`（22:35 後執行），或在 GitHub Actions 頁按 Run workflow。
- 之後：核實結果。

## 不放什麼
- 持股、帳戶、個人資料一律不放。這裡是公開 repo，任何人都能看。

## 規則
- 官方來源優先：MOPS / TWSE / TPEx / TDCC / MIS / TAIFEX / SITCA。
- 每個關鍵數字標來源、基準日、抓取時間；非官方標「待官方核實」並降信心。
- 檔名：產出日_產出者_主題_數據基準日。
- 阿智（free 版）只能讀、不能寫回、不能排程自動讀外部連結，所以這裡是單向發布：放好後給 raw 連結，各家自己讀。
