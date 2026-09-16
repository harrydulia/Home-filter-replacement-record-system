# 濾心管家｜家用濾水系統網頁管理

這是一套可自行架設的響應式網頁系統，用來取代原本的手動 Excel 排程。系統已預載使用者提供的 **19 筆歷史更換紀錄**，並依實際更換日期自動計算下一次更換日、剩餘天數、逾期狀態與使用週期差異。

## 已建置功能

- 總覽儀表板：顯示正常、提醒範圍內、今日到期與已逾期數量。
- 自動週期計算：下一次更換日＝最近一次實際更換日＋標準週期。
- 更換紀錄：新增、編輯、刪除，並自動重算前後週期。
- 歷史分析：實際使用天數、與標準週期差異、與原建議日期差異。
- 濾心設定：可修改名稱、道次、週期、提前提醒天數及啟用狀態。
- 瀏覽器 Web Push：可在接近更換日、剩餘 3 天、到期當日與逾期時推播。
- 多裝置訂閱：每支手機或每台電腦都可各自啟用推播。
- 備份：匯出 CSV 或完整 JSON。
- PWA：可安裝到桌面或手機主畫面。
- 完全不依賴 Google Calendar 或其他行事曆。

## 已匯入的原始資料

| 代碼 | 道次 | 濾心 | 標準週期 | 已匯入紀錄 |
|---|---|---|---:|---:|
| F1 | 第一道 | 棉質濾芯 | 90 天 | 11 筆 |
| F2 | 第二道 | 樹脂濾芯 | 180 天 | 6 筆 |
| F3 | 第三道 | S104 | 365 天 | 2 筆 |

以 **2026-08-30** 為例，系統會得到：

- F1：上次 2026-08-30，下次 2026-11-28。
- F2：上次 2026-08-30，下次 2027-02-26。
- F3：上次 2025-02-28，下次 2026-02-28，已逾期 183 天。

## Windows 11 快速啟動

需求：Python 3.10 以上。

1. 解壓縮本專案。
2. 雙擊 `setup_windows.bat`，建立虛擬環境並安裝套件。
3. 雙擊 `start_windows.bat`。
4. 瀏覽器會自動開啟 `http://127.0.0.1:8000`。
5. 進入「濾心與提醒設定」，按「啟用此裝置推播」，再按「傳送測試通知」。

資料庫會儲存在 `data/filter_manager.db`；VAPID 私鑰與系統密鑰會在第一次啟動時產生於 `instance/`。

## Docker 啟動

```bash
cp .env.example .env
docker compose up -d --build
```

開啟 `http://localhost:8000`。

## 推播的重要條件

Web Push 由伺服器每天定時檢查後送出，因此：

1. 系統必須持續運行。若只在個人電腦啟動，電腦關機期間不會主動檢查；下次啟動後會立即補做一次檢查。
2. `localhost` 可直接使用通知。若要讓手機或其他電腦透過網路接收推播，網站需要使用 **HTTPS**。
3. 每個接收裝置都要進入設定頁，分別允許通知並按「啟用此裝置推播」。
4. iPhone／iPad 建議先將網站加入主畫面，再從已安裝的 Web App 允許通知。

## 提醒邏輯

每個濾心可設定自己的「提前提醒天數」。排程每天依 `.env` 中的時間執行：

- 首次進入提前提醒範圍時提醒一次。
- 剩餘 3 天時再提醒一次。
- 到期當日提醒一次。
- 逾期後立即提醒，之後每跨一個 7 天區間再提醒一次。
- 已送出的同一階段通知會記錄在資料庫中，避免每日重複轟炸。

修改 `.env` 可調整每日檢查時間：

```env
TIMEZONE=Asia/Taipei
REMINDER_HOUR=9
REMINDER_MINUTE=0
```

修改後重新啟動系統。

## 對外開放時的安全設定

本機使用預設不要求登入。若要部署到公開 HTTPS 網址，請修改 `.env`：

```env
AUTH_ENABLED=true
APP_PASSWORD=請設定長密碼
SECRET_KEY=請設定一組長隨機字串
COOKIE_SECURE=true
VAPID_SUBJECT=mailto:your-email@example.com
```

並使用 Caddy、Nginx、Cloudflare Tunnel 或其他反向代理提供 HTTPS。

## 備份與搬移

- 最完整方式：備份 `data/filter_manager.db` 與 `instance/vapid_private.pem`。
- 設定頁可下載 `filter-history.csv` 供試算表分析。
- 設定頁可下載完整 JSON 備份。
- 若更換伺服器但希望原裝置推播訂閱繼續有效，必須一併搬移原 VAPID 私鑰；否則各裝置需要重新訂閱。

## 專案結構

```text
filter_manager_web/
├─ app.py                  # Flask 路由、排程與匯出
├─ database.py             # SQLite 資料層與週期計算
├─ notifications.py        # VAPID、Web Push 與提醒判斷
├─ data/seed_history.json  # 19 筆原始歷史紀錄
├─ templates/              # 網頁畫面
├─ static/                 # CSS、JavaScript、PWA 與圖示
├─ tests/                  # 週期與資料驗證測試
└─ requirements.txt
```

## 執行測試

安裝套件後執行：

```bash
python -m unittest discover -s tests -v
```

> 濾心實際壽命仍可能受原水水質、用水量、設備規格與原廠建議影響。系統中的週期是管理基準，可依實際情況在設定頁調整。
