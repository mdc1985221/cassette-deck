@echo off
chcp 65001 >nul 2>nul
title DENON Cassette Deck Music Player
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python not found. Install Python 3.9+ from https://www.python.org
  echo         and make sure "Add Python to PATH" is checked.
  pause
  exit /b 1
)
echo.
echo   ============================================================
echo    DENON Cassette Deck  /  Local Music Player
echo    Service: http://127.0.0.1:8765
echo    The browser will open automatically. Close this window
echo    to stop the service.
echo   ============================================================
echo.
python server.py
echo.
echo   Service stopped.
pause
