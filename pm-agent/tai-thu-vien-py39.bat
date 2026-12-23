@echo off
chcp 65001 >nul
REM ==== Chay tren MAY CO INTERNET (Windows, Python bat ky phien ban nao) ====
REM Tai thu vien cho MAY DICH (Windows 64-bit) vao thu muc wheels\
REM Pillow (can cho reportlab - tao file PDF) co ban rieng cho tung phien ban Python, nen phai biet
REM phien ban Python cua MAY DICH (3.9 den 3.13):   tai-thu-vien-py39.bat 3.11     (bo trong = 3.9)
REM Xem phien ban tren may dich bang lenh:  py --version
cd /d "%~dp0"
set PYVER=%1
if "%PYVER%"=="" set PYVER=3.9
set OKVER=
for %%v in (3.9 3.10 3.11 3.12 3.13) do if "%PYVER%"=="%%v" set OKVER=1
if not defined OKVER (
  echo Phien ban "%PYVER%" khong hop le. Ho tro Python 3.9 den 3.13, vd:  tai-thu-vien-py39.bat 3.12
  pause
  exit /b 1
)
set PYCMD=py
where py >nul 2>nul || set PYCMD=python
echo Tai thu vien cho Python %PYVER% (Windows 64-bit)...
%PYCMD% -m pip download -r requirements.txt -d wheels --python-version %PYVER% --implementation cp --platform win_amd64 --only-binary=:all:
if errorlevel 1 (
  echo.
  echo LOI: khong tai duoc. Kiem tra Internet / proxy: set HTTPS_PROXY=http://proxy:port
  pause
  exit /b 1
)
echo.
echo Xong. Chep ca thu muc nay (kem wheels\) sang may can cai, roi chay cai-offline.bat
echo Luu y: may dich phai dung Python %PYVER% (64-bit).
dir /b wheels
pause
