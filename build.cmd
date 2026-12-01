@echo off
title Building PrivateCast
cd /d "%~dp0"
setlocal
set "runtime=.venv\Scripts\python.exe"
if not exist "%runtime%" (echo Python environment not found. & pause & exit /b 1)
"%runtime%" -m PyInstaller --noconfirm PrivateCast.spec
if errorlevel 1 (echo. & echo Build failed. & pause & exit /b 1)
echo. & echo Build complete: dist\PrivateCast.exe & pause
