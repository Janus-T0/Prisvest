@echo off
chcp 65001 >nul
setlocal
set "APPEXE=%~dp0..\app\Prisvest\Prisvest.exe"
if exist "%APPEXE%" (
    start "" "%APPEXE%"
    exit /b 0
)
set "APPEXE=%~dp0..\app\FinanceBoard\FinanceBoard.exe"
if exist "%APPEXE%" (
    start "" "%APPEXE%"
    exit /b 0
)

set "VENV=%LOCALAPPDATA%\FinanceModel\venv"
set "DIR=%~dp0"
if not exist "%VENV%\Scripts\pythonw.exe" (
    echo venv missing. Run setup.bat first.
    pause
    exit /b 1
)
start "" "%VENV%\Scripts\pythonw.exe" -I "%DIR%app.py"
