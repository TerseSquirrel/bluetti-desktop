"""GUI entry point."""

from __future__ import annotations

import logging
import signal
import sys

import shutil
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication

from . import __version__
from .monitor import StationMonitor
from .ui.main_window import MainWindow


def _migrate_from_bluetti_pc() -> None:
    """One-time move of settings and history from the app's old name, "Bluetti PC"."""
    new = QSettings()
    if new.allKeys():
        return
    old = QSettings("bluetti-pc", "Bluetti PC")
    for key in old.allKeys():
        new.setValue(key, old.value(key))
    new.sync()
    # History lives under the app/organization name in the data folder.
    new_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    QCoreApplication.setOrganizationName("bluetti-pc")
    QCoreApplication.setApplicationName("Bluetti PC")
    old_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    QCoreApplication.setOrganizationName("bluetti-desktop")
    QCoreApplication.setApplicationName("Bluetti Desktop")
    old_history, new_history = old_dir / "history.json", new_dir / "history.json"
    if old_history.exists() and not new_history.exists():
        new_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old_history, new_history)


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    # bluetti-bt-lib logs session keys at INFO; keep them out of the console.
    logging.getLogger("bluetti_bt_lib").setLevel(logging.WARNING)

    app = QApplication(sys.argv)
    app.setApplicationName("Bluetti Desktop")
    app.setOrganizationName("bluetti-desktop")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("bluetti-desktop")
    app.setQuitOnLastWindowClosed(False)

    _migrate_from_bluetti_pc()
    settings = QSettings()
    monitor = StationMonitor(interval=float(settings.value("poll/interval", 3)))
    window = MainWindow(monitor, settings)
    if "--verbose" in sys.argv or "-v" in sys.argv:
        monitor.logMessage.connect(lambda m: print(m, flush=True))
        monitor.stateChanged.connect(lambda st, m: print(f"[{st}] {m}", flush=True))
        monitor.readingUpdated.connect(lambda r: print(f"reading: {r.summary()}", flush=True))

    if settings.value("ui/start_hidden", False, type=bool) and window.tray:
        window.hide()
    else:
        window.show()

    address = settings.value("station/address", "")
    if address and settings.value("station/autoconnect", True, type=bool):
        monitor.connect_station(str(address))
    else:
        monitor.scan()

    # Quit cleanly (and close the BLE link) on Ctrl+C or a kill/logout signal.
    signal.signal(signal.SIGINT, lambda *_: window.quit())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: window.quit())
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(250)

    code = app.exec()
    monitor.shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
