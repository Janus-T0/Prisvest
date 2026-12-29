@echo off
chcp 65001 >nul
setlocal
set "VENV=%LOCALAPPDATA%\FinanceModel\venv"
set "ROOT=%~dp0.."
set "BUILD=%LOCALAPPDATA%\FinanceAppBuild"
set "STANDALONE=0"
if /i "%~1"=="--standalone" set "STANDALONE=1"

if not exist "%VENV%\Scripts\python.exe" (
    echo venv missing. Run setup.bat first.
    pause
    exit /b 1
)

echo [1/3] Installing PyInstaller...
set "PIP_ARGS=-q"
if defined PIP_INDEX_URL set "PIP_ARGS=-q -i %PIP_INDEX_URL%"
"%VENV%\Scripts\python.exe" -m pip install %PIP_ARGS% pyinstaller

set "RULES_FILE=%ROOT%\记账\rules.example.json"

echo [2/3] Building exe...
if exist "%BUILD%" rmdir /s /q "%BUILD%"
if "%STANDALONE%"=="1" (
    echo       mode: standalone (includes pandas/akshare for zero-venv refresh^)
    "%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed --name Prisvest ^
      --distpath "%ROOT%\dist" --workpath "%BUILD%\build" --specpath "%BUILD%" ^
      --icon "%ROOT%\icon.ico" ^
      --manifest "%ROOT%\models\FinanceBoard.manifest" ^
      --add-data "%ROOT%\dashboard.template.html;." ^
      --add-data "%ROOT%\books.template.html;." ^
      --add-data "%ROOT%\welcome.template.html;." ^
      --add-data "%ROOT%\static;static" ^
      --add-data "%ROOT%\icon.ico;." ^
      --add-data "%ROOT%\data.example.json;." ^
      --add-data "%ROOT%\models\config.example.json;models" ^
      --add-data "%RULES_FILE%;记账" ^
      --paths "%ROOT%\models" --paths "%ROOT%\记账" ^
      --collect-all webview --collect-all clr_loader --collect-all pythonnet ^
      --collect-data akshare ^
      --hidden-import webview.platforms.edgechromium ^
      --hidden-import update_market --hidden-import market_data --hidden-import safeio --hidden-import updater ^
      --hidden-import routes_invest --hidden-import routes_books --hidden-import routes_mail ^
      --hidden-import openpyxl --hidden-import pypdf --hidden-import et_xmlfile ^
      --hidden-import cryptography --hidden-import cryptography.hazmat.primitives.ciphers --hidden-import mail_sync ^
      --hidden-import ledger_classify --hidden-import ledger_analytics ^
      "%ROOT%\models\app.py"
    if errorlevel 1 (
        echo.
        echo Build failed.
        pause
        exit /b 1
    )
    echo [3/3] Copying example configs...
    if not exist "%ROOT%\dist\Prisvest\models" mkdir "%ROOT%\dist\Prisvest\models"
    if not exist "%ROOT%\dist\Prisvest\记账" mkdir "%ROOT%\dist\Prisvest\记账"
    copy /y "%ROOT%\data.example.json" "%ROOT%\dist\Prisvest\data.example.json" >nul
    copy /y "%ROOT%\models\config.example.json" "%ROOT%\dist\Prisvest\models\config.example.json" >nul
    copy /y "%ROOT%\记账\rules.example.json" "%ROOT%\dist\Prisvest\记账\rules.example.json" >nul
    copy /y "%ROOT%\README.md" "%ROOT%\dist\Prisvest\README.md" >nul
    copy /y "%ROOT%\README.zh-CN.md" "%ROOT%\dist\Prisvest\README.zh-CN.md" >nul
    copy /y "%ROOT%\LICENSE" "%ROOT%\dist\Prisvest\LICENSE" >nul
    echo Done. Output: %ROOT%\dist\Prisvest\Prisvest.exe
    pause
    exit /b 0
)
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name Prisvest ^
  --distpath "%BUILD%\dist" --workpath "%BUILD%\build" --specpath "%BUILD%" ^
  --icon "%ROOT%\icon.ico" ^
  --manifest "%ROOT%\models\FinanceBoard.manifest" ^
  --add-data "%ROOT%\dashboard.template.html;." ^
  --add-data "%ROOT%\books.template.html;." ^
  --add-data "%ROOT%\welcome.template.html;." ^
  --add-data "%ROOT%\static;static" ^
  --add-data "%ROOT%\icon.ico;." ^
  --add-data "%ROOT%\data.example.json;." ^
  --add-data "%ROOT%\models\config.example.json;models" ^
  --add-data "%RULES_FILE%;记账" ^
  --paths "%ROOT%\models" --paths "%ROOT%\记账" ^
  --collect-all webview --collect-all clr_loader --collect-all pythonnet ^
  --hidden-import webview.platforms.edgechromium ^
  --hidden-import routes_invest --hidden-import routes_books --hidden-import routes_mail ^
  --hidden-import safeio --hidden-import updater ^
  --hidden-import openpyxl --hidden-import pypdf --hidden-import et_xmlfile ^
  --hidden-import cryptography --hidden-import cryptography.hazmat.primitives.ciphers --hidden-import mail_sync ^
  --hidden-import ledger_classify --hidden-import ledger_analytics ^
  --exclude-module pandas --exclude-module numpy --exclude-module akshare --exclude-module matplotlib --exclude-module PIL ^
  "%ROOT%\models\app.py"
if errorlevel 1 (
    echo.
    echo Build failed.
    pause
    exit /b 1
)

echo [3/3] Deploying...
for %%i in ("%ROOT%\app\Prisvest\Prisvest.exe") do set "LOCAL_EXE=%%~fi"
powershell -NoProfile -Command "$p=$env:LOCAL_EXE; Get-CimInstance Win32_Process -Filter \"Name='Prisvest.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and ($_.ExecutablePath -ieq $p) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
rem 原地覆盖，避免整目录删除导致同步工具异常
if not exist "%ROOT%\app\Prisvest" mkdir "%ROOT%\app\Prisvest"
if exist "%ROOT%\app\Prisvest\_internal\PIL" rmdir /s /q "%ROOT%\app\Prisvest\_internal\PIL"
xcopy /e /i /y "%BUILD%\dist\Prisvest" "%ROOT%\app\Prisvest" >nul
attrib +P -U "%ROOT%\app\Prisvest\*" /S /D >nul 2>&1
echo Done. Double-click the desktop shortcut to start.
pause
