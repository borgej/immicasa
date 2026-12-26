"""Above the picture: the way back to the left, the film strip in the middle of the picture, the tools to the right."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QWidget

from core.config import FILM_MOST


class TopBar(QWidget):
    EDGE = 12

    def __init__(self, back: QWidget, film: QWidget, edit: QWidget, below: QWidget):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._back, self._film, self._edit, self._below = back, film, edit, below
        for w in (back, film, edit):
            w.setParent(self)
        self.setFixedHeight(film.height())
        below.installEventFilter(self)          # the strip follows the picture when a panel comes or goes

    def sizeHint(self) -> QSize:
        return QSize(self._back.sizeHint().width() + self._edit.sizeHint().width() + self._film.SIZE + 4 * self.EDGE,
                     self._film.height())

    def eventFilter(self, w, e) -> bool:
        if w is self._below and e.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.arrange()
        return super().eventFilter(w, e)

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.LayoutRequest:       # other words on a button
            self.arrange()
        return super().event(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.arrange()

    def arrange(self) -> None:
        for w, right in ((self._back, False), (self._edit, True)):
            size = w.sizeHint()
            x = self.width() - self.EDGE - size.width() if right else self.EDGE
            w.setGeometry(x, (self.height() - size.height()) // 2, size.width(), size.height())
        view = self.parentWidget()
        middle = self.width() // 2
        if view is not None and view.isAncestorOf(self._below):
            middle = self._below.mapTo(view, self._below.rect().center()).x() - self.x()
        room = 2 * min(middle - self._back.geometry().right() - self.EDGE, self._edit.x() - self.EDGE - middle)
        step = self._film.SIZE + self._film.GAP
        n = min(FILM_MOST, max(1, (room + self._film.GAP) // step))
        n -= 1 - n % 2                          # as many before as after, and none cut in half
        wide = n * step - self._film.GAP + 4    # the frame around the current one
        self._film.setGeometry(middle - wide // 2, 0, wide, self._film.height())
