@echo off
setlocal
title PrivateCast - KEEP THIS WINDOW OPEN
cd /d "%~dp0"
set "runtime=.venv\Scripts\python.exe"
if exist "%runtime%" (
  "%runtime%" app.py
) else (
  python app.py
)
echo.
echo PrivateCast has stopped.
pause
