@echo off
echo Installing build tools...
python -m pip install psutil nvidia-ml-py pystray pillow "qrcode[pil]" pyinstaller
if errorlevel 1 goto fail
echo Building PCMonitor.exe...
python -m PyInstaller --onefile --noconsole --name PCMonitor --hidden-import pystray._win32 pc_monitor.py
if errorlevel 1 goto fail
echo.
echo Done! Your program is at: dist\PCMonitor.exe
pause
exit /b
:fail
echo.
echo Something failed. Copy the error above and send it to Claude.
pause
