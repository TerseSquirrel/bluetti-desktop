"""Small custom widgets: toggle switch, segmented control, icon button, separator."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QWidget

from . import theme


class ToggleSwitch(QAbstractButton):
    """An animated on/off switch."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on: bool) -> None:  # noqa: N802 (Qt API)
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        off = theme.alpha(theme.text(self.palette()), 0.22)
        track = QColor(
            int(off.red() + (theme.ACCENT.red() - off.red()) * self._pos),
            int(off.green() + (theme.ACCENT.green() - off.green()) * self._pos),
            int(off.blue() + (theme.ACCENT.blue() - off.blue()) * self._pos),
            int(off.alpha() + (255 - off.alpha()) * self._pos),
        )
        if not self.isEnabled():
            track.setAlphaF(track.alphaF() * 0.45)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4
        x = r.left() + 2 + (r.width() - d - 4) * self._pos
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        p.setBrush(QColor("#ffffff") if self.isEnabled() else QColor("#f0f0f0"))
        p.drawEllipse(QRectF(x, r.top() + 2, d, d))


class SegmentedControl(QWidget):
    """A row of mutually exclusive text segments."""

    changed = Signal(int)

    def __init__(self, labels: list[str], current: int = 0, parent=None):
        super().__init__(parent)
        self.labels = labels
        self.current = current
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = sum(fm.horizontalAdvance(t) + 26 for t in self.labels)
        return QSize(max(w, 180), fm.height() + 10)

    def set_current(self, index: int) -> None:
        if index != self.current:
            self.current = index
            self.update()
            self.changed.emit(index)

    def mousePressEvent(self, event) -> None:
        seg = self.width() / len(self.labels)
        self.set_current(min(int(event.position().x() // seg), len(self.labels) - 1))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.card(pal))
        p.drawRoundedRect(r, 7, 7)
        seg = r.width() / len(self.labels)
        for i, label in enumerate(self.labels):
            cell = QRectF(r.left() + i * seg, r.top(), seg, r.height())
            if i == self.current:
                p.setBrush(theme.alpha(theme.text(pal), 0.55 if theme.is_dark(pal) else 0.5))
                p.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 6, 6)
                p.setPen(pal.window().color())
            else:
                p.setPen(theme.text(pal))
                if i > 0 and i - 1 != self.current:
                    p.save()
                    p.setPen(theme.faint(pal))
                    p.drawLine(int(cell.left()), int(cell.top() + 6), int(cell.left()), int(cell.bottom() - 6))
                    p.restore()
            p.drawText(cell, Qt.AlignCenter, label)
            p.setPen(Qt.NoPen)


class IconButton(QAbstractButton):
    """A flat button showing a painted icon."""

    def __init__(self, draw: Callable, tooltip: str, parent=None):
        super().__init__(parent)
        self._draw = draw
        self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(30, 30)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse() or self.isDown():
            p.setPen(Qt.NoPen)
            p.setBrush(theme.card(self.palette()))
            p.drawRoundedRect(QRectF(self.rect()), 7, 7)
        color = theme.text(self.palette()) if self.underMouse() else theme.muted(self.palette())
        self._draw(p, QRectF(5, 5, self.width() - 10, self.height() - 10), color)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)


class Separator(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), theme.faint(self.palette()))


class StatusDot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.color = theme.muted(self.palette())
        self.setFixedSize(10, 10)

    def set_color(self, color: QColor) -> None:
        self.color = color
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(QRectF(1, 1, 8, 8))
