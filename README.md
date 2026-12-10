# Bluetti Monitor for Desktop

A desktop monitor for Bluetti power stations on **Linux, Windows and macOS**. It talks to
the station directly over Bluetooth LE, like the BLUETTI phone app does. No cloud, no account.

<p align="center"><img src="docs/screenshot.png" alt="Bluetti Monitor showing an Elite 200 V2 at 99%" width="420"></p>

- **Dashboard:** battery level, power in (grid, solar/DC) and out (AC, DC/USB) as an
  animated power-flow diagram, time to full/empty, AC and DC output switches.
- **History:** input, output and battery level over the last hour.
- **Details:** every field the station reports (grid voltage, eco mode, charging mode,
  battery range, firmware version...).
- **Registers:** read raw Modbus registers to explore what your model reports (read-only).
- **System tray:** battery icon with level and power in the tooltip; keeps running when the
  window is closed (you can turn that off in Settings). Only one copy runs at a time: starting
  it again brings up the window of the one already running.
- **Encrypted stations** (Elite 200 V2, AC180, AC70 and other newer firmware) are supported,
  including the output switches.
- Reconnects automatically if the station goes out of range or restarts.

Unofficial, not affiliated with BLUETTI.

## Download

Get the file for your system from the
[latest release](https://github.com/TerseSquirrel/bluetti-desktop/releases/latest).

- **Windows 10/11:** `bluetti-desktop-<version>-windows-x86_64.exe`. The app isn't code-signed yet, so the
  first time you run it Windows shows *"Windows protected your PC"*. Click **More info**, then
  **Run anyway**. If your browser blocks the download, choose **Keep** from its download list.
- **Linux:** `bluetti-desktop-<version>-linux-x86_64`. Make it executable
  (`chmod +x bluetti-desktop-*-linux-x86_64`) and run it. It runs on distributions with glibc 2.35
  or newer: Ubuntu 22.04+, Linux Mint 21+, Debian 12+, Fedora 36+ and similar.
- **macOS (Apple silicon):** `bluetti-desktop-<version>-macos-arm64.zip`. Unzip it and move
  *Bluetti Monitor* to Applications. It isn't signed either: the first time, macOS refuses to
  open it. Go to System Settings › Privacy & Security and click **Open Anyway**.

## Supported stations

Tested on hardware: **Elite 200 V2** (encrypted BLE). Readings and the DC output switch are
confirmed on a real unit. It turned out to use the Elite 100 V2 register layout; see
`src/bluetti_desktop/devices.py`.

Should work (register maps from [bluetti-bt-lib](https://github.com/Patrick762/bluetti-bt-lib)):
AC2A, AC2P, AC50B, AC60, AC60P, AC70, AC70P, AC180, AC180P, AC180T, AC200L, AC200M, AC200PL,
AC300, AC500, AP300, EB3A, EL10, Elite 30 V2, Elite 100 V2, EP500, EP500P, EP600, EP760,
EP800, EP2000, Handsfree 1. Reports are welcome.

**Close the BLUETTI phone app first.** A station accepts only one Bluetooth connection at a time.

## Run from source

Needs Python 3.10–3.13 (PySide6 does not ship wheels for 3.14+ yet).

```bash
uv venv --python 3.13 .venv            # or: python3.13 -m venv .venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/bluetti-desktop                   # GUI   (add --verbose to log to the terminal)
.venv/bin/bluetti-desktop-cli scan          # CLI
```

On Windows use `.venv\Scripts\bluetti-desktop.exe`.

### Platform notes

- **Linux:** uses BlueZ over D-Bus; no root or pairing needed. If the app was killed while
  connected, BlueZ may keep the link open, and the station stops advertising. The app
  detects this and drops the stale link.
- **Windows 10/11:** uses the built-in WinRT Bluetooth stack. Bluetooth must be on in Settings.
- **macOS:** allow Bluetooth access when asked. macOS hides MAC addresses, so the saved
  station is a per-Mac UUID.

## Command line

```bash
bluetti-desktop-cli scan                                 # list nearby stations
bluetti-desktop-cli read  B0:81:84:D1:4B:02              # all known fields, once
bluetti-desktop-cli read  B0:81:84:D1:4B:02 --repeat 10  # poll
bluetti-desktop-cli dump  B0:81:84:D1:4B:02 100 50       # raw registers 100-149
bluetti-desktop-cli -v read                              # show BLE traffic (TX/RX frames)
```

`bluetti-desktop-cli write ADDRESS REGISTER VALUE` writes a register. Only use it if you know
what that register does.

## Build a standalone app

```bash
.venv/bin/pyinstaller --noconfirm packaging/bluetti-desktop.spec
```

This produces a single executable, `dist/bluetti-desktop` (Linux) or `dist/bluetti-desktop.exe`
(Windows), or `dist/Bluetti Monitor.app` (macOS). PyInstaller does not cross-compile, so build on each
OS. `.github/workflows/build.yml` runs the tests and builds all three on GitHub Actions. On Linux,
`packaging/bluetti-desktop.desktop` adds a launcher entry.

## Releases

Pushing a tag that starts with `v` (for example `git tag v0.2 && git push origin v0.2`) builds all
three and publishes them as a GitHub release. The version comes from the tag (`v0.2` becomes `0.2`):
the workflow writes it into `src/bluetti_desktop/__init__.py`, which the About section shows and
`pyproject.toml` reads, so there is nothing to bump by hand. The Linux build is made on Ubuntu 22.04 so that it
runs on older distributions too (it needs a glibc at least as new as the builder's).

## Tests

```bash
.venv/bin/pytest -q
```

The client tests run against simulated plain and encrypted stations, including the full
ECDH/ECDSA key exchange, so they need no Bluetooth.

## How it works

Bluetti stations speak Modbus over GATT: requests are written to characteristic `FF02`,
and responses arrive as notifications on `FF01`. Newer firmware first runs a key exchange
(challenge → signed P-256 public keys → ECDH) and then wraps every frame in AES-CBC.

- `ble/client.py`: one persistent connection, reassembles fragments and runs the handshake.
  Crypto primitives come from bluetti-bt-lib.
- `ble/scanner.py`: finds stations and reads the encryption flag from the advertisement.
- `monitor.py`: runs bleak on its own asyncio thread (on Windows, WinRT callbacks never
  arrive on Qt's GUI thread), polls, reconnects, and talks to the UI through Qt signals.
- `devices.py`, `reading.py`: model lookup, merged register reads, time-to-full/empty.

## Credits and license

GPL-2.0-or-later (see `LICENSE`). Based on
[bluetti-mac](https://github.com/boglab33/bluetti-mac) (GPL-2.0-or-later), Copyright (C) 2026
Bohdan Labudiak (boglab33) and bluetti-mac contributors. Register maps and the
encryption handshake come from [bluetti-bt-lib](https://github.com/Patrick762/bluetti-bt-lib)
(MIT), which builds on [bluetti_mqtt](https://github.com/nhurman/bluetti_mqtt) (MIT).
