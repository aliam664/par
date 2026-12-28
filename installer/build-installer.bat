@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0.."
set "ROOT=%CD%"

REM ---------- 1) find Inno Setup 6 ----------
set "ISCC="
for %%D in ("C:\Program Files (x86)\Inno Setup 6\ISCC.exe" "C:\Program Files\Inno Setup 6\ISCC.exe") do (
  if not defined ISCC if exist "%%~D" set "ISCC=%%~D"
)
if not defined ISCC (
  echo.
  echo [ERROR] Inno Setup 6 was not found.
  echo         Install it first from https://jrsoftware.org/isdl.php
  echo         ^( during setup, keep the default install folder ^).
  echo.
  if not defined GITHUB_ACTIONS pause
  exit /b 1
)
echo Using Inno Setup compiler: %ISCC%

REM ---------- 2) stage a clean copy of the app ----------
echo Staging application files...
if exist stage rmdir /s /q stage
if exist stage-cloud rmdir /s /q stage-cloud
if exist dist rmdir /s /q dist
mkdir stage
mkdir stage-cloud
mkdir dist
robocopy "%ROOT%" "%ROOT%\stage" /E /XD .git data backups dist installer stage stage-cloud .venv __pycache__ updates /XF *.zip *.pyc *.log cloud.json /NFL /NDL /NJH /NJS /R:1 /W:1 >nul
if errorlevel 8 (
  echo.
  echo [ERROR] Staging failed ^(robocopy errorlevel %errorlevel%^).
  if not defined GITHUB_ACTIONS pause
  exit /b 1
)
copy /y installer\IranLPR.ico stage\IranLPR.ico >nul
if exist cloud.json (
  copy /y cloud.json stage-cloud\cloud.json >nul
  echo Cloud config: using your cloud.json
) else (
  copy /y cloud.example.json stage-cloud\cloud.json >nul
  echo Cloud config: cloud.json not found - using cloud.example.json ^(disabled^)
)

REM ---------- 3) build the setup ----------
echo Building IranLPR-Setup.exe ...
"%ISCC%" installer\IranLPR.iss
if errorlevel 1 (
  echo.
  echo [ERROR] Inno Setup compilation failed. See the messages above.
  if not defined GITHUB_ACTIONS pause
  exit /b 1
)

echo.
echo ============================================================
echo   DONE: dist\IranLPR-Setup.exe
echo   Copy that single file anywhere and double-click it to
echo   install / repair / reinstall on the target computer.
echo ============================================================
if not defined GITHUB_ACTIONS pause
