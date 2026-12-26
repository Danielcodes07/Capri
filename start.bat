@echo off
rem Capri launcher for Windows: double-click this file.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Capri is not set up yet. Run this first:
  echo   py scripts\setup.py
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m assistant.app %*
if errorlevel 1 (
  echo.
  echo Capri stopped with an error. See logs\app.log, or run:
  echo   .venv\Scripts\python.exe scripts\doctor.py
  pause
)
endlocal
