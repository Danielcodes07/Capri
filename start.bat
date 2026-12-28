@echo off
rem Capri launcher for Windows: double-click this file. Capri starts without a console window and opens its pop-up.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Capri is not set up yet. Run this first:
  echo   py scripts\setup.py
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m assistant.app --show %*
