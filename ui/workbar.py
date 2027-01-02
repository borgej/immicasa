"""At the top, before the settings: what is going on in the pictures on the PC. With words when there is room, and else only what shows it."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.config import WORK_GAP, WORK_LINE
from ui.theme import CAPTION, font


class WorkBar(QWidget):
    placed = Signal()                           # others in the row may have got another width

    def __init__(self, *strips):
        """strips: each has `wanted`, `asks`, `busy`, `shorten(short)` and `needs(short)`."""
        super().__init__()
        self._strips = strips
        self._last = None
        for s in strips:
            s.setParent(self)
            s.told.connect(self.arrange)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:
        """Room for what must be there, without words. The search field and the rest get what is left."""
        return QSize(self._wide(self._must(), []), 2 * QFontMetrics(font(CAPTION)).height() + WORK_LINE)       # the same when nothing goes on, so the pictures stay where they are

    sizeHint = minimumSizeHint

    def _shown(self) -> list:
        return [s for s in self._strips if s.wanted]

    def _must(self) -> list:
        """What is never left out: a question to the user, what is at work, and where the keyboard is (as on "go on" after a pause)."""
        shown, at = self._shown(), self.window().focusWidget()
        return [s for s in shown if s.asks or s.busy or at and s.isAncestorOf(at)] or shown[:1]

    @staticmethod
    def _wide(there: list, words: list) -> int:
        return sum(s.needs(s not in words) for s in there) + WORK_GAP * max(0, len(there) - 1)

    def _forms(self, shown: list):
        """Which ones are there, and which of them have words: the most there can be room for first."""
        must = self._must()
        first = next((s for s in must if s.asks), must[0])
        yield shown, shown
        yield shown, [first]
        yield shown, []
        yield must, [first]
        yield must, []

    def arrange(self) -> None:
        shown, there, words = self._shown(), [], []
        if shown:
            for there, words in self._forms(shown):
                if self._wide(there, words) <= self.width():
                    break
        x = self.width()
        for s in reversed(self._strips):
            s.setVisible(s in there)
            if s in there:
                s.shorten(s not in words)
                wide = s.needs(s not in words)
                s.setGeometry(x - wide, 0, wide, self.height())
                x -= wide + WORK_GAP
        if (now := self.minimumSizeHint()) != self._last:
            self._last = now
            self.updateGeometry()
            self.placed.emit()

    def resizeEvent(self, _e) -> None:
        self.arrange()
        self.placed.emit()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            QTimer.singleShot(0, self, self.arrange)            # when the words in it have got the new size too
