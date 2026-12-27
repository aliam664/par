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
REM PC (different Python) will not even start. The check is by exit
REM code: 0 only for a working Python 3.8; other versions exit 1 and
REM broken interpreters exit non-zero too (!ERRORLEVEL! == "0"
REM catches all of those). When the check fails, hand over to the
REM installer, which rebuilds .venv cleanly.
set "VOK="
if not exist "%VPY%" goto :lpr_venv_bad
"%VPY%" -c "import sys;sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
if "!ERRORLEVEL!"=="0" set "VOK=1"
if defined VOK goto :lpr_venv_ok
:lpr_venv_bad
echo [WARN] The .venv interpreter is missing, broken, or not Python 3.8.
echo        Running the Windows 7 installer to rebuild it - this only
echo        happens once.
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
set "VOK="
"%VPY%" -c "import sys;sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
if "!ERRORLEVEL!"=="0" set "VOK=1"
if not defined VOK (
    echo [ERROR] .venv is still not a working Python 3.8 environment.
    echo         Delete the .venv folder manually, then run
    echo         install-win7.bat again.
    pause
    exit /b 1
)
:lpr_venv_ok

REM ---------- pyserial (barrier COM link) may be missing on older installs ----------
"%VPY%" -c "import serial" >nul 2>&1
if errorlevel 1 (
    echo Installing pyserial for the barrier COM link...
    "%VPY%" -m pip install "pyserial==3.5"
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
"%VPY%" supervisor.py

echo.
echo Server stopped.
pause
