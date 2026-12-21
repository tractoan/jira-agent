@echo off
REM Chay cac lich nhac cua Scrum Master (tong hop viec con lai, nhac dong sprint...) va dong bo lich sprint.
REM Chi can khi KHONG de web chay suot: tao Task Scheduler chay file nay moi 15 phut trong gio lam viec.
REM Web dang chay thi web tu chay lich moi phut; hai noi cung chay cung khong gui trung (co khoa + danh dau da gui).
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist reports mkdir reports
python main.py --run-schedules >> "reports\lich-nhac.log" 2>&1
