@echo off
REM ==== Chay tren MAY CO INTERNET (Windows, Python bat ky phien ban nao) ====
REM Tai thu vien THUAN PYTHON (py3-none-any) tuong thich Python 3.9 vao thu muc wheels\
REM Ban none-any cai duoc tren moi may: Windows 32/64-bit, Linux... (khong phu thuoc nen tang).
REM pip tu chon phien ban tuong thich Python 3.9 (vd urllib3 ban cu hon).
cd /d "%~dp0"
set PYCMD=py
where py >nul 2>nul || set PYCMD=python
%PYCMD% -m pip download -r requirements.txt -d wheels --python-version 3.9 --implementation cp --platform any --only-binary=:all:
if errorlevel 1 (
  echo.
  echo LOI: khong tai duoc. Kiem tra Internet / proxy: set HTTPS_PROXY=http://proxy:port
  pause
  exit /b 1
)
echo.
echo Xong. Chep ca thu muc nay (kem wheels\) sang may can cai, roi chay cai-offline.bat
dir /b wheels
pause
