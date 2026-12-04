<h1 align="center">PC Monitor Remote</h1>

<p align="center">
  A Windows desktop app that monitors your PC and turns it into a live dashboard on your phone.<br>
  Watch your CPU, GPU, memory and drives, then lock, sleep or restart the PC from anywhere.
</p>

<p align="center">
  <img alt="Windows" src="https://img.shields.io/badge/platform-Windows-0078D6">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
</p>

<p align="center">
  <img src="docs/screenshots/dashboard-desktop.png" alt="Desktop dashboard with an RTX 5090 banner" width="760">
</p>

<p align="center"><sub>Screenshots use simulated data and show the 1.0 dashboard. The 1.1 desktop app has the same banner in its own window.</sub></p>

## Highlights

- **A real desktop app.** Its own window with a sidebar (Home, Graphics, Processor, Memory and drives, Apps, Local AI, Phone and PIN, Settings), history graphs and a power menu. No browser tab.
- **A banner that knows your build.** It reads your graphics card and draws an 80s synthwave banner for it, with the model, architecture and video memory. NVIDIA GeForce and RTX PRO, AMD Radeon and Intel Arc are recognised. Chips under it show your CPU, RAM, motherboard and Windows version.
- **Everything at a glance.** Four summary tiles with live graphs, plus plain-word status like Idle, Busy, Hot or Nearly full.
- **Full detail when you want it.** GPU power against its limit (with peaks), clocks, temperatures, VRAM, fan, per-core CPU load, drives, network and the biggest memory users.
- **Alerts.** Warnings when GPU power, GPU or CPU temperature, or RAM run high, with a phone vibration for critical ones.
- **Remote control behind a PIN.** Lock, sleep, restart, shut down, cancel a shutdown, or end an app.
- **Local AI panel.** Load and unload [Ollama](https://ollama.com) models, run a tokens-per-second test, and start or stop Ollama.
- **Runs quietly.** Close the window and it keeps running in the tray. Optional start with Windows, and nothing to install on the phone.

<p align="center">
  <img src="docs/screenshots/dashboard-phone.png" alt="Phone view" width="320">
</p>

## A banner for every card

<table>
  <tr>
    <td><img src="docs/screenshots/banner-rtx5090.png" alt="RTX 5090"></td>
    <td><img src="docs/screenshots/banner-rtx5070ti.png" alt="RTX 5070 Ti"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/banner-rtx4080super.png" alt="RTX 4080 SUPER"></td>
    <td><img src="docs/screenshots/banner-rx7900xtx.png" alt="RX 7900 XTX"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/banner-arcb580.png" alt="Arc B580"></td>
    <td></td>
  </tr>
</table>

NVIDIA gets neon green, AMD gets red and orange, and Intel gets blue. Integrated graphics are tagged, and the app prefers your real graphics card over the CPU's built-in one.

## Quick start

**Easiest:** download `PCMonitor.exe` from the [latest release](https://github.com/Christfitness/pc-monitor-remote/releases/latest) and double-click it. The PC Monitor window opens. No Python needed. Windows may show a SmartScreen warning because the exe isn't code-signed. Click **More info > Run anyway** if you trust it, or build it yourself below.

**From source:** you need Windows and [Python 3.10 or newer](https://www.python.org/downloads/) (tick "Add Python to PATH").

```
git clone https://github.com/Christfitness/pc-monitor-remote.git
cd pc-monitor-remote
```

**Run from source**

```
pip install -r requirements.txt
python pc_monitor.py
```

**Or build the .exe**

Double-click `build_exe.bat`. The app ends up at `dist\PCMonitor.exe`. The first build downloads Qt and takes a few minutes.

Optional: put `Orbitron-Black.ttf` (free from Google Fonts) in a `fonts` folder next to `pc_monitor.py` before building, and the GPU banner uses it.

## Connect your phone

1. In PC Monitor, open the **Phone and PIN** page.
2. Scan the QR code with your phone camera. The phone must be on the same Wi-Fi. You only do this once per phone.
3. In Chrome, open the menu and choose **Add to Home screen**.

Turn on **Start with Windows** on the Settings page to run it at every boot. It starts in the tray.

**Away from home:** install [Tailscale](https://tailscale.com) on the PC and the phone and sign in to the same account. Reopen the Phone and PIN page and a second QR code appears for the Tailscale address. Nothing is opened on your router.

## CPU temperature and AMD / Intel graphics

Windows doesn't expose CPU temperature to normal programs. Run [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) as administrator and turn on **Options > Remote Web Server > Run**. PC Monitor reads CPU temperature and power from it.

NVIDIA cards are read directly through NVML. AMD and Intel cards get their live stats from LibreHardwareMonitor too. The banner works without it.

## Security

- The dashboard is served over plain HTTP on your local network. Only use it on networks you trust, and don't forward the port on your router.
- Pairing needs a secret key (the QR code). Other devices on your Wi-Fi see a "Not paired" page.
- Control actions need a separate PIN, which unlocks for 10 minutes on that phone. Five wrong PINs trigger a one-minute lockout. Change the PIN from the PC on the Phone and PIN page. **Unpair all phones** there makes every phone scan a new QR code.
- Protected Windows processes can't be ended from the dashboard.
- Your key and PIN are stored in `%APPDATA%\PCMonitor\config.json`. Never commit that file.

## Configuration

Alert thresholds, the unlock time and the PIN attempt limit are constants at the top of `pcm_core.py`. The port is `port` in the config file (default 8000).

## Status

Developed on an RTX 5090 and a Ryzen 7 9800X3D. GPU and CPU recognition and the AMD and Intel readings are tested against sample data, but haven't been checked on real AMD or Intel cards. If your banner or readings look wrong, please open an issue with your GPU name and a screenshot.

## Roadmap

See [ROADMAP.md](ROADMAP.md) for what's planned next and [CHANGELOG.md](CHANGELOG.md) for what has shipped.

## Author

Made by **Daniel S Cahill** ([@Christfitness](https://github.com/Christfitness)).
Questions or ideas: [Christ.fitness23@gmail.com](mailto:Christ.fitness23@gmail.com), or open an issue.

## License

MIT, copyright (c) 2026 Daniel S Cahill. See [LICENSE](LICENSE).
