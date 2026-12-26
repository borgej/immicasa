"""The mouse wheel moves a page evenly instead of in jumps. It starts at once and slows down at the end."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QApplication

from core.config import GLIDE_S
from ui.activity import still


class Glide(QObject):
    def __init__(self, area: QAbstractScrollArea):
        super().__init__(area)
        self._area, self._bar = area, area.verticalScrollBar()
        self._at = self._goal = 0.0
        self._shown = self._when = 0
        self._tick = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        self._tick.timeout.connect(self._step)
        if isinstance(area, QAbstractItemView):
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        area.installEventFilter(self)
        area.viewport().installEventFilter(self)
        self._bar.installEventFilter(self)

    @property
    def moving(self) -> bool:
        return self._tick.isActive()

    def stop(self) -> None:
        if self.moving:
            self._tick.stop()
            self._area.viewport().update()      # what is on the screen now is there to be looked at

    def shifted(self, by: int) -> None:
        """The page was laid out anew under the user, and what was seen is now `by` pixels further down."""
        self._at, self._goal, self._shown = self._at + by, self._goal + by, self._shown + by

    def eventFilter(self, _watched, e) -> bool:
        kind = e.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.Hide):
            self.stop()
        elif kind == QEvent.Type.Wheel:
            return self._wheel(e)
        return False

    def _wheel(self, e) -> bool:
        turned = e.angleDelta().y()
        if not turned or not e.pixelDelta().isNull() or e.modifiers() or not self._bar.maximum() or still():
            self.stop()
            return False                        # as before, also when Windows is set to show no animations
        page = self._bar.pageStep()
        lines = QApplication.wheelScrollLines() * self._bar.singleStep()
        if abs(turned) / 120 * lines < 1:       # a touchpad, barely moved: Qt adds them up
            self.stop()
            return False
        if not self.moving or (self._goal - self._at) * turned > 0:     # the other way: turn round at once
            self._at = self._goal = float(self._bar.value())
        self._goal -= turned / 120 * min(lines, page)
        self._goal = min(max(self._goal, 0.0), float(self._bar.maximum()))
        if not self.moving and self._goal != self._at:
            screen = self._area.screen()
            self._tick.start(max(4, int(1000 / max(30.0, screen.refreshRate() if screen else 60.0))))
            self._shown = self._bar.value()
            self._when = time.perf_counter() - self._tick.interval() / 1000
            self._step()                        # the answer comes now, not with the next picture
        e.accept()
        return True

    def _step(self) -> None:
        if self._bar.value() != self._shown or self._bar.isSliderDown():
            return self.stop()                  # something else has moved it
        now = time.perf_counter()
        self._goal = min(self._goal, float(self._bar.maximum()))
        self._at += (self._goal - self._at) * (1 - math.exp((self._when - now) / GLIDE_S))
        self._when = now
        if abs(self._goal - self._at) < 0.5:
            self._at = self._goal
            self.stop()
        self._shown = round(self._at)
        self._bar.setValue(self._shown)
