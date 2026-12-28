"""The small picture in front of each kind of work: a face, text, or what is in a picture. It only moves while that work is going on."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from core.config import WORK_ICON, WORK_ICON_MS, WORK_ICON_ROUND_S
from ui.activity import still
from ui.theme import theme

SIDE = 24.0                                     # what the numbers below are measured in
REST = {"faces": 0.0, "text": 1.0, "content": 0.12}     # where each stands when nothing moves


class WorkIcon(QWidget):
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind, self.moving, self._since = kind, False, 0.0
        self.setFixedSize(WORK_ICON, WORK_ICON)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._tick = QTimer(self, interval=WORK_ICON_MS)
        self._tick.timeout.connect(self.update)

    def set_moving(self, moving: bool) -> None:
        if moving != self.moving:
            self.moving, self._since = moving, time.monotonic()
            self._run()
            self.update()

    def _run(self) -> None:
        self._tick.start() if self.moving and self.isVisible() and not still() else self._tick.stop()

    def showEvent(self, _e) -> None: self._run()

    def hideEvent(self, _e) -> None: self._tick.stop()

    def paintEvent(self, _e) -> None:
        t = theme()
        at = (time.monotonic() - self._since) / WORK_ICON_ROUND_S % 1 if self._tick.isActive() else REST[self.kind]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / SIDE, self.height() / SIDE)
        getattr(self, "_" + self.kind)(p, at, t.text if self.moving else t.muted, t.accent if self.moving else t.muted)

    @staticmethod
    def _pen(p: QPainter, color: QColor, width: float = 1.6) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def _faces(self, p: QPainter, at: float, color: QColor, lit: QColor) -> None:
        """Somebody in a frame that closes in on them."""
        self._pen(p, color)
        p.drawEllipse(QPointF(12, 9.6), 2.9, 2.9)
        body = QPainterPath(QPointF(6.9, 18))
        body.cubicTo(7.2, 13.2, 16.8, 13.2, 17.1, 18)
        p.drawPath(body)
        self._pen(p, lit)
        out = 9.9 - 1.5 * (1 - math.cos(at * math.tau)) / 2
        for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            corner = QPainterPath(QPointF(12 + x * out, 12 + y * (out - 3.6)))
            corner.lineTo(12 + x * out, 12 + y * out)
            corner.lineTo(12 + x * (out - 3.6), 12 + y * out)
            p.drawPath(corner)

    def _text(self, p: QPainter, at: float, color: QColor, lit: QColor) -> None:
        """Lines that are read one after the other."""
        lines = ((5.5, 20), (10, 17), (14.5, 20), (19, 13))
        faint = QColor(color)
        faint.setAlphaF(color.alphaF() * (0.4 if self.moving else 1))
        done = at * (len(lines) + 1)            # and a moment when all of it has been read
        for n, (y, end) in enumerate(lines):
            self._pen(p, faint, 1.8)
            p.drawLine(QPointF(4, y), QPointF(end, y))
            if self.moving and done > n:
                self._pen(p, lit, 1.8)
                p.drawLine(QPointF(4, y), QPointF(4 + (end - 4) * min(1, done - n), y))

    def _content(self, p: QPainter, at: float, color: QColor, lit: QColor) -> None:
        """A picture, and a magnifying glass that goes round in it."""
        glass = QPointF(13.4 + 3.4 * math.cos(at * math.tau), 12.2 + 2.6 * math.sin(at * math.tau))
        p.save()
        outside = QPainterPath()
        outside.addRect(QRectF(0, 0, SIDE, SIDE))
        hole = QPainterPath()
        hole.addEllipse(glass, 5.4, 5.4)
        p.setClipPath(outside.subtracted(hole))
        self._pen(p, color)
        p.drawRoundedRect(QRectF(2.5, 4, 19, 15.5), 2.5, 2.5)
        hill = QPainterPath(QPointF(3.4, 17.6))
        hill.lineTo(8.6, 11.4)
        hill.lineTo(12.2, 15.4)
        hill.lineTo(15, 12.8)
        hill.lineTo(20.6, 18)
        p.drawPath(hill)
        p.restore()
        self._pen(p, lit, 1.8)
        p.drawEllipse(glass, 3.7, 3.7)
        p.drawLine(glass + QPointF(2.8, 2.8), glass + QPointF(5.6, 5.6))
