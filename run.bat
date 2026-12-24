@echo off
cd /d "%~dp0"
title Eduard bot
set PYTHONUTF8=1

if not exist ".venv\Scripts\python.exe" (
  echo [setup] Creating Python environment...
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo [error] Python 3.12 not found. Install it from python.org and run again.
    pause
    exit /b 1
  )
)

echo [setup] Checking libraries...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo [error] Failed to install libraries. Check the internet connection.
  pause
  exit /b 1
)

:loop
echo [run] Starting bot. Close this window to stop it.
".venv\Scripts\python.exe" bot.py
echo [run] Bot stopped, restarting in 5 seconds...
timeout /t 5 >nul
goto loop
