"""Colors shared by the custom-painted widgets. Neutrals follow the Qt palette
so the panel works in light and dark themes; accents are fixed."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

GREEN = QColor("#3fc463")    # power in, battery
ORANGE = QColor("#f4a03f")   # power out
BLUE = QColor("#5b8def")     # battery line in the chart
RED = QColor("#e5534b")      # low battery, errors
ACCENT = QColor("#3478f6")   # switches, selected segment


def alpha(color: QColor, a: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(a)
    return c


def is_dark(palette: QPalette | None = None) -> bool:
    palette = palette or QApplication.palette()
    return palette.window().color().lightness() < 128


def text(palette: QPalette) -> QColor:
    return palette.windowText().color()


def muted(palette: QPalette) -> QColor:
    return alpha(text(palette), 0.55)


def faint(palette: QPalette) -> QColor:
    """Inactive lines, gauge track, inactive node fill."""
    return alpha(text(palette), 0.16 if is_dark(palette) else 0.13)


def card(palette: QPalette) -> QColor:
    """Slightly raised surface (segmented control, chart hover box)."""
    return alpha(text(palette), 0.08)
