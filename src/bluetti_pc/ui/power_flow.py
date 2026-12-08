"""Power-flow diagram.

Solar/DC and grid at the top, DC/USB and AC at the bottom, the battery gauge in
the middle. A line runs from each node to the gauge; while power flows it takes
the node's color and dots travel along it (towards the battery for inputs, away
for outputs), faster with more power.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..reading import Reading, format_minutes, format_power
from . import icons, theme

NODE_R = 23.0
GAUGE_R = 60.0
GAUGE_W = 11.0
DOT_GAP = 16.0


@dataclass
class _Node:
    label: str
    watts: float | None
    center: QPointF
    is_input: bool
    icon: Callable
    top: bool
    left: bool


class PowerFlowWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.reading: Reading | None = None
        self.connected = False
        self._offset = 0.0
        self._pulse = 0.0
        self._last = time.monotonic()
        self.setMinimumSize(360, 250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    def set_reading(self, reading: Reading | None) -> None:
        self.reading = reading
        self.update()

    def set_connected(self, connected: bool) -> None:
        self.connected = connected
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        r = self.reading
        if r and (r.total_in > 0 or r.total_out > 0) and self.isVisible():
            self._offset += dt
            self._pulse = (self._pulse + dt / 2.2) % 1.0
            self.update()

    # ------------------------------------------------------------------ paint

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        w, h = self.width(), self.height()
        r = self.reading
        cx, cy = w / 2, h / 2 + 2
        lx, rx = NODE_R + 6, w - NODE_R - 6
        ty, by = NODE_R + 6, h - NODE_R - 6

        grid_sub = "Grid"
        if r and r.grid_voltage is not None:
            grid_sub = f"Grid · {r.grid_voltage:.0f} V" if r.grid_voltage > 0 else "Grid off"
        nodes = [
            _Node("Solar / DC", r.dc_in if r else None, QPointF(lx, ty), True, icons.sun, True, True),
            _Node(grid_sub, r.ac_in if r else None, QPointF(rx, ty), True, icons.plug, True, False),
            _Node("DC / USB", r.dc_out if r else None, QPointF(lx, by), False, icons.usb, False, True),
            _Node("AC", r.ac_out if r else None, QPointF(rx, by), False, None, False, False),
        ]

        for n in nodes:
            self._draw_line(p, n, cx, cy)
        for n in nodes:
            self._draw_node(p, n)
            self._draw_label(p, n)
        self._draw_gauge(p, cx, cy)
        p.end()

    def _path(self, n: _Node, cx: float, cy: float) -> QPainterPath:
        """Node -> vertical -> rounded corner -> horizontal -> gauge side."""
        line_y = cy - 13 if n.top else cy + 13
        gauge_x = cx - GAUGE_R - 10 if n.left else cx + GAUGE_R + 10
        start = QPointF(n.center.x(), n.center.y() + (NODE_R + 4 if n.top else -(NODE_R + 4)))
        corner = min(16.0, abs(line_y - start.y()))
        dir_y = 1 if n.top else -1
        dir_x = 1 if n.left else -1
        path = QPainterPath(start)
        path.lineTo(start.x(), line_y - dir_y * corner)
        path.quadTo(QPointF(start.x(), line_y), QPointF(start.x() + dir_x * corner, line_y))
        path.lineTo(gauge_x, line_y)
        return path

    def _active(self, n: _Node) -> bool:
        return bool(n.watts and n.watts > 0)

    def _color(self, n: _Node):
        return theme.GREEN if n.is_input else theme.ORANGE

    def _draw_line(self, p: QPainter, n: _Node, cx: float, cy: float) -> None:
        path = self._path(n, cx, cy)
        pal = self.palette()
        if not self._active(n):
            p.setPen(QPen(theme.faint(pal), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            return
        color = self._color(n)
        p.setPen(QPen(theme.alpha(color, 0.30), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        length = path.length()
        speed = 14 + min(n.watts, 2500) / 2500 * 46  # px/s
        shift = (self._offset * speed) % DOT_GAP
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        d = shift
        while d < length:
            # Inputs flow node -> battery (path direction), outputs the other way.
            at = d if n.is_input else length - d
            p.drawEllipse(path.pointAtPercent(path.percentAtLength(at)), 3.2, 3.2)
            d += DOT_GAP

    def _draw_node(self, p: QPainter, n: _Node) -> None:
        pal = self.palette()
        active = self._active(n)
        color = self._color(n)
        p.setPen(Qt.NoPen)
        if active:
            p.setBrush(theme.alpha(color, 0.28))
            p.drawEllipse(n.center, NODE_R + 5, NODE_R + 5)
            p.setBrush(color)
            icon_color = QColor("#ffffff")
        else:
            p.setBrush(theme.faint(pal))
            icon_color = theme.muted(pal)
        p.drawEllipse(n.center, NODE_R, NODE_R)
        box = QRectF(n.center.x() - NODE_R * 0.62, n.center.y() - NODE_R * 0.62, NODE_R * 1.24, NODE_R * 1.24)
        if n.icon is None:
            hole = color if active else pal.window().color()
            icons.socket(p, box, icon_color, hole)
        else:
            n.icon(p, box, icon_color)

    def _draw_label(self, p: QPainter, n: _Node) -> None:
        pal = self.palette()
        gap = NODE_R + 12
        width = self.width() / 2 - gap - 20
        if n.left:
            rect_x, align = n.center.x() + gap, Qt.AlignLeft
        else:
            rect_x, align = n.center.x() - gap - width, Qt.AlignRight
        value = format_power(n.watts) if n.watts is not None else "—"
        p.setPen(theme.text(pal))
        p.setFont(_font(19, QFont.Bold))
        p.drawText(QRectF(rect_x, n.center.y() - 26, width, 28), align | Qt.AlignBottom, value)
        p.setPen(theme.muted(pal))
        p.setFont(_font(10.5))
        p.drawText(QRectF(rect_x, n.center.y() + 3, width, 20), align | Qt.AlignTop, n.label)

    def _draw_gauge(self, p: QPainter, cx: float, cy: float) -> None:
        pal = self.palette()
        r = self.reading
        rect = QRectF(cx - GAUGE_R, cy - GAUGE_R, 2 * GAUGE_R, 2 * GAUGE_R)
        start, sweep = 225 * 16, -270 * 16
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(theme.faint(pal), GAUGE_W, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, start, sweep)

        soc = r.soc if r else None
        if soc is not None:
            color = theme.RED if soc <= 15 else theme.GREEN
            span = int(sweep * max(soc, 1) / 100)
            p.setPen(QPen(color, GAUGE_W, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, start, span)
            if r.total_in > r.total_out + 30 and soc < 100:
                # Charging: a lighter band sweeps along the filled arc.
                band = 26 * 16
                pos = start + int((span + band) * self._pulse) - band
                lo, hi = max(pos, start + span), min(pos + band, start)
                if hi > lo:
                    p.setPen(QPen(QColor(255, 255, 255, 115),
                                  GAUGE_W - 3, Qt.SolidLine, Qt.RoundCap))
                    p.drawArc(rect, lo, hi - lo)

        # Percentage: big number, small "%".
        p.setPen(theme.text(pal))
        big = _font(38, QFont.Bold)
        small = _font(16, QFont.Bold)
        num = f"{soc:.0f}" if soc is not None else ("…" if self.connected else "—")
        p.setFont(big)
        num_w = p.fontMetrics().horizontalAdvance(num)
        p.setFont(small)
        pct_w = p.fontMetrics().horizontalAdvance("%") if soc is not None else 0
        x0 = cx - (num_w + pct_w + 2) / 2
        baseline = cy + 8
        p.setFont(big)
        p.drawText(QPointF(x0, baseline), num)
        if soc is not None:
            p.setFont(small)
            p.drawText(QPointF(x0 + num_w + 2, baseline), "%")

        main, sub = self._eta_lines()
        if main:
            p.setFont(_font(11, QFont.Bold))
            p.drawText(QRectF(cx - GAUGE_R, cy + 14, 2 * GAUGE_R, 18), Qt.AlignCenter, main)
        if sub:
            p.setPen(theme.muted(pal))
            p.setFont(_font(10))
            p.drawText(QRectF(cx - GAUGE_R, cy + 31, 2 * GAUGE_R, 16), Qt.AlignCenter, sub)

    def _eta_lines(self) -> tuple[str, str]:
        r = self.reading
        if r is None:
            return ("", "")
        eta = r.eta()
        if eta is None:
            if r.reported_minutes:
                return (format_minutes(round(r.reported_minutes)), "left")
            return ("", "idle")
        kind, minutes = eta
        if kind == "charged":
            return ("Full", "")
        return (format_minutes(minutes), "to full" if kind == "full" else "left")


def _font(size: float, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont()
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f
