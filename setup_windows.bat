@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  set PYTHON=py -3
) else (
  where python >nul 2>nul
  if errorlevel 1 goto :python_error
  set PYTHON=python
)

%PYTHON% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 goto :python_error

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 建立 Python 虛擬環境...
  %PYTHON% -m venv .venv
  if errorlevel 1 goto :error
)

call ".venv\Scripts\activate.bat"
echo [2/3] 安裝系統套件...
python -m pip install --upgrade pip
if errorlevel 1 goto :error
python -m pip install -r requirements.txt
if errorlevel 1 goto :error

if not exist ".env" (
  echo [3/3] 建立 .env 設定檔...
  copy /Y ".env.example" ".env" >nul
) else (
  echo [3/3] 保留現有 .env 設定檔...
)

echo.
echo 安裝完成。請執行 start_windows.bat 啟動系統。
pause
exit /b 0

:python_error
echo.
echo 找不到 Python 3.10 以上版本。請先安裝 64 位元 Python，安裝時勾選 Add Python to PATH。
pause
exit /b 1

:error
echo.
echo 安裝失敗，請確認網路連線正常，並查看上方錯誤訊息。
pause
exit /b 1
