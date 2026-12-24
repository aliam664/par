@echo off
title Device Scanner
cd /d "%~dp0"
echo ============================================================
echo   DeviceScanner - LAN / camera / NVR / USB-COM scanner
echo   Separate tool only: it never changes the parking system.
echo   If Windows Firewall asks, click Allow.
echo ============================================================
echo.
set "PY="
for %%c in (py python python3) do (
  if not defined PY (
    where %%c >nul 2>&1 && set "PY=%%c"
  )
)
if not defined PY (
  echo [ERROR] Python was not found.
  echo         Install Python with "Add python.exe to PATH" ticked,
  echo         or run this from the parking program folder ^(its .venv^).
  echo.
  pause
  exit /b 1
)
"%PY%" device-scanner.py %*
echo.
pause
