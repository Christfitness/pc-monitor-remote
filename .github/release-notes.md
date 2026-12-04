## Download

Get **PCMonitor.exe** below. No Python needed. Double-click it and the PC Monitor window opens. Go to **Phone and PIN** and scan the QR code to pair your phone. Closing the window keeps it running in the tray so your phone stays connected.

Coming from 1.0? Quit the old version from its tray icon first, since both use the same port. Your paired phones and PIN carry over.

For CPU temperature and AMD or Intel graphics stats, also run [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) with its Remote Web Server on. See the README for details.

## Windows may warn you

The exe isn't code-signed, so Windows SmartScreen may say "Windows protected your PC", and some antivirus tools flag programs built with PyInstaller. Click **More info > Run anyway** if you trust it. You can also check the download against `PCMonitor.exe.sha256`, or build it yourself from source with `build_exe.bat`.
