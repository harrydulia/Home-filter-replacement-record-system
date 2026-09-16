<div align="right">
  <strong><a href="#english">English</a> | <a href="#繁體中文">繁體中文</a></strong>
</div>

---

<div id="english"></div>

# 💧 Water Filter Manager | Web-based Home Water Filtration System Management

This is a self-hosted responsive web application designed to replace manual Excel scheduling. The system is pre-loaded with **19 historical replacement records** provided by the user and automatically calculates the next replacement date, remaining days, overdue status, and usage cycle differences based on actual replacement dates.

## 🌟 Built-in Features

- **Overview Dashboard:** Displays normal, warning range, due today, and overdue filter counts.
- **Auto Cycle Calculation:** Next replacement date = Last actual replacement date + Standard cycle.
- **Replacement Records:** Add, edit, delete, and automatically recalculate surrounding cycles.
- **Historical Analysis:** Actual days used, difference from standard cycle, difference from originally suggested date.
- **Filter Settings:** Modify name, stage, cycle, advanced reminder days, and activation status.
- **Browser Web Push:** Push notifications when approaching replacement, 3 days left, due today, and overdue.
- **Multi-device Subscription:** Push notifications can be enabled individually on each mobile phone or computer.
- **Backup & Export:** Export as CSV or full JSON.
- **PWA Support:** Can be installed to desktop or mobile home screens for app-like experience.
- Completely independent of Google Calendar or other external calendar apps.

## 🗄️ Imported Raw Data

| Code | Stage | Filter Type | Standard Cycle | Imported Records |
|---|---|---|---:|---:|
| F1 | 1st Stage | PP Cotton Filter | 90 Days | 11 |
| F2 | 2nd Stage | Resin Filter | 180 Days | 6 |
| F3 | 3rd Stage | S104 | 365 Days | 2 |

Using **2026-08-30** as an example, the system logic works as follows:
- **F1**: Last replaced 2026-08-30, next due 2026-11-28.
- **F2**: Last replaced 2026-08-30, next due 2027-02-26.
- **F3**: Last replaced 2025-02-28, next due 2026-02-28 (Overdue by 183 days).

## 🚀 Windows 11 Quick Start

Requirements: Python 3.10 or higher.

1. Extract this project folder.
2. Double-click `setup_windows.bat` to create a virtual environment and install dependencies.
3. Double-click `start_windows.bat`.
4. Your browser will automatically open `http://127.0.0.1:8000`.
5. Go to "Settings" (濾心與提醒設定), click "Enable push on this device" (啟用此裝置推播), then click "Send test notification" (傳送測試通知).

*Note: The database will be stored in `data/filter_manager.db`; the VAPID private key and system secret key will be generated in `instance/` on first startup.*

## 🐳 Docker Start

```bash
cp .env.example .env
docker compose up -d --build
```
Open `http://localhost:8000` in your browser.

## 🔔 Important Conditions for Push Notifications

Web Push notifications are triggered by a daily background job. Therefore:
1. The system must run continuously. If run on a local PC, no checks will occur while turned off; missed checks will trigger immediately on next startup.
2. `localhost` can receive notifications directly. To receive pushes on phones or other PCs via network, the site **MUST use HTTPS**.
3. Every receiving device must go to the settings page to explicitly allow notifications and click "Enable push on this device".
4. **For iPhone/iPad:** It is recommended to add the website to your Home Screen first, then allow notifications from within the installed Web App.

## ⏰ Reminder Logic

Each filter can have its own customized "advanced reminder days". The scheduler runs daily at the time specified in `.env`:
- Triggers once when first entering the advanced reminder window.
- Triggers again when 3 days are remaining.
- Triggers on the exact due date.
- Triggers immediately when overdue, and repeats every 7 days.
- Sent notifications are logged in the database to prevent daily spam.

Modify `.env` to adjust the daily check time:
```env
TIMEZONE=Asia/Taipei
REMINDER_HOUR=9
REMINDER_MINUTE=0
```
*(Restart the system after modifying.)*

## 🔒 Security Settings for Public Access

Localhost defaults to no-login required. To deploy to a public HTTPS URL, modify `.env`:
```env
AUTH_ENABLED=true
APP_PASSWORD=YourStrongPasswordHere
SECRET_KEY=YourRandomSecretString
COOKIE_SECURE=true
VAPID_SUBJECT=mailto:your-email@example.com
```
*Use a reverse proxy like Caddy, Nginx, or Cloudflare Tunnel to provide HTTPS.*

## 💾 Backup and Migration

