# Roadmap

Ideas for upcoming versions, roughly in the order I'd do them.

## Shipped in 1.1

- **Native desktop app.** Its own window with a sidebar instead of a browser tab, with the tray built in.
- **Short history graphs.** The last 2 minutes of load, temperature and memory in the desktop app.
- **Split into modules.** `pcm_core.py` holds the stats and phone server, `pc_monitor.py` the window.

## 1.2 candidates

- **Screenshots of the 1.1 desktop app** in the README, replacing the old browser dashboard picture.

- **Longer history.** Charts over the last hour or day, kept on the PC so they survive a restart and show on the phone too.
- **Phone alerts that work with the screen off.** Push a notification through a service like [ntfy](https://ntfy.sh) when a threshold is crossed. The current vibration only works while the page is open.
- **Session stats.** Peak watts, peak temperatures and average load since boot, or since a game started.
- **Per-pin power connector readings.** The RTX 5090's 12V-2x6 connector can't be read per pin through normal software. A Thermal Grizzly WireView Pro II can, and its readings could be added to the dashboard with a warning when the pins get uneven. See also the free tool RTX Lens.
- **Drive temperatures and health.**
- **Throttling detection.** Show when the GPU is held back by power, temperature or clocks, using fan and clock history.
- **Live Ollama speed.** Tokens per second while a model is running, not only from the speed test button.

## Polish

- Issue template that asks for the GPU name and a screenshot, to improve AMD and Intel recognition
- Demo GIF in the README
- Code signing for the exe, to avoid the SmartScreen warning (needs a paid certificate)

## Needs checking on real hardware

Version 1.0.0 was written and tested against sample data, then run on an RTX 5090 with a Ryzen 7 9800X3D.

- [ ] Banner, CPU and board chips, and RAM type on the 9800X3D machine
- [ ] AMD Radeon readings through LibreHardwareMonitor
- [ ] Intel Arc readings through LibreHardwareMonitor
- [ ] Laptops and PCs with both integrated and dedicated graphics
- [ ] Lock, sleep, restart and shut down from a phone
- [ ] Ollama panel with a real model loaded
- [ ] Away-from-home pairing through Tailscale
- [ ] 1.1 desktop window: resizing, maximize, tray, start with Windows, and high-DPI screens

## Related projects

- A local AI helper that can look at screenshots of your screen, using a vision model through Ollama. Gemma 4 26B-A4B was the best fit found for an RTX 5090 in a quick test.
- Payday Planner, a paycheck budgeting page, which has an Android project (Capacitor) ready to build in Android Studio. It would work as its own repo.
