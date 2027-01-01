@echo off
chcp 65001 >nul 2>nul
title Build DENON-Player.exe
cd /d "%~dp0"

set "PYI=C:\Users\Administrator\AppData\Local\Programs\Python\Python313\Scripts\pyinstaller.exe"
if not exist "%PYI%" (
  echo [ERROR] PyInstaller not found at:
  echo         %PYI%
  echo         Install it with:  python -m pip install pyinstaller
  pause
  exit /b 1
)

echo.
echo   Building DENON-Player.exe (onefile, console) ...
echo.

"%PYI%" --onefile --console --clean --noconfirm --name DENON-Player --icon "%~dp0denon.ico" --add-data "static;static" --add-binary "%~dp0bin\ffmpeg.exe;bin" --exclude-module tkinter --exclude-module matplotlib --exclude-module numpy --exclude-module PIL --exclude-module PyQt5 --exclude-module PySide6 --distpath dist --workpath build --specpath . launcher.py

if errorlevel 1 (
  echo.
  echo   [ERROR] Build failed. See the output above.
  pause
  exit /b 1
)

copy /Y "dist\DENON-Player.exe" "DENON-Player.exe" >nul
echo.
echo   Done: %~dp0DENON-Player.exe
echo   ffmpeg.exe is now embedded (_MEIPASS\bin); bin\ffmpeg.exe beside the EXE
echo   is optional and takes priority when present.
echo   static\ is embedded too; data\ and cache\ are created beside the EXE.
echo.
pause
