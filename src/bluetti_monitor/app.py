"""GUI entry point."""

from __future__ import annotations

import logging
import signal
import sys

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from . import __version__
from .migrate import migrate_old_name
from .monitor import StationMonitor
from .single_instance import SingleInstance
from .ui.main_window import MainWindow


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    # bluetti-bt-lib logs session keys at INFO; keep them out of the console.
    logging.getLogger("bluetti_bt_lib").setLevel(logging.WARNING)

    app = QApplication(sys.argv)
    app.setApplicationName("Bluetti Monitor")
    app.setApplicationDisplayName("Bluetti Monitor")
    app.setOrganizationName("bluetti-monitor")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("bluetti-monitor")
    app.setQuitOnLastWindowClosed(False)

    # One copy per user: a second launch just brings the running one's window up.
    instance = SingleInstance()
    if instance.notify_running():
        print("Bluetti Monitor is already running; showing its window.", flush=True)
        return 0
    if not instance.listen():
        logging.warning("Could not create the single-instance socket %s", instance.name)

    migrate_old_name()  # settings and history saved under the app's old name
    settings = QSettings()
    monitor = StationMonitor(interval=float(settings.value("poll/interval", 3)))
    window = MainWindow(monitor, settings)
    instance.activated.connect(window.show_window)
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
