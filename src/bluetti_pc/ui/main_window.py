"""Main window and system tray icon."""

from __future__ import annotations

import time
from collections import deque
from enum import Enum

from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QValueAxis
from PySide6.QtCore import QDateTime, QSettings, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QSystemTrayIcon, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..ble.scanner import FoundStation
from ..devices import display_name
from ..monitor import State, StationMonitor
from ..reading import Reading, format_minutes, format_power
from .power_flow import CHARGE, DISCHARGE, LOW, PowerFlowWidget

HISTORY_SECONDS = 3600

SWITCH_LABELS = {
    "ctrl_ac": "AC output",
    "ctrl_dc": "DC / USB output",
    "ctrl_eco_ac": "AC eco mode",
    "ctrl_eco_dc": "DC eco mode",
    "ctrl_power_lifting": "Power lifting",
    "ctrl_ups_mode": "UPS mode",
    "ctrl_grid_stabilizing": "Grid stabilizing",
}


def _fmt_value(v) -> str:
    if isinstance(v, Enum):
        return v.name.replace("_", " ").title()
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float) or type(v).__name__ == "Decimal":
        return f"{float(v):.2f}".rstrip("0").rstrip(".")
    return str(v)


def battery_icon(soc: float | None, charging: bool) -> QIcon:
    """Tray icon: a battery with its fill level."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    fg = QColor("#dddddd") if QApplication.palette().window().color().lightness() < 128 else QColor("#333333")
    p.setPen(QPen(fg, 4))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(6, 14, 46, 36, 6, 6)
    p.setBrush(fg)
    p.setPen(Qt.NoPen)
    p.drawRect(53, 24, 6, 16)
    if soc is not None:
        color = LOW if soc <= 15 else (CHARGE if charging else fg)
        p.setBrush(color)
        p.drawRoundedRect(11, 19, max(2, int(36 * soc / 100)), 26, 3, 3)
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, monitor: StationMonitor, settings: QSettings):
        super().__init__()
        self.monitor = monitor
        self.settings = settings
        self.stations: list[FoundStation] = []
        self.reading: Reading | None = None
        self.history: deque[tuple[float, float, float, float | None]] = deque()
        self._quitting = False
        self._switch_boxes: dict[str, QCheckBox] = {}
        self._updating_switches = False

        self.setWindowTitle("Bluetti PC")
        self.setWindowIcon(battery_icon(80, False))
        self.resize(820, 600)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.addLayout(self._build_header())

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_dashboard(), "Dashboard")
        self.tabs.addTab(self._build_history(), "History")
        self.tabs.addTab(self._build_details(), "Details")
        self.tabs.addTab(self._build_registers(), "Registers")
        self.tabs.addTab(self._build_log(), "Log")
        self.tabs.addTab(self._build_settings(), "Settings")
        root.addWidget(self.tabs)

        self._build_tray()

        monitor.stationsFound.connect(self._on_stations)
        monitor.stateChanged.connect(self._on_state)
        monitor.readingUpdated.connect(self._on_reading)
        monitor.infoUpdated.connect(self._on_info)
        monitor.rawRead.connect(self._on_raw)
        monitor.logMessage.connect(self._on_log)
        monitor.writeDone.connect(self._on_write_done)

    # ------------------------------------------------------------- builders

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.station_combo = QComboBox()
        self.station_combo.setMinimumWidth(300)
        saved = self.settings.value("station/address", "")
        if saved:
            self.station_combo.addItem(f"{self.settings.value('station/name', saved)} (saved)", saved)
        self.scan_btn = QPushButton("Scan")
        self.scan_btn.clicked.connect(lambda: self.monitor.scan())
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self._toggle_connect)
        self.status = QLabel("Not connected")
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.station_combo)
        row.addWidget(self.scan_btn)
        row.addWidget(self.connect_btn)
        row.addWidget(self.status, 1)
        return row

    def _build_dashboard(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.flow = PowerFlowWidget()
        lay.addWidget(self.flow, 1)
        self.summary = QLabel("")
        self.summary.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.summary)
        self.switch_box = QGroupBox("Outputs")
        self.switch_layout = QHBoxLayout(self.switch_box)
        self.switch_layout.addWidget(QLabel("Connect to a station to control its outputs."))
        lay.addWidget(self.switch_box)
        return w

    def _build_history(self) -> QWidget:
        self.series_in = QLineSeries(name="Input (W)")
        self.series_out = QLineSeries(name="Output (W)")
        self.series_soc = QLineSeries(name="Battery (%)")
        self.series_in.setPen(QPen(CHARGE, 2))
        self.series_out.setPen(QPen(DISCHARGE, 2))
        self.series_soc.setPen(QPen(QColor("#3b82c4"), 2, Qt.DashLine))
        chart = QChart()
        chart.setTitle("Last hour")
        for s in (self.series_in, self.series_out, self.series_soc):
            chart.addSeries(s)
        self.axis_t = QDateTimeAxis()
        self.axis_t.setFormat("HH:mm")
        self.axis_w = QValueAxis()
        self.axis_w.setTitleText("W")
        self.axis_w.setLabelFormat("%d")
        self.axis_soc = QValueAxis()
        self.axis_soc.setRange(0, 100)
        self.axis_soc.setTitleText("%")
        self.axis_soc.setLabelFormat("%d")
        chart.addAxis(self.axis_t, Qt.AlignBottom)
        chart.addAxis(self.axis_w, Qt.AlignLeft)
        chart.addAxis(self.axis_soc, Qt.AlignRight)
        for s in (self.series_in, self.series_out):
            s.attachAxis(self.axis_t)
            s.attachAxis(self.axis_w)
        self.series_soc.attachAxis(self.axis_t)
        self.series_soc.attachAxis(self.axis_soc)
        if QApplication.palette().window().color().lightness() < 128:
            chart.setTheme(QChart.ChartThemeDark)
        view = QChartView(chart)
        view.setRenderHint(QPainter.Antialiasing)
        return view

    def _build_details(self) -> QWidget:
        self.details = QTableWidget(0, 2)
        self.details.setHorizontalHeaderLabels(["Field", "Value"])
        self.details.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.details.horizontalHeader().setStretchLastSection(True)
        self.details.verticalHeader().hide()
        self.details.setEditTriggers(QTableWidget.NoEditTriggers)
        self.info: dict = {}
        return self.details

    def _build_registers(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        note = QLabel("Read raw Modbus registers, e.g. to explore what your model reports. "
                      "Read-only: nothing is written to the station.")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        self.reg_start = QSpinBox()
        self.reg_start.setRange(0, 65535)
        self.reg_start.setValue(100)
        self.reg_count = QSpinBox()
        self.reg_count.setRange(1, 64)
        self.reg_count.setValue(50)
        btn = QPushButton("Read")
        btn.clicked.connect(self._read_registers)
        row.addWidget(QLabel("Start"))
        row.addWidget(self.reg_start)
        row.addWidget(QLabel("Count"))
        row.addWidget(self.reg_count)
        row.addWidget(btn)
        row.addStretch()
        lay.addLayout(row)
        self.reg_table = QTableWidget(0, 4)
        self.reg_table.setHorizontalHeaderLabels(["Register", "Decimal", "Hex", "ASCII"])
        self.reg_table.horizontalHeader().setStretchLastSection(True)
        self.reg_table.verticalHeader().hide()
        self.reg_table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self.reg_table)
        return w

    def _build_log(self) -> QWidget:
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        f = QFont("monospace")
        f.setStyleHint(QFont.Monospace)
        self.log.setFont(f)
        return self.log

    def _build_settings(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.interval = QSpinBox()
        self.interval.setRange(1, 300)
        self.interval.setSuffix(" s")
        self.interval.setValue(int(self.settings.value("poll/interval", 3)))
        self.interval.valueChanged.connect(self._interval_changed)
        form.addRow("Update interval", self.interval)
        self.auto_connect = QCheckBox("Connect to the saved station on start")
        self.auto_connect.setChecked(self.settings.value("station/autoconnect", True, type=bool))
        self.auto_connect.toggled.connect(lambda v: self.settings.setValue("station/autoconnect", v))
        form.addRow(self.auto_connect)
        self.close_to_tray = QCheckBox("Keep running in the system tray when the window is closed")
        self.close_to_tray.setChecked(self.settings.value("ui/close_to_tray", True, type=bool))
        self.close_to_tray.toggled.connect(lambda v: self.settings.setValue("ui/close_to_tray", v))
        form.addRow(self.close_to_tray)
        self.start_hidden = QCheckBox("Start minimized to the tray")
        self.start_hidden.setChecked(self.settings.value("ui/start_hidden", False, type=bool))
        self.start_hidden.toggled.connect(lambda v: self.settings.setValue("ui/start_hidden", v))
        form.addRow(self.start_hidden)
        about = QLabel(f"Bluetti PC {__version__}. Unofficial, not affiliated with BLUETTI.\n"
                       "Close the BLUETTI phone app first: a station accepts one Bluetooth "
                       "connection at a time.")
        about.setWordWrap(True)
        form.addRow(about)
        return w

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
        show = menu.addAction("Show window")
        show.triggered.connect(self.show_window)
        quit_ = menu.addAction("Quit")
        quit_.triggered.connect(self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.setToolTip("Bluetti PC")
        self.tray.show()

    # --------------------------------------------------------------- actions

    def _toggle_connect(self) -> None:
        if self.monitor.state in (State.CONNECTED, State.CONNECTING, State.RECONNECTING):
            self.monitor.disconnect_station()
            return
        data = self.station_combo.currentData()
        if data is None:
            self.monitor.scan()
            return
        if isinstance(data, int):
            station = self.stations[data]
            self.settings.setValue("station/address", station.address)
            self.settings.setValue("station/name", station.name)
            self.monitor.connect_station(station)
        else:
            self.monitor.connect_station(str(data))

    def _interval_changed(self, value: int) -> None:
        self.settings.setValue("poll/interval", value)
        self.monitor.interval = float(value)

    def _read_registers(self) -> None:
        self.monitor.read_raw(self.reg_start.value(), self.reg_count.value())

    def _switch_toggled(self, field: str, on: bool) -> None:
        if self._updating_switches:
            return
        label = SWITCH_LABELS.get(field, field)
        if not on:
            answer = QMessageBox.question(
                self, "Turn off?", f"Turn off {label}? Anything plugged into it loses power.")
            if answer != QMessageBox.Yes:
                self._set_switch_quietly(field, True)
                return
        self._switch_boxes[field].setEnabled(False)
        self.monitor.set_switch(field, on)

    def _set_switch_quietly(self, field: str, value: bool) -> None:
        self._updating_switches = True
        self._switch_boxes[field].setChecked(value)
        self._updating_switches = False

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
        QApplication.quit()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.tray and self.close_to_tray.isChecked():
            event.ignore()
            self.hide()
            return
        self.settings.sync()
        event.accept()
        QApplication.quit()

    # ---------------------------------------------------------------- slots

    def _on_stations(self, stations: list) -> None:
        self.stations = stations
        current = self.station_combo.currentData()
        self.station_combo.clear()
        saved = self.settings.value("station/address", "")
        select = 0
        for i, s in enumerate(stations):
            enc = " · encrypted" if s.encrypted else ""
            self.station_combo.addItem(f"{display_name(s.model)}: {s.name} ({s.rssi} dBm{enc})", i)
            if s.address == saved or s.address == current:
                select = i
        if not stations and saved:
            self.station_combo.addItem(f"{self.settings.value('station/name', saved)} (saved)", saved)
        self.station_combo.setCurrentIndex(select)

    def _on_state(self, state: str, message: str) -> None:
        self.status.setText(message)
        busy = state in (State.CONNECTED, State.CONNECTING, State.RECONNECTING)
        self.connect_btn.setText("Disconnect" if busy else "Connect")
        self.station_combo.setEnabled(not busy)
        self.scan_btn.setEnabled(state != State.SCANNING)
        self.flow.set_connected(state == State.CONNECTED)
        if state == State.CONNECTED:
            station = self.monitor.station
            if station and self.station_combo.count() == 0:
                self.station_combo.addItem(f"{display_name(station.model)}: {station.name}", station.address)
            self._build_switches()
        elif not busy:
            self._clear_switches()
        if self.tray:
            self.tray_status.setText(message or state)
            if state != State.CONNECTED:
                self.tray.setIcon(battery_icon(None, False))
                self.tray.setToolTip(f"Bluetti PC: {message}")

    def _build_switches(self) -> None:
        self._clear_switches(hint=False)
        # Only the outputs: other writable settings (eco mode, power lifting...)
        # are shown read-only in Details, to keep accidental changes off the dashboard.
        fields = [f for f in ("ctrl_ac", "ctrl_dc") if f in self.monitor.switches]
        if not fields:
            self.switch_layout.addWidget(QLabel("This model has no switchable outputs."))
            return
        for field in fields:
            box = QCheckBox(SWITCH_LABELS[field])
            box.toggled.connect(lambda on, f=field: self._switch_toggled(f, on))
            box.setEnabled(False)  # until the first reading tells us the state
            self._switch_boxes[field] = box
            self.switch_layout.addWidget(box)
        self.switch_layout.addStretch()

    def _clear_switches(self, hint: bool = True) -> None:
        self._switch_boxes.clear()
        while self.switch_layout.count():
            item = self.switch_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if hint:
            self.switch_layout.addWidget(QLabel("Connect to a station to control its outputs."))

    def _on_reading(self, r: Reading) -> None:
        self.reading = r
        self.flow.set_reading(r)
        eta = r.eta()
        parts = [f"In {format_power(r.total_in)}", f"Out {format_power(r.total_out)}"]
        if eta and eta[0] != "charged":
            parts.append(f"{format_minutes(eta[1])} to {eta[0]}")
        self.summary.setText("   ·   ".join(parts) + f"   ·   updated {time.strftime('%H:%M:%S')}")

        values = {"total_battery_percent": r.soc, "ac_input_power": r.ac_in, "dc_input_power": r.dc_in,
                  "ac_output_power": r.ac_out, "dc_output_power": r.dc_out, "ctrl_ac": r.ac_on,
                  "ctrl_dc": r.dc_on, "ac_input_voltage": r.grid_voltage}
        values.update(r.extra)
        for field, box in self._switch_boxes.items():
            state = values.get(field)
            if isinstance(state, bool):
                if box.isChecked() != state:
                    self._set_switch_quietly(field, state)
                box.setEnabled(True)

        self._fill_details(values)
        self._add_history(r)

        if self.tray:
            charging = r.total_in > r.total_out + 30
            self.tray.setIcon(battery_icon(r.soc, charging))
            soc = "—" if r.soc is None else f"{r.soc:.0f}%"
            self.tray.setToolTip(f"{display_name(r.model)}  {soc}\n"
                                 f"+{format_power(r.total_in)}  −{format_power(r.total_out)}")
            self.tray_status.setText(f"{soc}   +{format_power(r.total_in)}  −{format_power(r.total_out)}")

    def _on_info(self, info: dict) -> None:
        self.info = info
        name = info.get("device_type")
        if name:
            self._on_log(f"Station reports type {name}, serial {info.get('device_sn', '?')}")

    def _fill_details(self, values: dict) -> None:
        rows = [(k, v) for k, v in values.items() if v is not None]
        rows += [(k, v) for k, v in self.info.items() if v not in (None, "")]
        rows.sort(key=lambda kv: kv[0])
        self.details.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.details.setItem(i, 0, QTableWidgetItem(k))
            self.details.setItem(i, 1, QTableWidgetItem(_fmt_value(v)))

    def _add_history(self, r: Reading) -> None:
        now = time.time()
        self.history.append((now, r.total_in, r.total_out, r.soc))
        while self.history and self.history[0][0] < now - HISTORY_SECONDS:
            self.history.popleft()
        for series, idx in ((self.series_in, 1), (self.series_out, 2), (self.series_soc, 3)):
            series.clear()
            for row in self.history:
                if row[idx] is not None:
                    series.append(row[0] * 1000, row[idx])
        self.axis_t.setRange(QDateTime.fromSecsSinceEpoch(int(now - HISTORY_SECONDS)),
                             QDateTime.fromSecsSinceEpoch(int(now)))
        peak = max([max(h[1], h[2]) for h in self.history] + [100])
        self.axis_w.setRange(0, peak * 1.15)

    def _on_raw(self, start: int, count: int, result) -> None:
        if isinstance(result, str):
            self.reg_table.setRowCount(1)
            self.reg_table.setItem(0, 0, QTableWidgetItem(str(start)))
            self.reg_table.setItem(0, 1, QTableWidgetItem(f"Error: {result}"))
            return
        n = len(result) // 2
        self.reg_table.setRowCount(n)
        for i in range(n):
            word = result[2 * i:2 * i + 2]
            value = int.from_bytes(word, "big")
            text = "".join(chr(b) if 32 <= b < 127 else "·" for b in word)
            for col, cell in enumerate((str(start + i), str(value), f"0x{value:04X}", text)):
                self.reg_table.setItem(i, col, QTableWidgetItem(cell))

    def _on_log(self, message: str) -> None:
        self.log.appendPlainText(message)

    def _on_write_done(self, field: str, ok: bool, message: str) -> None:
        box = self._switch_boxes.get(field)
        if box:
            box.setEnabled(True)
        if not ok:
            if box and self.reading:
                state = getattr(self.reading, {"ctrl_ac": "ac_on", "ctrl_dc": "dc_on"}.get(field, ""), None)
                if isinstance(state, bool):
                    self._set_switch_quietly(field, state)
            QMessageBox.warning(self, "Could not switch", message)
