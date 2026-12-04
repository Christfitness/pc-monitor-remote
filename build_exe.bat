@echo off
cd /d "%~dp0"
echo ============================================
echo   PC Monitor 1.1 - building the desktop app
echo ============================================
echo.
echo Installing build tools (first time takes a few minutes)...
python -m pip install --upgrade psutil nvidia-ml-py PySide6-Essentials qrcode pyinstaller
if errorlevel 1 goto fail
echo.
echo Closing any running PC Monitor so the .exe can be replaced...
taskkill /IM PCMonitor.exe /F >nul 2>&1
timeout /t 1 /nobreak >nul
set EXTRA=
if exist fonts set EXTRA=--add-data "fonts;fonts"
echo Building PCMonitor.exe...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name PCMonitor --icon icon.ico %EXTRA% pc_monitor.py
if errorlevel 1 goto fail
echo.
echo Done! Your app is at: dist\PCMonitor.exe
pause
exit /b
:fail
echo.
echo Something failed. Copy the error above and send it to Claude.
pause