- **Complete Backup:** Backup `data/filter_manager.db` and `instance/vapid_private.pem`.
- **Spreadsheet Analysis:** Download `filter-history.csv` from the settings page.
- **Data Export:** Download the full JSON backup from the settings page.
- If changing servers but wanting to keep existing device push subscriptions valid, you **must** migrate the original VAPID private key; otherwise, all devices must re-subscribe.

## 📁 Project Structure

```text
filter_manager_web/
├─ app.py                  # Flask routes, scheduling, and exports
├─ database.py             # SQLite data layer and cycle calculations
├─ notifications.py        # VAPID, Web Push, and reminder logic
├─ data/seed_history.json  # 19 original historical records
├─ templates/              # HTML Web templates
├─ static/                 # CSS, JavaScript, PWA, and icons
├─ tests/                  # Cycle and data validation tests
└─ requirements.txt
```

## 🧪 Running Tests

After installing dependencies, run:
```bash
python -m unittest discover -s tests -v
```

> **Note:** Actual filter lifespan may vary based on source water quality, usage volume, equipment specs, and manufacturer recommendations. The cycles in this system serve as a management baseline and can be adjusted in the settings based on real-world conditions.

---
---

<div id="繁體中文"></div>

# 💧 濾心管家｜家用濾水系統網頁管理

這是一套可自行架設的響應式網頁系統，用來取代原本的手動 Excel 排程。系統已預載使用者提供的 **19 筆歷史更換紀錄**，並依實際更換日期自動計算下一次更換日、剩餘天數、逾期狀態與使用週期差異。

## 🌟 已建置功能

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

## 🗄️ 已匯入的原始資料

| 代碼 | 道次 | 濾心 | 標準週期 | 已匯入紀錄 |
|---|---|---|---:|---:|
| F1 | 第一道 | 棉質濾芯 | 90 天 | 11 筆 |
| F2 | 第二道 | 樹脂濾芯 | 180 天 | 6 筆 |
| F3 | 第三道 | S104 | 365 天 | 2 筆 |

以 **2026-08-30** 為例，系統會得到：
- F1：上次 2026-08-30，下次 2026-11-28。
- F2：上次 2026-08-30，下次 2027-02-26。
- F3：上次 2025-02-28，下次 2026-02-28，已逾期 183 天。

## 🚀 Windows 11 快速啟動

需求：Python 3.10 以上。

1. 解壓縮本專案。
2. 雙擊 `setup_windows.bat`，建立虛擬環境並安裝套件。
3. 雙擊 `start_windows.bat`。
4. 瀏覽器會自動開啟 `http://127.0.0.1:8000`。
5. 進入「濾心與提醒設定」，按「啟用此裝置推播」，再按「傳送測試通知」。

資料庫會儲存在 `data/filter_manager.db`；VAPID 私鑰與系統密鑰會在第一次啟動時產生於 `instance/`。

## 🐳 Docker 啟動

```bash
cp .env.example .env
docker compose up -d --build
```
開啟 `http://localhost:8000`。

## 🔔 推播的重要條件

Web Push 由伺服器每天定時檢查後送出，因此：
1. 系統必須持續運行。若只在個人電腦啟動，電腦關機期間不會主動檢查；下次啟動後會立即補做一次檢查。
2. `localhost` 可直接使用通知。若要讓手機或其他電腦透過網路接收推播，網站需要使用 **HTTPS**。
3. 每個接收裝置都要進入設定頁，分別允許通知並按「啟用此裝置推播」。
4. iPhone／iPad 建議先將網站加入主畫面，再從已安裝的 Web App 允許通知。

## ⏰ 提醒邏輯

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

## 🔒 對外開放時的安全設定

本機使用預設不要求登入。若要部署到公開 HTTPS 網址，請修改 `.env`：
```env
AUTH_ENABLED=true
APP_PASSWORD=請設定長密碼
SECRET_KEY=請設定一組長隨機字串
COOKIE_SECURE=true
VAPID_SUBJECT=mailto:your-email@example.com
```
並使用 Caddy、Nginx、Cloudflare Tunnel 或其他反向代理提供 HTTPS。

## 💾 備份與搬移

- 最完整方式：備份 `data/filter_manager.db` 與 `instance/vapid_private.pem`。
- 設定頁可下載 `filter-history.csv` 供試算表分析。
- 設定頁可下載完整 JSON 備份。
- 若更換伺服器但希望原裝置推播訂閱繼續有效，必須一併搬移原 VAPID 私鑰；否則各裝置需要重新訂閱。

## 📁 專案結構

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

## 🧪 執行測試

安裝套件後執行：
```bash
python -m unittest discover -s tests -v
```

> 濾心實際壽命仍可能受原水水質、用水量、設備規格與原廠建議影響。系統中的週期是管理基準，可依實際情況在設定頁調整。
