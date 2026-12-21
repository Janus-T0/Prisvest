@echo off
chcp 65001 >nul
setlocal
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"
set "DIR=%~dp0"

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM"') do set "YM=%%i"
set "REPORT=%DIR%reports\%YM%.txt"

if not exist "%DIR%reports" mkdir "%DIR%reports"

if not exist "%VENV%\Scripts\python.exe" (
    echo venv missing. Run setup.bat first. > "%REPORT%"
    start "" notepad "%REPORT%"
    exit /b 1
)

"%VENV%\Scripts\python.exe" -I "%DIR%valuation.py" > "%REPORT%.tmp" 2>&1
if errorlevel 1 (
    start "" notepad "%REPORT%.tmp"
    exit /b 1
)
for %%A in ("%REPORT%.tmp") do if %%~zA EQU 0 (
    start "" notepad "%REPORT%.tmp"
    exit /b 1
)
move /y "%REPORT%.tmp" "%REPORT%" >nul
start "" notepad "%REPORT%"
