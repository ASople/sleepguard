# SleepGuard — Smart PC Auto-Shutdown for Windows

[![Download Release](https://img.shields.io/badge/Download-SleepGuard.exe%20v1.0.0-10B981?logo=windows&logoColor=white)](https://github.com/ASople/sleepguard/releases/latest)
[![CI](https://github.com/ASople/sleepguard/actions/workflows/ci.yml/badge.svg)](https://github.com/ASople/sleepguard/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10B981.svg)](LICENSE)
[![Support](https://img.shields.io/badge/Support-DonationAlerts-F57D07?logo=ko-fi&logoColor=white)](https://www.donationalerts.com/r/yolitt1)

> Smarter than `Win+R → shutdown -s -t`. Automatically shuts down, sleeps, hibernates, or locks your PC **the moment your game finishes downloading, an app closes, CPU usage drops, a timer ends, or you step away**.

---

## Screenshots

<p align="center">
  <img src="assets/screenshot-main.png" alt="SleepGuard Main Window — Live Download Monitor" width="760">
</p>

<p align="center">
  <img src="assets/screenshot-warning.png" alt="SleepGuard 60-Second Topmost Warning Dialog" width="460">
</p>

---

## Why SleepGuard? (`Win+R shutdown` vs SleepGuard)

| Feature | `Win+R → shutdown -s -t` | **SleepGuard** |
|---|---|---|
| Shut down when a **game finishes downloading** (Steam / Torrent / Browser) | No (you have to guess the time) | **Yes** (live network speed monitor + 60s chart) |
| Shut down when an **app closes** (renderer, installer, archive) | No | **Yes** (process watcher + grace period) |
| Shut down when **CPU usage drops** | No | **Yes** (threshold % + hold timer + live CPU chart) |
| Shut down on **user inactivity** (mouse / keyboard idle) | No | **Yes** (Win32 `GetLastInputInfo`) |
| Countdown timer or exact clock time (`02:30`) | Seconds only | **Yes** (quick presets + clock mode) |
| **60-second topmost warning** with **Cancel** & **+15 Minutes** | No (must type `shutdown -a`) | **Yes** (always-on-top popup) |
| **Dry-Run Mode** to test safely without shutting down | No | **Yes** |

---

## Features

1. **🌐 Download (Network)** — Monitors incoming network speed in real time with a live 60-second area chart. Triggers when speed stays below your threshold (e.g., `500 KB/s`) for a set hold time (`1–5 min`). Optional *"Wait for active download first"* prevents premature triggers before a download begins.
2. **⚙ App / CPU** — Two sub-modes:
   - **App Exit:** Pick any running app from a searchable list and trigger after it closes (with a configurable grace period).
   - **CPU Drop:** Trigger when total CPU load stays at or below your threshold (e.g., `10%`) for a set duration.
3. **⏱ Timer / Clock** — Quick presets (`15 min`, `30 min`, `45 min`, `1 hr`, `2 hr`), custom duration, or exact 24-hour clock schedule.
4. **🖱 Idle** — Triggers after your mouse and keyboard stay untouched for a chosen number of minutes.
5. **🛡 Safe Confirmation Popup** — Before executing (`Shut Down PC`, `Sleep`, `Hibernate`, or `Lock Screen`), an always-on-top warning dialog counts down with **Cancel**, **+15 Minutes** snooze, and **Execute Now** buttons.

---

## Quick Start

### Option 1: Download Ready-to-Run `.exe` (Recommended for Windows)

No Python installation required:

1. Download **`SleepGuard.exe`** from the **[Latest Release](https://github.com/ASople/sleepguard/releases/latest)**.
2. Run `SleepGuard.exe` (enable **Dry-Run Mode** first to test safely without shutting down your PC).

### Option 2: Run from Source

Requires **Python 3.10+** on Windows and a single lightweight dependency (`psutil`).

1. Install dependency:
   ```powershell
   py -m pip install -r requirements.txt
   ```
2. Launch in **safe Dry-Run Mode** first (simulates triggers without shutting down your PC):
   ```powershell
   py main.py --dry-run
   ```
3. Or double-click **`run.bat`** (or run `py main.py`) for normal use.

---

## Build a Standalone `.exe` (Optional)

To package SleepGuard into a single portable `SleepGuard.exe`:

```powershell
py -m pip install pyinstaller
py -m PyInstaller --onefile --noconsole --name SleepGuard --icon=assets/sleepguard.ico --add-data "assets\sleepguard.png;assets" --add-data "assets\sleepguard.ico;assets" main.py
```

The executable will be created at `dist\SleepGuard.exe`.

---

## Transparency & Privacy

- **100% open source** under the MIT License — clean, readable code across 4 small files (`main.py`, `sleepguard/core.py`, `sleepguard/system.py`, `sleepguard/ui.py`).
- **Zero telemetry, zero ads, zero network uploads** — nothing ever leaves your PC.
- **Only 1 dependency** (`psutil`) for reading local system metrics.
- **Built-in Dry-Run Mode (`--dry-run`)** lets you verify every trigger before trusting it overnight.

---

## Running Unit Tests

```powershell
py -m unittest discover -s tests -v
```

---

## Support the Project

If SleepGuard saved your PC from running all night:

- ⭐ **Star** this repository on GitHub!
- 💖 [![Support on DonationAlerts](https://img.shields.io/badge/Donate-DonationAlerts-F57D07?style=for-the-badge)](https://www.donationalerts.com/r/yolitt1) — [donationalerts.com/r/yolitt1](https://www.donationalerts.com/r/yolitt1)
