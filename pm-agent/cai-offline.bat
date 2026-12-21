@echo off
REM ==== Chay tren MAY KHONG CO INTERNET (da co thu muc wheels\ tu tai-thu-vien-py39.bat) ====
cd /d "%~dp0"
if not exist wheels (
  echo Chua co thu muc wheels\ - hay chay tai-thu-vien-py39.bat tren may co Internet truoc.
  pause
  exit /b 1
)
set PYCMD=py -3.9
%PYCMD% --version >nul 2>nul || set PYCMD=python
%PYCMD% --version
%PYCMD% -m pip install --no-index --find-links wheels -r requirements.txt
if errorlevel 1 (echo LOI khi cai dat & pause & exit /b 1)
%PYCMD% -c "import requests, sys; print('OK: Python', sys.version.split()[0], 'requests', requests.__version__)"
pause
