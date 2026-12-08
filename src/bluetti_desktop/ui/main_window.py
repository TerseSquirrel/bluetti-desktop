"""Main window: one compact panel (station header, power flow, history,
output switches, footer) and the system tray icon."""

from __future__ import annotations

import shutil
import sys
import time
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QProcess, QRectF, QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QFont, QIcon, QPainter, QPen, QPixmap,
    QTextDocumentFragment,
)
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from ..ble.availability import OFF, BluetoothProblem
from ..ble.scanner import FoundStation
from ..devices import display_name
from ..history import History
from ..monitor import State, StationMonitor
from ..reading import Reading, format_power
from . import icons, theme
from .history_chart import HistoryChart
from .power_flow import PowerFlowWidget
from .settings_dialog import SettingsDialog
from .widgets import IconButton, Separator, StatusDot, ToggleSwitch

OUTPUTS = [("ctrl_ac", "AC output", "ac_on"), ("ctrl_dc", "DC / USB output", "dc_on")]

AC_MODES = {
    "STOP": "Off",
    "INVERTER_OUTPUT": "Inverter (from battery)",
    "BYPASS_OUTPUT_C": "Grid passthrough",
    "BYPASS_OUTPUT_D": "Grid passthrough",
    "LOAD_MATCHING": "Load matching",
}

# Short footer text while not connected; the header shows the full message.
FOOTER_STATUS = {
    State.SCANNING: "Scanning…",
    State.CONNECTING: "Connecting…",
    State.RECONNECTING: "Reconnecting…",
    State.ERROR: "Not connected",
    State.IDLE: "Not connected",
}

# Programs that open Bluetooth settings on Linux desktops, tried in order.
LINUX_BLUETOOTH_SETTINGS = [
    ["blueman-manager"],                       # Linux Mint, Xfce, many others
    ["cinnamon-settings", "bluetooth"],
    ["gnome-control-center", "bluetooth"],
    ["systemsettings", "kcm_bluetooth"],       # KDE Plasma
    ["blueberry"],
]


def open_bluetooth_settings() -> bool:
    """Open the system's Bluetooth settings. False if we don't know how."""
    if sys.platform.startswith("win"):
        return QDesktopServices.openUrl(QUrl("ms-settings:bluetooth"))
    if sys.platform == "darwin":
        return QDesktopServices.openUrl(
            QUrl("x-apple.systempreferences:com.apple.BluetoothSettings"))
    for cmd in LINUX_BLUETOOTH_SETTINGS:
        if shutil.which(cmd[0]):
            return QProcess.startDetached(cmd[0], cmd[1:])[0]
    return False


def can_open_bluetooth_settings() -> bool:
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return True
    return any(shutil.which(cmd[0]) for cmd in LINUX_BLUETOOTH_SETTINGS)


