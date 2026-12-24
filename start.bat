@echo off
chcp 65001 >nul
setlocal

for %%A in (%*) do if /i "%%~A"=="--fresh" goto run_source

if exist "%~dp0Prisvest.exe" (
    start "" "%~dp0Prisvest.exe"
    exit /b 0
)

if exist "%~dp0app\Prisvest\Prisvest.exe" (
    start "" "%~dp0app\Prisvest\Prisvest.exe"
    exit /b 0
)

if exist "%~dp0app\FinanceBoard\FinanceBoard.exe" (
    start "" "%~dp0app\FinanceBoard\FinanceBoard.exe"
    exit /b 0
)

:run_source
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"
if not exist "%VENV%\Scripts\pythonw.exe" (
    call "%~dp0models\setup.bat" --no-pause
    if errorlevel 1 exit /b 1
)

if not exist "%VENV%\Scripts\pythonw.exe" (
    echo ERROR: setup completed but pythonw.exe was not found.
    pause
    exit /b 1
)

start "" "%VENV%\Scripts\pythonw.exe" -I "%~dp0models\app.py" %*
