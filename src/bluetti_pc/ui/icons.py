"""Icons drawn with QPainter, so they scale and take any color without image files.

Each function draws into ``rect`` (a QRectF) with ``color``.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def _pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def sun(p: QPainter, rect: QRectF, color: QColor) -> None:
    c = rect.center()
    s = rect.width()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(c, s * 0.17, s * 0.17)
    p.setPen(_pen(color, s * 0.075))
    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(QPointF(c.x() + math.cos(a) * s * 0.30, c.y() + math.sin(a) * s * 0.30),
                   QPointF(c.x() + math.cos(a) * s * 0.42, c.y() + math.sin(a) * s * 0.42))


def plug(p: QPainter, rect: QRectF, color: QColor) -> None:
    """Mains plug lying sideways: two prongs left, body, cable right."""
    s = rect.width()
    x, y = rect.left(), rect.center().y()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    head = QPainterPath()
    head.moveTo(x + s * 0.34, y - s * 0.26)
    head.lineTo(x + s * 0.52, y - s * 0.26)
    head.quadTo(x + s * 0.70, y - s * 0.26, x + s * 0.70, y)
    head.quadTo(x + s * 0.70, y + s * 0.26, x + s * 0.52, y + s * 0.26)
    head.lineTo(x + s * 0.34, y + s * 0.26)
    head.closeSubpath()
    p.drawPath(head)
    p.setPen(_pen(color, s * 0.085))
    p.drawLine(QPointF(x + s * 0.12, y - s * 0.12), QPointF(x + s * 0.34, y - s * 0.12))
    p.drawLine(QPointF(x + s * 0.12, y + s * 0.12), QPointF(x + s * 0.34, y + s * 0.12))
    p.drawLine(QPointF(x + s * 0.70, y), QPointF(x + s * 0.92, y))


def usb(p: QPainter, rect: QRectF, color: QColor) -> None:
    """USB plug standing up, cable down."""
    s = rect.width()
    x, y = rect.center().x(), rect.top()
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x - s * 0.09, y + s * 0.12, s * 0.18, s * 0.18), s * 0.02, s * 0.02)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(x - s * 0.13, y + s * 0.30, s * 0.26, s * 0.28), s * 0.05, s * 0.05)
    p.setPen(_pen(color, s * 0.08))
    p.drawLine(QPointF(x, y + s * 0.58), QPointF(x, y + s * 0.88))


def socket(p: QPainter, rect: QRectF, color: QColor, hole: QColor) -> None:
    """AC outlet face: a disc with two slots."""
    s = rect.width()
    c = rect.center()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(c, s * 0.36, s * 0.36)
    p.setBrush(hole)
    for dx in (-0.13, 0.13):
        p.drawRoundedRect(QRectF(c.x() + dx * s - s * 0.045, c.y() - s * 0.11, s * 0.09, s * 0.17),
                          s * 0.04, s * 0.04)
    p.drawRoundedRect(QRectF(c.x() - s * 0.06, c.y() + s * 0.12, s * 0.12, s * 0.07), s * 0.03, s * 0.03)


def refresh(p: QPainter, rect: QRectF, color: QColor) -> None:
    s = rect.width()
    r = QRectF(rect.center().x() - s * 0.32, rect.center().y() - s * 0.32, s * 0.64, s * 0.64)
    p.setPen(_pen(color, s * 0.08))
    p.setBrush(Qt.NoBrush)
    p.drawArc(r, 100 * 16, 290 * 16)
    tip = QPointF(rect.center().x() + math.cos(math.radians(100)) * s * 0.32,
                  rect.center().y() - math.sin(math.radians(100)) * s * 0.32)
    p.drawLine(tip, QPointF(tip.x() + s * 0.17, tip.y() - s * 0.08))
    p.drawLine(tip, QPointF(tip.x() + s * 0.12, tip.y() + s * 0.15))


def gear(p: QPainter, rect: QRectF, color: QColor) -> None:
    s = rect.width()
    c = rect.center()
    path = QPainterPath()
    teeth = 8
    for i in range(teeth * 2):
        a = i * math.pi / teeth
        r = s * (0.42 if i % 2 == 0 else 0.32)
        a1, a2 = a - math.pi / teeth / 2, a + math.pi / teeth / 2
        p1 = QPointF(c.x() + math.cos(a1) * r, c.y() + math.sin(a1) * r)
        p2 = QPointF(c.x() + math.cos(a2) * r, c.y() + math.sin(a2) * r)
        if i == 0:
            path.moveTo(p1)
        else:
            path.lineTo(p1)
        path.lineTo(p2)
    path.closeSubpath()
    p.setPen(_pen(color, s * 0.07))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.drawEllipse(c, s * 0.12, s * 0.12)


def power(p: QPainter, rect: QRectF, color: QColor) -> None:
    s = rect.width()
    c = rect.center()
    r = QRectF(c.x() - s * 0.33, c.y() - s * 0.30, s * 0.66, s * 0.66)
    p.setPen(_pen(color, s * 0.08))
    p.setBrush(Qt.NoBrush)
    p.drawArc(r, 125 * 16, -250 * 16)
    p.drawLine(QPointF(c.x(), c.y() - s * 0.42), QPointF(c.x(), c.y() - s * 0.02))


def station(p: QPainter, rect: QRectF, color: QColor, accent: QColor) -> None:
    """A generic portable power station: box, handle, screen, sockets."""
    s = rect.width()
    x, y = rect.left(), rect.top()
    body = QRectF(x + s * 0.06, y + s * 0.24, s * 0.88, s * 0.62)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(body, s * 0.1, s * 0.1)
    p.setPen(_pen(color, s * 0.06))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x + s * 0.28, y + s * 0.10, s * 0.44, s * 0.2), s * 0.06, s * 0.06)
    p.setPen(Qt.NoPen)
    p.setBrush(accent)
    p.drawRoundedRect(QRectF(body.left() + s * 0.1, body.top() + s * 0.12, s * 0.3, s * 0.18),
                      s * 0.03, s * 0.03)
    p.setBrush(QColor(255, 255, 255, 170))
    for i in range(3):
        p.drawEllipse(QPointF(body.left() + s * 0.55 + i * s * 0.1, body.top() + s * 0.21), s * 0.035, s * 0.035)
    p.setBrush(accent)
    p.drawRect(QRectF(body.left(), body.bottom() - s * 0.16, body.width(), s * 0.05))
