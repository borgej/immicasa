"""A thin moving line: something is on its way. Shown only when the wait is long enough to be noticed."""

from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget

from core.language import tr
from core.config import BUSY_AFTER_MS, BUSY_LEAST_MS, BUSY_ROUND_S
from ui.theme import theme


def still() -> bool:
    """The user has turned animations off in Windows."""
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return not on.value


class Ring(QWidget):
    """Goes round while something is waited for. It stands still when animations are off in Windows, so there must be words beside it."""

    def __init__(self, size: int):
        super().__init__()
        self.setFixedSize(size, size)
        self.setAccessibleName(tr("Arbeider"))
        self._tick = QTimer(self, interval=16)
        self._tick.timeout.connect(self.update)

    def showEvent(self, _e) -> None:
        if not still():
            self._tick.start()

    def hideEvent(self, _e) -> None:
        self._tick.stop()

    def paintEvent(self, _e) -> None:
        p, t = QPainter(self), theme()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        p.setPen(QPen(t.line, 2))
        p.drawEllipse(box)
        p.setPen(QPen(t.accent, 2, c=Qt.PenCapStyle.RoundCap))
        turn = time.monotonic() / BUSY_ROUND_S % 1 if self._tick.isActive() else 0
        p.drawArc(box, round((90 - 360 * turn) * 16), -100 * 16)


class ActivityLine(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName(tr("Arbeider"))
        self._tick = QTimer(self, interval=16)
        self._tick.timeout.connect(self.update)
        self._begin = QTimer(self, singleShot=True, interval=BUSY_AFTER_MS)
        self._begin.timeout.connect(self._start)
        self._end = QTimer(self, singleShot=True)
        self._end.timeout.connect(self.hide)
        self._since = 0.0
        self.still, self.part = False, None     # part: how much is done, from 0 to 1, when that is known
        self.hide()

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._end.stop()                    # one job after another is one wait
            if self.isHidden() and not self._begin.isActive():
                self._begin.start()
        else:
            self._begin.stop()
            if not self.isHidden():             # a flash of a few milliseconds only looks like a fault
                self._end.start(max(0, int(BUSY_LEAST_MS - (time.monotonic() - self._since) * 1000)))

    def _start(self) -> None:
        self._since, self.still = time.monotonic(), still()
        self.show()
        self.raise_()

    def set_part(self, part: float | None) -> None:
        if part == self.part:
            return
        self.part = part
        if part is None and self.isVisible() and not self.still:
            self._tick.start()
        elif part is not None:
            self._tick.stop()
        self.update()

    def showEvent(self, _e) -> None:
        if not self.still and self.part is None:
            self._tick.start()

    def hideEvent(self, _e) -> None:
        self._tick.stop()

    def paintEvent(self, _e) -> None:
        p, w, t = QPainter(self), self.width(), theme()
        p.fillRect(self.rect(), t.line)
        if self.part is not None:
            return p.fillRect(QRectF(0, 0, w * min(1.0, self.part), self.height()), t.accent)
        if self.still:
            return p.fillRect(self.rect(), t.accent)
        x = (time.monotonic() - self._since) / BUSY_ROUND_S % 1
        p.fillRect(QRectF(w * (1.35 * x - 0.35), 0, w * 0.35, self.height()), t.accent)