def battery_icon(soc: float | None, charging: bool) -> QIcon:
    """Tray icon: a battery with its fill level."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    fg = QColor("#e8e8e8") if theme.is_dark() else QColor("#333333")
    p.setPen(QPen(fg, 4))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(6, 14, 46, 36, 6, 6)
    p.setBrush(fg)
    p.setPen(Qt.NoPen)
    p.drawRect(53, 24, 6, 16)
    if soc is not None:
        color = theme.RED if soc <= 15 else (theme.GREEN if charging else fg)
        p.setBrush(color)
        p.drawRoundedRect(11, 19, max(2, int(36 * soc / 100)), 26, 3, 3)
    p.end()
    return QIcon(pm)


def _enum_text(v) -> str:
    if isinstance(v, Enum):
        return v.name.replace("_", " ").title()
    return str(v)


class _StationPicture(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(52, 52)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        icons.station(p, QRectF(2, 2, 48, 48), theme.alpha(theme.text(self.palette()), 0.82), theme.ORANGE)


class MainWindow(QMainWindow):
    def __init__(self, monitor: StationMonitor, settings: QSettings):
        super().__init__()
        self.monitor = monitor
        self.settings = settings
        self.reading: Reading | None = None
        self.last_update: float | None = None
        self.state = State.IDLE
        self.state_message = ""
        self._quitting = False
        self._switches: dict[str, ToggleSwitch] = {}
        self._updating_switches = False
        self._pick_first = not settings.value("station/address", "")
        self._bt_box: QMessageBox | None = None

        data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        self.history = History(data_dir / "history.json")

        self.setWindowTitle("Bluetti Desktop")
        self.setWindowIcon(battery_icon(80, False))

        self.settings_dialog = SettingsDialog(settings, self)
        self._connect_settings()

        panel = QWidget()
        self.setCentralWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(18, 14, 18, 10)
        lay.setSpacing(10)

        lay.addLayout(self._build_header())
        lay.addWidget(Separator())
        self.flow = PowerFlowWidget()
        lay.addWidget(self.flow)
        self.chart = HistoryChart(self.history, int(settings.value("ui/chart_range", 1)))
        self.chart.ranges.changed.connect(lambda i: settings.setValue("ui/chart_range", i))
        self.chart.plot.interval = monitor.interval
        lay.addWidget(self.chart, 1)

        self.info_rows = QVBoxLayout()
        self.info_rows.setSpacing(6)
        lay.addLayout(self.info_rows)
        lay.addWidget(Separator())
        self.switch_rows = QVBoxLayout()
        self.switch_rows.setSpacing(8)
        lay.addLayout(self.switch_rows)
        self._build_switches([])
        lay.addWidget(Separator())
        lay.addLayout(self._build_footer())

        self.setFixedWidth(420)
        self.resize(420, 760)

        self._build_tray()

        monitor.stationsFound.connect(self._on_stations)
        monitor.stateChanged.connect(self._on_state)
        monitor.readingUpdated.connect(self._on_reading)
        monitor.infoUpdated.connect(self._on_info)
        monitor.rawRead.connect(lambda start, _n, res: self.settings_dialog.set_raw(start, res))
        monitor.logMessage.connect(self.settings_dialog.append_log)
        monitor.writeDone.connect(self._on_write_done)
        monitor.bluetoothChanged.connect(self._on_bluetooth)

        self._ago_timer = QTimer(self)
        self._ago_timer.timeout.connect(self._update_status_text)
        self._ago_timer.start(1000)
        self._save_timer = QTimer(self)
        self._save_timer.timeout.connect(self.history.save)
        self._save_timer.start(5 * 60 * 1000)

    # ------------------------------------------------------------- builders

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(_StationPicture())
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel("Bluetti Desktop")
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.35)
        f.setBold(True)
        self.title.setFont(f)
        self.subtitle = QLabel("Starting…")
        # Status messages can be long ("not found…", Bluetooth problems): wrap, don't clip.
        self.subtitle.setWordWrap(True)
        pal = self.subtitle.palette()
        pal.setColor(self.subtitle.foregroundRole(), theme.muted(pal))
        self.subtitle.setPalette(pal)
        col.addWidget(self.title)
        col.addWidget(self.subtitle)
        row.addLayout(col, 1)
        return row

    def _build_footer(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        self.dot = StatusDot()
        row.addWidget(self.dot)
        self.footer_text = QLabel("")
        self.footer_text.setMinimumWidth(0)
        row.addWidget(self.footer_text, 1)
        self.refresh_btn = IconButton(icons.refresh, "Refresh now")
        self.refresh_btn.clicked.connect(self._refresh)
        settings_btn = IconButton(icons.gear, "Settings")
        settings_btn.clicked.connect(self.open_settings)
        quit_btn = IconButton(icons.power, "Quit")
        quit_btn.clicked.connect(self.quit)
        for b in (self.refresh_btn, settings_btn, quit_btn):
            row.addWidget(b)
        return row

    def _build_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(battery_icon(None, False), self)
        menu = QMenu()
        self.tray_status = QAction("Not connected", menu)
        self.tray_status.setEnabled(False)
        menu.addAction(self.tray_status)
        menu.addSeparator()
        menu.addAction("Show window").triggered.connect(self.show_window)
        menu.addAction("Settings…").triggered.connect(self.open_settings)
        menu.addAction("Quit").triggered.connect(self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.setToolTip("Bluetti Desktop")
        self.tray.show()

    def _connect_settings(self) -> None:
        d = self.settings_dialog
        d.scanRequested.connect(lambda: self.monitor.scan())
        d.connectRequested.connect(self._use_station)
        d.forgetRequested.connect(self._forget)
        d.intervalChanged.connect(self._interval_changed)
        d.rawReadRequested.connect(self.monitor.read_raw)

    # --------------------------------------------------------------- outputs

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

    def _build_switches(self, available: list[str]) -> None:
        self._clear_layout(self.switch_rows)
        self._switches.clear()
        for field, label, _attr in OUTPUTS:
            row = QHBoxLayout()
            text = QLabel(label)
            f = text.font()
            f.setPointSizeF(f.pointSizeF() * 1.08)
            text.setFont(f)
            row.addWidget(text, 1)
            switch = ToggleSwitch()
            switch.setEnabled(False)  # until a reading tells us the state
            if field in available:
                switch.toggled.connect(lambda on, f=field: self._switch_toggled(f, on))
                self._switches[field] = switch
            else:
                text.setEnabled(False)
            row.addWidget(switch)
            self.switch_rows.addLayout(row)

    def _switch_toggled(self, field: str, on: bool) -> None:
        if self._updating_switches:
            return
        label = dict((f, l) for f, l, _ in OUTPUTS)[field]
        if not on:
            answer = QMessageBox.question(
                self, "Turn off?", f"Turn off {label}? Anything plugged into it loses power.")
            if answer != QMessageBox.Yes:
                self._set_switch_quietly(field, True)
                return
        self._switches[field].setEnabled(False)
        self.monitor.set_switch(field, on)

    def _set_switch_quietly(self, field: str, value: bool) -> None:
        self._updating_switches = True
        self._switches[field].setChecked(value)
        self._updating_switches = False

    def _set_info_rows(self, rows: list[tuple[str, str]]) -> None:
        self._clear_layout(self.info_rows)
        for label, value in rows:
            row = QHBoxLayout()
            row.addWidget(QLabel(label), 1)
            v = QLabel(value)
            row.addWidget(v)
            self.info_rows.addLayout(row)

    # --------------------------------------------------------------- actions

    def _use_station(self, station: FoundStation) -> None:
        self.settings.setValue("station/address", station.address)
        self.settings.setValue("station/name", station.name)
        self.settings.setValue("station/model", station.model)
        self.settings_dialog.refresh_current()
        self._pick_first = False
        self.monitor.connect_station(station)

    def _forget(self) -> None:
        self.monitor.disconnect_station()
        self._pick_first = True
        self.reading = None
        self.flow.set_reading(None)
        self.monitor.scan()

    def _interval_changed(self, value: int) -> None:
        self.monitor.interval = float(value)
        self.chart.plot.interval = float(value)

    def _refresh(self) -> None:
        if self.state == State.CONNECTED:
            self.monitor.poll_now()
        elif self.settings.value("station/address", ""):
            self.monitor.connect_station(str(self.settings.value("station/address")))
        else:
            self.monitor.scan()

    def open_settings(self) -> None:
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_window()

    def quit(self) -> None:
        self._quitting = True
        self.close()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.tray and self.settings_dialog.close_to_tray.isChecked():
            choice = "keep"
            if not self.settings.value("ui/tray_notice_shown", False, type=bool):
                choice = self._tray_notice()
            if choice == "quit":
                # Quit from this same close: Qt ignores a close() made while closing.
                self._quitting = True
            else:
                event.ignore()
                if choice == "settings":
                    self.open_settings()
                else:
                    self.hide()
                return
        self.history.save()
        self.settings.sync()
        event.accept()
        QApplication.quit()

    def _tray_notice(self) -> str:
        """First close to the tray: say the app keeps running. Returns keep, quit or settings."""
        box = QMessageBox(QMessageBox.Information, "Still running in the tray",
                          "<b>Bluetti Desktop keeps running in the system tray</b>", QMessageBox.NoButton, self)
        box.setTextFormat(Qt.RichText)
        box.setInformativeText(
            "<p>Closing the window doesn't quit the app: it keeps watching your station from the "
            "tray icon. Click the icon to bring the window back, or use its menu to quit.</p>"
            "<p>To quit when the window is closed, turn off <i>Keep running in the system tray "
            "when the window is closed</i> in Settings › General.</p>")
        keep = box.addButton("Keep Running", QMessageBox.AcceptRole)
        quit_btn = box.addButton("Quit", QMessageBox.DestructiveRole)
        settings_btn = box.addButton("Settings…", QMessageBox.ActionRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        self.settings.setValue("ui/tray_notice_shown", True)
        clicked = box.clickedButton()
        if clicked is quit_btn:
            return "quit"
        if clicked is settings_btn:
            return "settings"
        return "keep"

    # ---------------------------------------------------------------- slots

    def _on_stations(self, stations: list) -> None:
        self.settings_dialog.set_stations(stations)
        if self._pick_first and stations and self.state in (State.IDLE, State.SCANNING, State.ERROR):
            self._use_station(stations[0])

    def _on_state(self, state: str, message: str) -> None:
        self.state, self.state_message = state, message
        station = self.monitor.station
        if station:
            self.title.setText(f"Bluetti {display_name(station.model)}")
            self.settings.setValue("station/model", station.model)
        connected = state == State.CONNECTED
        self.flow.set_connected(connected)
        if connected:
            self._build_switches(self.monitor.switches)
        elif state in (State.IDLE, State.ERROR):
            self._build_switches([])
        self.dot.set_color({
            State.CONNECTED: theme.GREEN,
            State.CONNECTING: theme.ORANGE,
            State.RECONNECTING: theme.ORANGE,
            State.SCANNING: theme.ORANGE,
            State.ERROR: theme.RED,
        }.get(state, theme.muted(self.palette())))
        self._update_status_text()
        if self.tray:
            self.tray_status.setText(message or state)
            if not connected:
                self.tray.setIcon(battery_icon(None, False))
                self.tray.setToolTip(f"Bluetti Desktop: {message}")

    def _update_status_text(self) -> None:
        if self.state == State.CONNECTED and self.last_update:
            ago = int(time.time() - self.last_update)
            text = "Updated just now" if ago < 2 else f"Updated {ago} s ago" if ago < 120 \
                else f"Updated {ago // 60} min ago"
        else:
            # The full message is in the header; the footer just names the state.
            text = FOOTER_STATUS.get(self.state, "Not connected")
        self.footer_text.setText(text)
        self.footer_text.setToolTip("" if self.state == State.CONNECTED else self.state_message)
        station = self.monitor.station
        if self.state == State.CONNECTED and station:
            enc = " · encrypted" if station.encrypted else ""
            self.subtitle.setText(f"{station.name}{enc}")
        else:
            self.subtitle.setText(self.state_message or "Not connected")

    def _on_reading(self, r: Reading) -> None:
        self.reading = r
        self.last_update = time.time()
        self.flow.set_reading(r)
        self.history.add(r.total_in, r.total_out, r.soc)
        self.chart.refresh()
        self._update_status_text()

        values = {"total_battery_percent": r.soc, "ac_input_power": r.ac_in, "dc_input_power": r.dc_in,
                  "ac_output_power": r.ac_out, "dc_output_power": r.dc_out, "ctrl_ac": r.ac_on,
                  "ctrl_dc": r.dc_on, "ac_input_voltage": r.grid_voltage}
        values.update(r.extra)
        for field, switch in self._switches.items():
            state = values.get(field)
            if isinstance(state, bool):
                if switch.isChecked() != state:
                    self._set_switch_quietly(field, state)
                switch.setEnabled(True)

        rows = []
        mode = r.extra.get("ac_output_mode")
        if mode is not None:
            rows.append(("AC mode", AC_MODES.get(getattr(mode, "name", str(mode)), _enum_text(mode))))
        charging = r.extra.get("ctrl_charging_mode")
        if charging is not None:
            rows.append(("Charging mode", _enum_text(charging)))
        self._set_info_rows(rows)

        if self.settings_dialog.isVisible():
            self.settings_dialog.set_values(values)

        if self.tray:
            charging_now = r.total_in > r.total_out + 30
            self.tray.setIcon(battery_icon(r.soc, charging_now))
            soc = "—" if r.soc is None else f"{r.soc:.0f}%"
            self.tray.setToolTip(f"Bluetti {display_name(r.model)}  {soc}\n"
                                 f"+{format_power(r.total_in)}  −{format_power(r.total_out)}")
            self.tray_status.setText(f"{soc}   +{format_power(r.total_in)}  −{format_power(r.total_out)}")

    def _on_info(self, info: dict) -> None:
        self.settings_dialog.info = info

    def _on_write_done(self, field: str, ok: bool, message: str) -> None:
        switch = self._switches.get(field)
        if switch:
            switch.setEnabled(True)
        if not ok:
            attr = dict((f, a) for f, _, a in OUTPUTS).get(field)
            state = getattr(self.reading, attr, None) if self.reading and attr else None
            if switch and isinstance(state, bool):
                self._set_switch_quietly(field, state)
            QMessageBox.warning(self, "Could not switch", message)

    def _on_bluetooth(self, problem: BluetoothProblem | None, retrying: bool) -> None:
        """Tell the user, once, that Bluetooth is off or missing; clear it when it's back."""
        if problem is None:
            if self._bt_box is not None:
                self._bt_box.close()
            return
        text = f"<p>{problem.advice}</p>"
        if retrying:
            text += "<p>Bluetti Desktop keeps checking and connects on its own once Bluetooth works.</p>"
        if not self.isVisible() and self.tray:
            # Running in the tray: a notification rather than a window out of nowhere.
            plain = QTextDocumentFragment.fromHtml(problem.advice).toPlainText()
            self.tray.showMessage(problem.title, plain, QSystemTrayIcon.Warning, 15000)
            return
        if self._bt_box is not None:
            self._bt_box.close()
        box = QMessageBox(QMessageBox.Warning, problem.title, f"<b>{problem.title}</b>",
                          QMessageBox.NoButton, self)
        box.setInformativeText(text)
        box.setTextFormat(Qt.RichText)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.setWindowModality(Qt.NonModal)
        box.setAttribute(Qt.WA_DeleteOnClose)
        settings_btn = None
        if problem.kind == OFF and can_open_bluetooth_settings():
            settings_btn = box.addButton("Bluetooth Settings", QMessageBox.ActionRole)
        retry_btn = box.addButton("Try Again", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Close)
        box.setDefaultButton(retry_btn)

        def clicked(button) -> None:
            if button is settings_btn:
                open_bluetooth_settings()
            elif button is retry_btn:
                # Forget the problem so the popup comes back if it's still there.
                self.monitor.bluetooth_problem = None
                self._refresh()

        def finished(_result: int) -> None:
            if self._bt_box is box:
                self._bt_box = None

        box.buttonClicked.connect(clicked)
        box.finished.connect(finished)
        self._bt_box = box
        box.show()
