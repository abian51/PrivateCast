@echo off
setlocal
title PrivateCast HTTPS - KEEP THIS WINDOW OPEN
cd /d "%~dp0"
set "runtime=.venv\Scripts\python.exe"
if not exist "%runtime%" set "runtime=python"
"%runtime%" https_setup.py
set "result=%errorlevel%"
echo.
pause
exit /b %result%
