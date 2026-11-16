@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run the README install steps first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\start_starmap.py" %*
if errorlevel 1 pause
