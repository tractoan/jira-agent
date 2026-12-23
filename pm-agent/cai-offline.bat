@echo off
chcp 65001 >nul
REM ==== Chay tren MAY KHONG CO INTERNET (da co thu muc wheels\ tu tai-thu-vien-py39.bat) ====
cd /d "%~dp0"
if not exist wheels (
  echo Chua co thu muc wheels\ - hay chay tai-thu-vien-py39.bat tren may co Internet truoc.
  pause
  exit /b 1
)
set PYCMD=py
%PYCMD% --version >nul 2>nul || set PYCMD=python
%PYCMD% --version
%PYCMD% -m pip install --no-index --find-links wheels -r requirements.txt
if errorlevel 1 (
  echo LOI khi cai dat: thu muc wheels\ co the duoc tai cho phien ban Python khac.
  echo Chay lai tren may co Internet:  tai-thu-vien-py39.bat ^<phien ban Python cua may nay^>
  pause
  exit /b 1
)
%PYCMD% -c "import requests, reportlab, sys; print('OK: Python', sys.version.split()[0], 'requests', requests.__version__, 'reportlab', reportlab.Version)"
%PYCMD% -c "import exports; r = exports.check(); print('Tao PDF:', 'san sang, font ' + r['font'] if r['ok'] else r['error'])"
pause
