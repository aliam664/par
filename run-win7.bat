@echo off
setlocal EnableDelayedExpansion
REM NOTE: do NOT use chcp 65001 here. On Windows 7 the UTF-8 console
REM code page makes pip output and colorama logging fail with
REM "[WinError 31] A device attached to the system is not functioning".
REM 1252 keeps the console working; Persian text is displayed by the
REM browser UI, not by this window.
chcp 1252 >nul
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

REM ---------- sanity: the venv must be Python 3.8 ------------------
REM On Windows 7 only Python 3.8 works, and a .venv copied from another
REM PC (different Python) will not even start. If the check fails,
REM hand over to the installer, which rebuilds .venv cleanly.
set "VENVVER="
for /f "delims=" %%v in ('"%VPY%" -c "import sys;print(str(sys.version_info[0])+'.'+str(sys.version_info[1]))" 2^>nul') do set "VENVVER=%%v"
if not "!VENVVER!"=="3.8" (
    echo [WARN] The .venv interpreter is missing, broken, or not Python 3.8
    echo        ^(detected: !VENVVER!^). Running the Windows 7 installer to
    echo        rebuild it - this only happens once.
    echo.
    call install-win7.bat --nopause
    if errorlevel 1 (
        echo.
        echo Installation did not finish - see the messages above.
        echo You can also delete the .venv folder manually and run
        echo install-win7.bat again.
        pause
        exit /b 1
    )
    set "VENVVER="
    for /f "delims=" %%v in ('"%VPY%" -c "import sys;print(str(sys.version_info[0])+'.'+str(sys.version_info[1]))" 2^>nul') do set "VENVVER=%%v"
    if not "!VENVVER!"=="3.8" (
        echo [ERROR] .venv is still not Python 3.8 ^(detected: !VENVVER!^).
        echo         Delete the .venv folder manually, then run
        echo         install-win7.bat again.
        pause
        exit /b 1
    )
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
