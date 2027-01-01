@echo off
rem تستر رله — با پایتون همان پروژه اجرا می‌شود (بدون نصب چیزی جدید)
setlocal
set ROOT=%~dp0..\..
set PY=
if exist "%ROOT%\.venv\Scripts\python.exe" set PY=%ROOT%\.venv\Scripts\python.exe
if "%PY%"=="" set PY=python
"%PY%" "%~dp0relay-test-gui.py"
if errorlevel 1 pause
