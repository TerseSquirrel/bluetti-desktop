"""History chart: input and output power as filled areas, battery level as a line.

Battery uses the full chart height for 0-100 %, the power axis is labelled on
the left. Gaps in the data (app closed, station out of range) break the lines.
Hovering shows the values at that time.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..history import History, Sample
from ..reading import format_power
from . import theme
from .widgets import SegmentedControl

RANGES = [("15 min", 15 * 60, 5 * 60), ("1 h", 3600, 15 * 60), ("24 h", 24 * 3600, 6 * 3600)]


def _nice_max(value: float) -> float:
    for step in (100, 200, 250, 500, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000):
        if value <= step:
            return step
    return (int(value / 5000) + 1) * 5000


def _axis_label(w: float) -> str:
    return f"{w / 1000:.1f} kW" if w >= 1000 else f"{w:.0f} W"


class _Legend(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        for label, color in (("In", theme.GREEN), ("Out", theme.ORANGE), ("Battery", theme.BLUE)):
            item = QLabel(f'<span style="color:{color.name()}">●</span> {label}')
            lay.addWidget(item)
        lay.addStretch()


class _Plot(QWidget):
    def __init__(self, history: History, parent=None):
        super().__init__(parent)
        self.history = history
        self.seconds, self.tick = RANGES[1][1], RANGES[1][2]
        self.interval = 3.0
        self.hover_x: float | None = None
        self.setMouseTracking(True)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def leaveEvent(self, _e) -> None:
        self.hover_x = None
        self.update()

    def mouseMoveEvent(self, e) -> None:
        self.hover_x = e.position().x()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        now = time.time()
        start = now - self.seconds
        data = self.history.series(self.seconds, now)

        small = QFont()
        small.setPointSizeF(9.5)
        p.setFont(small)
        fm = p.fontMetrics()

        peak = max([max(s.power_in, s.power_out) for s in data] + [50])
        top_w = _nice_max(peak * 1.05)
        label_w = fm.horizontalAdvance("8888 W") + 6
        plot = QRectF(label_w, 6, self.width() - label_w - 4, self.height() - fm.height() - 12)

        def x_of(t: float) -> float:
            return plot.left() + (t - start) / self.seconds * plot.width()

        def y_of(w: float) -> float:
            return plot.bottom() - min(w, top_w) / top_w * plot.height()

        def y_soc(s: float) -> float:
            return plot.bottom() - s / 100 * plot.height()

        # Grid: dashed lines at the top and middle, labels on the left.
        dash = QPen(theme.faint(pal), 1, Qt.DashLine)
        for frac in (1.0, 0.5):
            y = plot.bottom() - frac * plot.height()
            p.setPen(dash)
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(theme.muted(pal))
            p.drawText(QRectF(0, y - fm.height() / 2, label_w - 6, fm.height()),
                       Qt.AlignRight | Qt.AlignVCenter, _axis_label(top_w * frac))
        p.setPen(QPen(theme.faint(pal), 1))
        p.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        # Time ticks.
        first = (int(start) // self.tick + 1) * self.tick
        t = first
        while t < now:
            x = x_of(t)
            p.setPen(dash)
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            p.setPen(theme.muted(pal))
            label = time.strftime("%H:%M", time.localtime(t))
            p.drawText(QRectF(x - 30, plot.bottom() + 3, 60, fm.height()), Qt.AlignCenter, label)
            t += self.tick

        if not data:
            p.setPen(theme.muted(pal))
            p.drawText(plot, Qt.AlignCenter, "No data yet")
            return

        max_gap = max(self.interval * 4, 90 if self.seconds > 3600 else 20)
        segments = self._segments(data, max_gap)
        p.setClipRect(plot.adjusted(-1, -4, 1, 1))
        for attr, color in (("power_in", theme.GREEN), ("power_out", theme.ORANGE)):
            for seg in segments:
                line = QPainterPath()
                for i, s in enumerate(seg):
                    pt = QPointF(x_of(s.t), y_of(getattr(s, attr)))
                    line.moveTo(pt) if i == 0 else line.lineTo(pt)
                area = QPainterPath(line)
                area.lineTo(x_of(seg[-1].t), plot.bottom())
                area.lineTo(x_of(seg[0].t), plot.bottom())
                area.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(theme.alpha(color, 0.22))
                p.drawPath(area)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(line)
        for seg in segments:
            line = QPainterPath()
            started = False
            for s in seg:
                if s.soc is None:
                    continue
                pt = QPointF(x_of(s.t), y_soc(s.soc))
                line.moveTo(pt) if not started else line.lineTo(pt)
                started = True
            p.setPen(QPen(theme.BLUE, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(line)
        p.setClipping(False)

        if self.hover_x is not None and plot.left() <= self.hover_x <= plot.right():
            self._draw_hover(p, data, plot, x_of, start)

    @staticmethod
    def _segments(data: list[Sample], max_gap: float) -> list[list[Sample]]:
        segments: list[list[Sample]] = [[data[0]]]
        for prev, s in zip(data, data[1:]):
            if s.t - prev.t > max_gap:
                segments.append([s])
            else:
                segments[-1].append(s)
        return segments

    def _draw_hover(self, p: QPainter, data, plot: QRectF, x_of, start: float) -> None:
        pal = self.palette()
        t = start + (self.hover_x - plot.left()) / plot.width() * self.seconds
        s = min(data, key=lambda d: abs(d.t - t))
        x = x_of(s.t)
        p.setPen(QPen(theme.muted(pal), 1))
        p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        lines = [time.strftime("%H:%M:%S", time.localtime(s.t)),
                 f"In {format_power(s.power_in)}", f"Out {format_power(s.power_out)}"]
        if s.soc is not None:
            lines.append(f"Battery {s.soc:.0f}%")
        fm = p.fontMetrics()
        bw = max(fm.horizontalAdvance(line) for line in lines) + 16
        bh = fm.height() * len(lines) + 10
        bx = x + 8 if x + 8 + bw < plot.right() else x - 8 - bw
        box = QRectF(bx, plot.top() + 4, bw, bh)
        p.setPen(Qt.NoPen)
        p.setBrush(pal.window().color())
        p.drawRoundedRect(box, 6, 6)
        p.setBrush(theme.card(pal))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(theme.text(pal))
        for i, line in enumerate(lines):
            p.drawText(QPointF(box.left() + 8, box.top() + 5 + fm.ascent() + i * fm.height()), line)


class HistoryChart(QWidget):
    def __init__(self, history: History, range_index: int = 1, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(_Legend())
        top.addStretch()
        self.ranges = SegmentedControl([r[0] for r in RANGES], range_index)
        self.ranges.changed.connect(self._range_changed)
        top.addWidget(self.ranges)
        lay.addLayout(top)
        self.plot = _Plot(history)
        lay.addWidget(self.plot, 1)
        self._range_changed(range_index)
        # Keep the time axis moving even between readings.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.plot.update)
        self._timer.start(10_000)

    def _range_changed(self, index: int) -> None:
        _label, self.plot.seconds, self.plot.tick = RANGES[index]
        self.plot.update()

    def refresh(self) -> None:
        self.plot.update()
