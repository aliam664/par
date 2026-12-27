@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Parking LPR

REM ---------- Windows 7 -> dedicated Python 3.8 profile ----------
ver | findstr /C:"6.1." >nul 2>&1
if errorlevel 1 goto :not_win7
echo Windows 7 detected - using the Windows 7 profile ^(Python 3.8^)...
call run-win7.bat
exit /b
:not_win7

set "PORT=8000"
set "YOLO_CONFIG_DIR=%TEMP%\Ultralytics"

echo ============================================================
echo   Parking LPR - smart Persian plate access control
echo ============================================================
echo.

REM ---------- 1) find a Python interpreter ---------------------
set "PY="
for %%c in (py python python3) do (
    if not defined PY (
        where %%c >nul 2>&1 && set "PY=%%c"
    )
)
if not defined PY (
    echo [ERROR] Python was not found.
    echo         Install Python 3.10 or newer from https://www.python.org/downloads/
    echo         and tick "Add python.exe to PATH" during setup.
    echo.
    pause
    exit /b 1
)

REM ---------- 2) check the version -----------------------------
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required. Found:
    %PY% --version
    echo         Download a newer version from https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%v in ('%PY% -c "import sys;print(sys.version.split()[0])"') do set "PYVER=%%v"
echo Python !PYVER! found.

REM ---------- 3) create a private virtual environment ----------
if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment in .venv ...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        pause
        exit /b 1
    )
)
set "VPY=.venv\Scripts\python.exe"

REM ---------- 4) install dependencies (first run only) ---------
set "NEED=1"
"%VPY%" -c "import uvicorn, fastapi, cv2" >nul 2>&1
if errorlevel 1 (
    set "NEED=1"
) else (
    "%VPY%" -c "import torch, ultralytics" >nul 2>&1
    if errorlevel 1 (set "NEED=1") else (set "NEED=0")
)

if "!NEED!"=="1" (
    echo [2/3] Installing dependencies. FIRST RUN ONLY - about 400 MB, may take 5-15 minutes...
    echo       Step 1 of 2: PyTorch CPU build ^(smaller and faster to install^)...
    "%VPY%" -m pip install --upgrade pip setuptools wheel
    "%VPY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
    echo       Step 2 of 2: the rest of the packages...
    "%VPY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [ERROR] Installation failed. Check your internet connection and run again.
        pause
        exit /b 1
    )
) else (
    echo [2/3] Dependencies already installed.
)

REM ---------- 4b) pyserial (barrier COM link) may be missing on older installs ----------
"%VPY%" -c "import serial" >nul 2>&1
if errorlevel 1 (
    echo       Installing pyserial for the barrier COM link...
    "%VPY%" -m pip install "pyserial>=3.5"
)

REM ---------- 5) start the server -------------------------------
echo [3/3] Starting server. The browser will open at http://localhost:%PORT%
echo       First start takes about a minute while the AI models load.
echo       Keep this window open. To stop: press Ctrl+C or close this window.
echo.
start "" /min cmd /c "ping -n 13 127.0.0.1 >nul & start http://localhost:%PORT%"
"%VPY%" supervisor.py

echo.
echo Server stopped.
pause
