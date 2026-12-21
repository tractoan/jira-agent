@echo off
REM Bao cao sang - dung cho Windows Task Scheduler. Ket qua luu vao thu muc reports\
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist reports mkdir reports
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set TODAY=%%i
python main.py --report > "reports\%TODAY%.md" 2>&1
