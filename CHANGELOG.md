# Changelog

## 1.1.0

PC Monitor is now a real desktop app instead of a page that opens in your browser.

- Native Windows window (Qt) with a custom title bar, sidebar and pages: Home, Graphics, Processor, Memory and drives, Apps, Local AI, Phone and PIN, Settings
- The synthwave GPU banner is redrawn natively, still colored by GPU brand, with the grid speeding up with GPU load
- History graphs for the last 2 minutes of GPU load and temperature, CPU load and temperature, and memory
- Power menu in the title bar: lock, sleep, restart, shut down, cancel shutdown
- Phone and PIN page with QR codes for Wi-Fi and Tailscale, show or change the PIN, a list of phones that checked in, and "Unpair all phones"
- Settings page: start with Windows (opens in the tray), keep running in the tray when closed, pop-ups for critical alerts, and sensor status
- Tray icon built into the app; opening it twice brings the first window forward
- Code split into `pcm_core.py` (stats, phone server) and `pc_monitor.py` (window)
- Phone dashboard and pairing unchanged, so paired phones keep working
- Dependencies: PySide6 and qrcode replace pystray and pillow

## 1.0.0

First release.

- Tray app with a phone dashboard, paired once with a QR code
- Live CPU, GPU, memory, drives, network and top memory users
- GPU power against its limit with peaks, clocks, temperature, VRAM and fan
- Retro banner that recognises NVIDIA, AMD and Intel graphics cards, with chips for CPU, RAM, motherboard and Windows version
- Alerts for GPU power, GPU and CPU temperature, and RAM, with phone vibration
- PIN-protected remote control: lock, sleep, restart, shut down, cancel shutdown, end an app
- Ollama panel: load and unload models, speed test, start and stop
- Start with Windows, Tailscale address for use away from home, home screen shortcut
- Release workflow that builds `PCMonitor.exe` on GitHub
