@echo off
chcp 65001 >nul
setlocal
set "NO_PAUSE=0"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"

echo ============================================
echo  Prisvest - one-time setup
echo  venv: %VENV%
echo ============================================

echo [1/4] Creating venv...
if not exist "%VENV%" (
    python -m venv "%VENV%"
    if errorlevel 1 (
        echo.
        echo ERROR: python not found. Install Python 3.10+ and retry.
        pause
        exit /b 1
    )
) else (
    echo       already exists, skip
)

echo [2/4] Installing dependencies...
set "PIP_ARGS=-q"
if defined PIP_INDEX_URL (
    echo       using PIP_INDEX_URL=%PIP_INDEX_URL%
    set "PIP_ARGS=-q -i %PIP_INDEX_URL%"
)
"%VENV%\Scripts\python.exe" -m pip install %PIP_ARGS% --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install %PIP_ARGS% -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo.
    echo ERROR: install failed. Check network.
    pause
    exit /b 1
)

echo [3/4] Creating desktop shortcut...
for %%i in ("%~dp0..\app\Prisvest\Prisvest.exe") do set "APPEXE=%%~fi"
if not exist "%APPEXE%" for %%i in ("%~dp0..\app\FinanceBoard\FinanceBoard.exe") do set "APPEXE=%%~fi"
if exist "%APPEXE%" (
    for %%d in ("%APPEXE%") do set "APPDIR=%%~dpd"
    powershell -NoProfile -Command "$ws=New-Object -ComObject WScript.Shell; $p=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Prisvest.lnk'; $s=$ws.CreateShortcut($p); $s.TargetPath=$env:APPEXE; $s.WorkingDirectory=$env:APPDIR; $s.IconLocation=($env:APPEXE+',0'); $s.Save(); Write-Host ('OK (exe): '+$p)"
) else (
    set "VBS=%~dp0launch_app.vbs"
    set "ICO=%~dp0..\icon.ico"
    set "SDIR=%~dp0"
    powershell -NoProfile -Command "$ws=New-Object -ComObject WScript.Shell; $p=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Prisvest.lnk'; $s=$ws.CreateShortcut($p); $s.TargetPath='wscript.exe'; $s.Arguments='\"'+$env:VBS+'\"'; $s.WorkingDirectory=$env:SDIR; $s.IconLocation=$env:ICO; $s.Save(); Write-Host ('OK (script): '+$p)"
)

echo [4/4] Setup done.
echo.
echo Double-click the desktop shortcut "Prisvest" to open the app.
echo Next (optional but recommended): run install_startup.bat
echo   - installs a monthly reminder that runs on boot
echo   - once a month it generates reports\YYYY-MM.txt and opens it
if "%NO_PAUSE%"=="0" pause
