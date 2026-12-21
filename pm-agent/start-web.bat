@echo off
REM Chay giao dien web cua tro ly: http://localhost:8000
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist .env (
  echo Chua co file .env - hay copy .env.example thanh .env va dien thong tin.
  pause
  exit /b 1
)
python web.py
pause
