@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
title Parking LPR - Windows 7 profile

if not defined PORT set "PORT=8000"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "YOLO_CONFIG_DIR=%TEMP%\Ultralytics"

REM ---------- first run: install everything ----------------------
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found - running the Windows 7 installer first...
    echo.
    call install-win7.bat --nopause
    if errorlevel 1 (
        echo.
        echo Installation did not finish - see the messages above.
        pause
        exit /b 1
    )
)
set "VPY=.venv\Scripts\python.exe"

REM ---------- sanity: warn if the venv is not Python 3.8 -----------
"%VPY%" -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [WARN] The .venv interpreter is not Python 3.8 - on Windows 7 only
    echo        Python 3.8 works. Delete the .venv folder and run
    echo        install-win7.bat again, or just use run-win7.bat on a
    echo        newer Windows with the normal run.bat instead.
    echo.
)

echo ============================================================
echo   Parking LPR - smart Persian plate access control
echo   Windows 7 profile ^(Python 3.8, classic YOLO11 engine^)
echo ============================================================
echo.
echo Starting server. The browser will open at http://localhost:%PORT%
echo First start takes about a minute while the AI models load.
echo Keep this window open. To stop: press Ctrl+C or close this window.
echo.
start "" /min cmd /c "ping -n 6 127.0.0.1 >nul & start http://localhost:%PORT%"
"%VPY%" -m uvicorn server:app --host 0.0.0.0 --port %PORT%

echo.
echo Server stopped.
pause
