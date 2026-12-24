@echo off
chcp 65001 >nul
setlocal
set "TARGET=%~dp0monthly_hidden.vbs"
set "WORKDIR=%~dp0"

if not exist "%TARGET%" (
    echo monthly_hidden.vbs not found.
    pause
    exit /b 1
)

powershell -NoProfile -Command "$ws=New-Object -ComObject WScript.Shell; $s=[Environment]::GetFolderPath('Startup'); $l=Join-Path $s 'FinanceMonthly.lnk'; $sc=$ws.CreateShortcut($l); $sc.TargetPath=$env:TARGET; $sc.WorkingDirectory=$env:WORKDIR; $sc.WindowStyle=7; $sc.Save(); Write-Host ('OK: '+$l)"

echo.
pause
