@echo off
cd /d "%~dp0"
title learning-starmap
echo Starting learning-starmap ...
echo Browser will open http://127.0.0.1:8765 in 3 seconds.
echo Close this window to stop the server.
start "" cmd /c "timeout /t 3 /nobreak >nul & start "" http://127.0.0.1:8765"
"%~dp0.venv\Scripts\python.exe" "%~dp0run.py"
echo.
echo Server stopped.
pause
