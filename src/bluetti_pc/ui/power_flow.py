"""Power-flow diagram: inputs on the left, battery ring in the middle, outputs on the right.

Dots run along a line while power flows; more power, faster dots. Colors come
from the widget palette plus two accents, so it reads in light and dark themes.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..reading import Reading, format_minutes, format_power

CHARGE = QColor("#2e9e5b")    # power in / battery charging
DISCHARGE = QColor("#e08a1e")  # power out
LOW = QColor("#d64545")


class PowerFlowWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.reading: Reading | None = None
        self.connected = False
        self._phase = 0.0
        self.setMinimumSize(420, 260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    def set_reading(self, reading: Reading | None) -> None:
        self.reading = reading
        self.update()

    def set_connected(self, connected: bool) -> None:
        self.connected = connected
        self.update()

    def _tick(self) -> None:
        if self.reading and (self.reading.total_in > 0 or self.reading.total_out > 0):
            self._phase = (self._phase + 0.04) % 1.0
            self.update()

    # ---------------------------------------------------------------- paint

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = self.reading
        pal = self.palette()
        fg = pal.windowText().color()
        muted = QColor(fg)
        muted.setAlphaF(0.45)
        card = pal.base().color()

        cx, cy = w / 2, h / 2
        radius = min(w * 0.16, h * 0.36)
        node_w, node_h = min(150.0, w * 0.27), 58.0
        left_x, right_x = 12.0, w - node_w - 12
        top_y, bot_y = cy - radius * 0.95 - node_h / 2, cy + radius * 0.95 - node_h / 2

        nodes = [
            ("Grid (AC in)", r.ac_in if r else None, QRectF(left_x, top_y, node_w, node_h), True,
             self._voltage_text(r)),
            ("Solar / DC in", r.dc_in if r else None, QRectF(left_x, bot_y, node_w, node_h), True, ""),
            ("AC out", r.ac_out if r else None, QRectF(right_x, top_y, node_w, node_h), False,
             self._switch_text(r.ac_on if r else None)),
            ("DC / USB out", r.dc_out if r else None, QRectF(right_x, bot_y, node_w, node_h), False,
             self._switch_text(r.dc_on if r else None)),
        ]

        # Lines with moving dots.
        for _label, watts, rect, is_input, _sub in nodes:
            anchor = QPointF(rect.right(), rect.center().y()) if is_input else QPointF(rect.left(), rect.center().y())
            angle = math.atan2(anchor.y() - cy, anchor.x() - cx)
            ring = QPointF(cx + math.cos(angle) * (radius + 6), cy + math.sin(angle) * (radius + 6))
            start, end = (anchor, ring) if is_input else (ring, anchor)
            active = bool(watts and watts > 0)
            color = (CHARGE if is_input else DISCHARGE) if active else muted
            path = QPainterPath(start)
            mid_x = (start.x() + end.x()) / 2
            path.cubicTo(QPointF(mid_x, start.y()), QPointF(mid_x, end.y()), end)
            p.setPen(QPen(color, 2.5 if active else 1.5, Qt.SolidLine if active else Qt.DashLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            if active:
                speed = 1 + min(watts, 2000) / 400
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                for k in range(3):
                    t = (self._phase * speed + k / 3) % 1.0
                    p.drawEllipse(path.pointAtPercent(t), 4, 4)

        # Nodes.
        for label, watts, rect, is_input, sub in nodes:
            p.setPen(QPen(muted, 1))
            p.setBrush(card)
            p.drawRoundedRect(rect, 10, 10)
            p.setPen(muted)
            p.setFont(self._font(9))
            p.drawText(rect.adjusted(10, 6, -10, 0), Qt.AlignLeft | Qt.AlignTop, label)
            active = bool(watts and watts > 0)
            p.setPen((CHARGE if is_input else DISCHARGE) if active else fg)
            p.setFont(self._font(15, bold=True))
            p.drawText(rect.adjusted(10, 0, -10, -6), Qt.AlignLeft | Qt.AlignBottom, format_power(watts))
            if sub:
                p.setPen(muted)
                p.setFont(self._font(8))
                p.drawText(rect.adjusted(10, 0, -10, -8), Qt.AlignRight | Qt.AlignBottom, sub)

        # Battery ring.
        ring_rect = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
        p.setPen(QPen(muted, 10, Qt.SolidLine, Qt.FlatCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(ring_rect)
        soc = r.soc if r and r.soc is not None else None
        if soc is not None:
            color = LOW if soc <= 15 else (CHARGE if r.total_in > r.total_out + 30 else fg)
            p.setPen(QPen(color, 10, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring_rect, 90 * 16, int(-soc / 100 * 360 * 16))

        p.setPen(fg)
        p.setFont(self._font(int(radius * 0.28), bold=True))
        text = f"{soc:.0f}%" if soc is not None else ("…" if self.connected else "—")
        p.drawText(QRectF(cx - radius, cy - radius * 0.55, 2 * radius, radius * 0.8), Qt.AlignCenter, text)
        p.setPen(muted)
        p.setFont(self._font(10))
        p.drawText(QRectF(cx - radius, cy + radius * 0.3, 2 * radius, radius * 0.4),
                   Qt.AlignHCenter | Qt.AlignTop, self._eta_text(r))
        p.end()

    @staticmethod
    def _font(size: int, bold: bool = False) -> QFont:
        f = QFont()
        f.setPointSize(max(size, 6))
        f.setBold(bold)
        return f

    @staticmethod
    def _eta_text(r: Reading | None) -> str:
        if r is None:
            return ""
        eta = r.eta()
        if eta is None:
            if r.reported_minutes:
                return f"{format_minutes(round(r.reported_minutes))} left"
            return "Idle"
        kind, minutes = eta
        if kind == "charged":
            return "Fully charged"
        return f"{format_minutes(minutes)} to {kind}"

    @staticmethod
    def _voltage_text(r: Reading | None) -> str:
        if r is None or r.grid_voltage is None:
            return ""
        return f"{r.grid_voltage:.0f} V" if r.grid_voltage > 0 else "off"

    @staticmethod
    def _switch_text(on: bool | None) -> str:
        return "" if on is None else ("ON" if on else "OFF")
