@echo off
chcp 65001 >nul
setlocal
set "DIR=%~dp0"
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"

rem every boot: refresh market data + auto-settle pending purchases
if exist "%VENV%\Scripts\python.exe" (
    "%VENV%\Scripts\python.exe" -I "%DIR%update_market.py" --auto >nul 2>&1
)

for /f "tokens=1,2" %%a in ('powershell -NoProfile -Command "Get-Date -Format 'yyyy-MM dd'"') do (
    set "YM=%%a"
    set "DAY=%%b"
)
rem force decimal (avoid octal trap on 08/09)
set /a DAYNUM=1%DAY%-100

rem report day: default 00 if no report yet
set "FDATE=00"
if exist "%DIR%reports\%YM%.txt" for /f %%i in ('powershell -NoProfile -Command "(Get-Item '%DIR%reports\%YM%.txt').LastWriteTime.ToString('dd')"') do set "FDATE=%%i"
set /a FDATENUM=1%FDATE%-100

rem skip only if a fresh report (generated on/after 21st) already exists
if %FDATENUM% GEQ 21 exit /b 0

rem skip before the 21st (L4 decision day is the 20th; 7 days before the 27th DCA)
if %DAYNUM% LSS 21 exit /b 0

call "%DIR%monthly_run.bat"
