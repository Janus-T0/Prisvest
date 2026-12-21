@echo off
chcp 65001 >nul
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"

if not exist "%VENV%\Scripts\python.exe" (
    echo venv not found. Run setup.bat first.
    pause
    exit /b 1
)

"%VENV%\Scripts\python.exe" -I "%~dp0valuation.py"
echo.
pause
