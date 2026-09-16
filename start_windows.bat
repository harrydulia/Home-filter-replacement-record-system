@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo 尚未完成安裝，請先執行 setup_windows.bat。
  pause
  exit /b 1
)

if not exist ".env" copy /Y ".env.example" ".env" >nul
call ".venv\Scripts\activate.bat"

start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"
python app.py

if errorlevel 1 (
  echo.
  echo 系統異常停止，請查看上方錯誤訊息。
  pause
)
