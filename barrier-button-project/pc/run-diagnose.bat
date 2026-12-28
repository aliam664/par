@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem پیدا کردن پایتون: اول لانچر رسمی ویندوز (py -3)، بعد python معمولی
where py >nul 2>nul && set "PY=py -3" || set "PY=python"
%PY% -c "import serial" 2>nul || %PY% -m pip install -r requirements.txt
%PY% diagnose-relay.py
pause
