@echo off
setlocal EnableDelayedExpansion
REM NOTE: do NOT use chcp 65001 here. On Windows 7 the UTF-8 console
REM code page makes pip output and colorama logging fail with
REM "[WinError 31] A device attached to the system is not functioning".
REM 1252 keeps the console working; Persian text is displayed by the
REM browser UI, not by this window.
chcp 1252 >nul
cd /d "%~dp0"
title Iran LPR - Windows 7 Installer

echo ============================================================
echo   Iran LPR - Windows 7 installer (Python 3.8 profile)
echo ============================================================
echo.

REM ---------- 0) warn if this is not Windows 7 ------------------
ver | findstr /C:"6.1." >nul 2>&1
if errorlevel 1 (
    echo [NOTE] This does not look like Windows 7 ^(6.1^). The Windows 7
    echo        profile will still install and run, but on Windows 10/11
    echo        the normal run.bat is recommended instead.
    echo.
)

REM ---------- 1) find Python 3.8 --------------------------------
set "PYEXE="
py -3.8 -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
if not errorlevel 1 set "PYEXE=py -3.8"
if not defined PYEXE (
    python -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
    if not errorlevel 1 set "PYEXE=python"
)

if not defined PYEXE (
    echo [1/5] Python 3.8 not found - downloading the official installer...
    set "PY38_URL=https://www.python.org/ftp/python/3.8.10/python-3.8.10-amd64.exe"
    set "PY38_EXE=%TEMP%\python-3.8.10-amd64.exe"
    if not exist "%PY38_EXE%" (
        bitsadmin /transfer IranLPRPy38 /download /priority foreground "%PY38_URL%" "%PY38_EXE%" >nul 2>&1
        bitsadmin /complete IranLPRPy38 >nul 2>&1
        if not exist "%PY38_EXE%" certutil -urlcache -f "%PY38_URL%" "%PY38_EXE%" >nul 2>&1
        if not exist "%PY38_EXE%" powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol=3072; (New-Object Net.WebClient).DownloadFile('%PY38_URL%','%PY38_EXE%')" >nul 2>&1
    )
    if not exist "%PY38_EXE%" (
        echo.
        echo [ERROR] Could not download Python 3.8.10 automatically.
        echo         Download it manually from:
        echo           https://www.python.org/ftp/python/3.8.10/python-3.8.10-amd64.exe
        echo         save it as:  %PY38_EXE%
        echo         then run this installer again.
        echo         See WINDOWS-7.md ^(TLS/SHA-2 updates may be required^).
        echo.
        pause
        exit /b 1
    )
    echo       Installing Python 3.8.10 for the current user ^(silent^)...
    start /wait "" "%PY38_EXE%" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=1 Include_test=0 Include_pip=1
    py -3.8 -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PYEXE=py -3.8"
    if not defined PYEXE if exist "%LocalAppData%\Programs\Python\Python38\python.exe" set "PYEXE="%LocalAppData%\Programs\Python\Python38\python.exe""
    if not defined PYEXE if exist "%ProgramFiles%\Python38\python.exe" set "PYEXE="%ProgramFiles%\Python38\python.exe""
)
if not defined PYEXE (
    echo [ERROR] Python 3.8 still not found after installation.
    echo         Open a NEW command prompt and check:  py -3.8 --version
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%v in ('%PYEXE% -c "import sys;print(sys.version)"') do set "PYVER=%%v"
echo [1/5] Using Python: !PYVER!

REM ---------- 2) virtual environment ----------------------------
REM A .venv is NOT portable: one copied from another PC (built with a
REM different Python, e.g. 3.14) will not even start on Windows 7.
REM Only reuse an existing .venv when its interpreter provably runs
REM and is Python 3.8. The check is by exit code: the interpreter
REM exits 0 only for a working 3.8; other versions exit 1 and broken
REM interpreters (missing DLL etc.) exit non-zero too - comparing
REM !ERRORLEVEL! to "0" catches all of those, unlike "errorlevel 1"
REM which a negative exit code would slip past. No printed-output
REM capture is involved: capturing it via FOR /F with nested quotes
REM proved unreliable in cmd.exe and misread a good venv as broken.
set "VOK="
if not exist ".venv\Scripts\python.exe" goto :lpr_venv_rebuild
".venv\Scripts\python.exe" -c "import sys;sys.exit(0 if sys.version_info[:2]==(3,8) else 1)" >nul 2>&1
if "!ERRORLEVEL!"=="0" set "VOK=1"
if defined VOK goto :lpr_venv_done
:lpr_venv_rebuild
if exist ".venv" (
    echo [2/5] Existing .venv is not a working Python 3.8 environment - rebuilding it...
    rmdir /s /q ".venv"
) else (
    echo [2/5] Creating virtual environment in .venv ...
)
%PYEXE% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    echo         Make sure the full Python 3.8.10 installer was used ^(with pip^).
    echo.
    pause
    exit /b 1
)
:lpr_venv_done
set "VPY=.venv\Scripts\python.exe"

REM ---------- 3) pip upgrade (last line supporting Python 3.8) --
echo [3/5] Upgrading pip to the last Python-3.8-compatible release...
"%VPY%" -m pip install --upgrade "pip<25.1" setuptools wheel
if errorlevel 1 (
    echo [WARN] pip upgrade failed - continuing with the bundled pip.
)

REM ---------- 4) dependencies -----------------------------------
echo [4/5] Installing PyTorch CPU ^(Windows 7 line^) - this can take a while...
"%VPY%" -m pip install torch==1.13.1+cpu torchvision==0.14.1+cpu --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
    echo [WARN] CPU-index install failed - requirements-win7.txt will retry
    echo        with the same index configured inside the file.
)
echo       Installing the remaining Windows 7 pinned dependencies...
"%VPY%" -m pip install -r requirements-win7.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Dependency installation failed. Check the internet connection.
    echo         Common Windows 7 causes: missing TLS 1.2 / SHA-2 updates
    echo         ^(KB3140245, KB4474419^) or missing VC++ runtime.
    echo         See the troubleshooting section in WINDOWS-7.md.
    echo.
    pause
    exit /b 1
)

REM ---------- 5) verify imports + model files -------------------
echo [5/5] Verifying installation...
for %%m in (models\yolo11n.pt models\ir_lpr_plate_detector.pt models\ir_lpr_char_detector.pt models\ir_lpr_char_classifier.pt) do (
    if not exist "%%m" echo [WARN] Missing model file: %%m
)
"%VPY%" -c "import torch,cv2,numpy,PIL,ultralytics,fastapi,uvicorn,openpyxl,server; print('imports OK: torch', torch.__version__, '| ultralytics', ultralytics.__version__, '| cv2', cv2.__version__, '| server OK')"
if errorlevel 1 (
    echo.
    echo [ERROR] Import check failed. If the error mentions a missing DLL,
    echo         install the Microsoft Visual C++ Redistributable 2015-2022
    echo         ^(x64^) from Microsoft, then run install-win7.bat again.
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   DONE. Start the program any time with:  run-win7.bat
echo   Then open: http://localhost:8000
echo ============================================================
echo.
if /i not "%~1"=="--nopause" pause
exit /b 0
