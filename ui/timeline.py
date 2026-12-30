"""The timeline: one bar per month, as long as that month has pictures.
Click or drag to travel; the marker shows where the lightbox is."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QToolTip, QWidget

from core.config import ELSE, INSIDE, MISSING
from core.language import tr
from core.library import SIZE, Section, is_month, month_short, pictures
from ui.theme import CAPTION, font, theme

WIDTH, PAD, LABEL = 84, 14, 40


def _mark(s: Section) -> str:
    """What stands beside the bars: the year, or the letter when sorted by name."""
    return s.bucket[:4] if is_month(s.bucket) else s.title


class Timeline(QWidget):
    travelled = Signal(str)                         # bucket

    def __init__(self):
        super().__init__()
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Tidslinje"))
        self.sections: list[Section] = []
        self.current: Section | None = None
        self._hover = -1
        self._peak = 1

    def show_sections(self, sections: list[Section]) -> None:
        self.sections = [s for s in sections if s.bucket and not s.bucket.startswith((SIZE, MISSING, ELSE, INSIDE))]
        self._peak = max((s.count for s in self.sections), default=1)
        self._hover = -1
        self.setVisible(len(self.sections) > 2)
        self.update()

    def set_current(self, section: Section) -> None:
        self.current = section
        self.update()

    def _slice(self) -> float:
        return (self.height() - 2 * PAD) / max(1, len(self.sections))

    def _at(self, y: float) -> int:
        return max(0, min(len(self.sections) - 1, int((y - PAD) / self._slice())))

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.fillRect(self.rect(), t.canvas)
        if not self.sections:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font(CAPTION))
        step, room = self._slice(), self.width() - LABEL - 10
        thick = max(1.0, min(6.0, step * 0.72))
        roomy = step >= 20                    # bars far enough apart for a word beside each
        last_year, last_y = "", -100.0
        for i, s in enumerate(self.sections):
            y = PAD + (i + 0.5) * step
            here = s is self.current
            length = max(2.0, room * math.sqrt(s.count / self._peak))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.text if i == self._hover else t.accent if here else t.muted)
            p.setOpacity(1 if here or i == self._hover else 0.55)
            p.drawRoundedRect(QRectF(LABEL, y - thick / 2, length, thick), thick / 2, thick / 2)
            p.setOpacity(1)
            year = _mark(s)
            if roomy and is_month(s.bucket):
                word = year if year != last_year else month_short(s.bucket)
            elif year != last_year and y - last_y >= 17:
                word = year
            else:
                word = ""
            if word:
                lit = here or (word == year and self.current is not None and _mark(self.current) == year)
                p.setPen(t.text if lit else t.muted)
                p.drawText(QRectF(0, y - 8, LABEL - 8, 16),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, word)
                last_y = y
            last_year = year
        for i, s in enumerate(self.sections):
            if s is self.current:
                y = PAD + (i + 0.5) * step
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.accent)
                p.drawPolygon([QPointF(LABEL - 7, y - 4), QPointF(LABEL - 7, y + 4), QPointF(LABEL - 2, y)])

    def _travel(self, y: float) -> None:
        if self.sections:
            self.travelled.emit(self.sections[self._at(y)].bucket)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._travel(e.position().y())

    def mouseMoveEvent(self, e) -> None:
        if not self.sections:
            return
        self._hover = self._at(e.position().y())
        s = self.sections[self._hover]
        QToolTip.showText(e.globalPosition().toPoint(), f"{s.title}: {pictures(s.count)}", self)
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._travel(e.position().y())
        self.update()

    def leaveEvent(self, _e) -> None:
        self._hover = -1
        self.update()
