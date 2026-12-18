@echo off
title Jarvis
cd /d "%~dp0"

echo Starting Jarvis...
echo.

rem Make sure Hermes (the brain) is running
hermes gateway status >nul 2>&1 || hermes gateway start

rem Open the hologram orb in the browser
start "" "%~dp0hologram\index.html"

rem Start Jarvis's voice
call "%~dp0venv\Scripts\activate.bat"
python jarvis.py

echo.
echo Jarvis has shut down. Press any key to close this window.
pause >nul
