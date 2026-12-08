"""Settings window: Station, General, and Advanced (details, raw registers, log)."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..ble.scanner import FoundStation
from ..devices import display_name
from . import icons, theme

PROJECT_URL = "https://github.com/tersesquirrel-dev/bluetti-desktop"


def _fmt_value(v) -> str:
    if isinstance(v, Enum):
        return v.name.replace("_", " ").title()
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float) or type(v).__name__ == "Decimal":
        return f"{float(v):.2f}".rstrip("0").rstrip(".")
    return str(v)


class _Section(QFrame):
    """A rounded card holding rows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 10, 14, 10)
        self.lay.setSpacing(8)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.card(self.palette()))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    f = label.font()
    f.setBold(True)
    f.setPointSizeF(f.pointSizeF() * 1.12)
    label.setFont(f)
    return label


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    pal = label.palette()
    pal.setColor(label.foregroundRole(), theme.muted(pal))
    label.setPalette(pal)
    return label


class _StationPicture(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 46)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        icons.station(p, QRectF(2, 2, 42, 42), theme.alpha(theme.text(self.palette()), 0.8), theme.ORANGE)


class SettingsDialog(QDialog):
    connectRequested = Signal(object)   # FoundStation
    forgetRequested = Signal()
    scanRequested = Signal()
    intervalChanged = Signal(int)
    rawReadRequested = Signal(int, int)

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.stations: list[FoundStation] = []
        self.info: dict = {}
        self.setWindowTitle("Bluetti Desktop Settings")
        self.resize(480, 640)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._station_tab(), "Station")
        self.tabs.addTab(self._general_tab(), "General")
        self.tabs.addTab(self._advanced_tab(), "Advanced")
        lay.addWidget(self.tabs)

    # ------------------------------------------------------------------ tabs

    def _station_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        lay.addWidget(_heading("Power station"))
        current = _Section()
        row = QHBoxLayout()
        row.addWidget(_StationPicture())
        names = QVBoxLayout()
        names.setSpacing(2)
        self.current_name = QLabel()
        f = self.current_name.font()
        f.setPointSizeF(f.pointSizeF() * 1.1)
        self.current_name.setFont(f)
        self.current_ble = _hint("")
        names.addWidget(self.current_name)
        names.addWidget(self.current_ble)
        row.addLayout(names, 1)
        self.forget_btn = QPushButton("Forget")
        self.forget_btn.clicked.connect(self._forget)
        row.addWidget(self.forget_btn)
        current.lay.addLayout(row)
        lay.addWidget(current)
        self.refresh_current()

        head = QHBoxLayout()
        head.addWidget(_heading("Nearby"))
        head.addStretch()
        self.scan_btn = QPushButton("Scan")
        self.scan_btn.clicked.connect(self._scan)
        head.addWidget(self.scan_btn)
        lay.addLayout(head)
        self.nearby = QListWidget()
        self.nearby.setMinimumHeight(110)
        self.nearby.itemDoubleClicked.connect(self._use_item)
        self.nearby.addItem("Press Scan to look for power stations")
        self.nearby.item(0).setFlags(Qt.NoItemFlags)
        lay.addWidget(self.nearby)
        use_row = QHBoxLayout()
        use_row.addWidget(_hint("The station accepts one Bluetooth connection at a time. "
                                "Close its phone app before scanning."), 1)
        self.use_btn = QPushButton("Use selected")
        self.use_btn.clicked.connect(lambda: self._use_item(self.nearby.currentItem()))
        use_row.addWidget(self.use_btn, 0, Qt.AlignTop)
        lay.addLayout(use_row)

        lay.addWidget(_heading("Updates"))
        updates = _Section()
        row = QHBoxLayout()
        row.addWidget(QLabel("Update every"))
        row.addStretch()
        self.interval = QSpinBox()
        self.interval.setRange(1, 300)
        self.interval.setSuffix(" s")
        self.interval.setValue(int(self.settings.value("poll/interval", 3)))
        self.interval.valueChanged.connect(self._interval)
        row.addWidget(self.interval)
        updates.lay.addLayout(row)
        self.auto_connect = QCheckBox("Connect to this station on start")
        self.auto_connect.setChecked(self.settings.value("station/autoconnect", True, type=bool))
        self.auto_connect.toggled.connect(lambda v: self.settings.setValue("station/autoconnect", v))
        updates.lay.addWidget(self.auto_connect)
        lay.addWidget(updates)
        lay.addStretch()
        return w

    def _general_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_heading("Window"))
        sec = _Section()
        self.close_to_tray = QCheckBox("Keep running in the system tray when the window is closed")
        self.close_to_tray.setChecked(self.settings.value("ui/close_to_tray", True, type=bool))
        self.close_to_tray.toggled.connect(lambda v: self.settings.setValue("ui/close_to_tray", v))
        sec.lay.addWidget(self.close_to_tray)
        self.start_hidden = QCheckBox("Start minimized to the tray")
        self.start_hidden.setChecked(self.settings.value("ui/start_hidden", False, type=bool))
        self.start_hidden.toggled.connect(lambda v: self.settings.setValue("ui/start_hidden", v))
        sec.lay.addWidget(self.start_hidden)
        lay.addWidget(sec)
        lay.addWidget(_heading("About"))
        about = _Section()
        about.lay.addWidget(QLabel(f"Bluetti Desktop {__version__}"))
        about.lay.addWidget(_hint("Unofficial, not affiliated with BLUETTI. Talks to the station "
                                  "directly over Bluetooth LE; no cloud, no account. "
                                  "GPL-2.0-or-later."))
        link = QLabel(f'<a href="{PROJECT_URL}">{PROJECT_URL.removeprefix("https://")}</a>')
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextBrowserInteraction)
        link.setToolTip("Source code, releases and issue tracker")
        about.lay.addWidget(link)
        lay.addWidget(about)
        lay.addStretch()
        return w

    def _advanced_tab(self) -> QWidget:
        tabs = QTabWidget()
        # Details
        self.details = QTableWidget(0, 2)
        self.details.setHorizontalHeaderLabels(["Field", "Value"])
        self.details.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.details.horizontalHeader().setStretchLastSection(True)
        self.details.verticalHeader().hide()
        self.details.setEditTriggers(QTableWidget.NoEditTriggers)
        tabs.addTab(self.details, "Details")
        # Registers
        reg = QWidget()
        lay = QVBoxLayout(reg)
        lay.addWidget(_hint("Read raw Modbus registers to explore what your model reports. "
                            "Read-only: nothing is written to the station."))
        row = QHBoxLayout()
        self.reg_start = QSpinBox()
        self.reg_start.setRange(0, 65535)
        self.reg_start.setValue(100)
        self.reg_count = QSpinBox()
        self.reg_count.setRange(1, 64)
        self.reg_count.setValue(50)
        read = QPushButton("Read")
        read.clicked.connect(lambda: self.rawReadRequested.emit(self.reg_start.value(), self.reg_count.value()))
        row.addWidget(QLabel("Start"))
        row.addWidget(self.reg_start)
        row.addWidget(QLabel("Count"))
        row.addWidget(self.reg_count)
        row.addWidget(read)
        row.addStretch()
        lay.addLayout(row)
        self.reg_table = QTableWidget(0, 4)
        self.reg_table.setHorizontalHeaderLabels(["Register", "Decimal", "Hex", "ASCII"])
        self.reg_table.horizontalHeader().setStretchLastSection(True)
        self.reg_table.verticalHeader().hide()
        self.reg_table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self.reg_table)
        tabs.addTab(reg, "Registers")
        # Log
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        mono = QFont("monospace")
        mono.setStyleHint(QFont.Monospace)
        self.log.setFont(mono)
        tabs.addTab(self.log, "Log")
        return tabs

    # --------------------------------------------------------------- actions

    def refresh_current(self) -> None:
        address = self.settings.value("station/address", "")
        name = self.settings.value("station/name", "")
        model = self.settings.value("station/model", "")
        if address:
            self.current_name.setText(f"Bluetti {display_name(model)}" if model else name)
            self.current_ble.setText(f"{name}\n{address}")
            self.forget_btn.setEnabled(True)
        else:
            self.current_name.setText("No station selected")
            self.current_ble.setText("The first station found will be used")
            self.forget_btn.setEnabled(False)

    def _forget(self) -> None:
        for key in ("station/address", "station/name", "station/model"):
            self.settings.remove(key)
        self.refresh_current()
        self.forgetRequested.emit()

    def _scan(self) -> None:
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Scanning…")
        self.scanRequested.emit()

    def _interval(self, value: int) -> None:
        self.settings.setValue("poll/interval", value)
        self.intervalChanged.emit(value)

    def _use_item(self, item: QListWidgetItem | None) -> None:
        if item is None or item.data(Qt.UserRole) is None:
            return
        self.connectRequested.emit(self.stations[item.data(Qt.UserRole)])

    # ----------------------------------------------------------------- slots

    def set_stations(self, stations: list[FoundStation]) -> None:
        self.stations = stations
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Scan")
        self.nearby.clear()
        if not stations:
            self.nearby.addItem("No power stations found. Is the station on and the phone app closed?")
            self.nearby.item(0).setFlags(Qt.NoItemFlags)
            return
        saved = self.settings.value("station/address", "")
        for i, s in enumerate(stations):
            enc = "encrypted" if s.encrypted else "plain" if s.encrypted is False else ""
            mark = "  ✓ current" if s.address == saved else ""
            item = QListWidgetItem(f"Bluetti {display_name(s.model)}  —  {s.name}\n"
                                   f"{s.address}   {s.rssi} dBm   {enc}{mark}")
            item.setData(Qt.UserRole, i)
            self.nearby.addItem(item)
        self.nearby.setCurrentRow(0)

    def set_values(self, values: dict) -> None:
        rows = [(k, v) for k, v in values.items() if v is not None]
        rows += [(k, v) for k, v in self.info.items() if v not in (None, "")]
        rows.sort(key=lambda kv: kv[0])
        self.details.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.details.setItem(i, 0, QTableWidgetItem(k))
            self.details.setItem(i, 1, QTableWidgetItem(_fmt_value(v)))

    def set_raw(self, start: int, result) -> None:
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

    def append_log(self, message: str) -> None:
        self.log.appendPlainText(message)
