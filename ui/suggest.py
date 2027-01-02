"""The list below the search field: what was searched for lately, and what in the library has a name like that."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QApplication, QLineEdit, QListWidget, QListWidgetItem, QStyledItemDelegate

from core.config import SUGGEST_LATELY, SUGGEST_NAMES, SUGGEST_ROW
from core.language import tr
from ui.theme import CAPTION, font, paint_icon, theme

EDGE, CROSS = 5, 32                             # around the rows, and the width of the cross at the end of one
WHAT = Qt.ItemDataRole.UserRole
FORGET = ("forget",)                          # the spec of the last row, which removes all that was searched for lately


@dataclass(frozen=True)
class Known:
    """Something in the library that can be opened."""
    name: str
    group: str                                  # what is said to the right: what it is, or what it lies in
    glyph: str
    spec: tuple = field(hash=False)
    count: int = 0


def ranked(typed: str, names: Iterable[Known], most: int) -> list[Known]:
    """Those that begin like this first, then those with a word that does, then those with it inside. The largest first in each."""
    typed = " ".join(typed.casefold().split())
    if not typed:
        return []
    found = []
    for k in names:
        name = k.name.casefold()
        if (at := name.find(typed)) >= 0:
            starts = any(not name[i - 1].isalnum() for i in _places(name, typed, at) if i)
            found.append((0 if at == 0 else 1 if starts else 2, -k.count, name, len(found), k))
    return [f[-1] for f in sorted(found, key=lambda f: f[:-1])[:most]]


def _places(name: str, typed: str, at: int):
    while at >= 0:
        yield at
        at = name.find(typed, at + 1)


def legal(stored: Any) -> list[list]:
    """What was searched for lately, as [words, where]. The file may be damaged, or from another version."""
    return [list(s) for s in stored if isinstance(s, (list, tuple)) and len(s) == 2 and isinstance(s[0], str) and s[0].strip()
            and type(s[1]) in (str, int)] if isinstance(stored, list) else []


def without(lately: list[list], words: str, where: str | int) -> list[list]:
    return [s for s in lately if (s[0].casefold(), s[1]) != (words.casefold(), where)]


class _Row(QStyledItemDelegate):
    def sizeHint(self, _option, _index) -> QSize:
        return QSize(0, SUGGEST_ROW)

    def paint(self, p: QPainter, option, index) -> None:
        t, r, what, box = theme(), option.rect, index.data(WHAT), self.parent()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if index.row() == box.currentRow():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.hover)
            p.drawRoundedRect(r, 5, 5)
        if isinstance(what, Known) and what.spec == FORGET:
            p.setPen(t.line)
            p.drawLine(r.left() + 10, r.top(), r.right() - 10, r.top())
        middle, right = r.center().y() + 1, r.right() - 10
        paint_icon(p, what.glyph if isinstance(what, Known) else "history", QRectF(r.left() + 10, middle - 8, 16, 16), t.muted)
        if not isinstance(what, Known):
            cross = box.cross(r)
            if box.on_cross == index.row():
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.line)
                p.drawRoundedRect(cross.adjusted(3, 4, -3, -4), 5, 5)
            paint_icon(p, "close", QRectF(cross.center().x() - 4.5, middle - 5, 10, 10), t.text if box.on_cross == index.row() else t.muted)
            right = cross.left() - 6
        if group := what.group if isinstance(what, Known) else box.said(what[1]):
            p.setFont(font(CAPTION))
            wide = min(QFontMetrics(p.font()).horizontalAdvance(group) + 2, r.width() * 2 // 5)
            place = QRect(right - wide, r.top(), wide, r.height())
            p.setPen(t.muted)
            p.drawText(place, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, p.fontMetrics().elidedText(group, Qt.TextElideMode.ElideRight, wide))
            right = place.left() - 12
        p.setFont(font())
        p.setPen(t.text)
        place = QRect(r.left() + 36, r.top(), right - r.left() - 36, r.height())
        p.drawText(place, Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight, place.width()))
        p.restore()


class Suggestions(QListWidget):
    """The keyboard stays in the field all the time. Nothing is chosen until the user goes down in the list."""
    again = Signal(str, object)                 # words, and where
    opened = Signal(object)                     # the spec of a Known
    emptied = Signal()                          # none of them are to be remembered any more
    dropped = Signal(str, object)               # words, and where: not to be remembered any more
    passed = Signal()                           # down, from the last row

    def __init__(self, field: QLineEdit, lately: Callable[[], list[list]], names: Callable[[], list[Known]], said: Callable[[Any], str]):
        super().__init__(field.window(), objectName="suggestions")
        self._field, self._lately, self._names, self._known = field, lately, names, []
        self.said, self.on_cross = said, -1       # said: where it was searched, in words
        self.setItemDelegate(_Row(self))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setViewportMargins(EDGE, EDGE, EDGE, EDGE)
        self.setAccessibleName(tr("Forslag"))
        self.viewport().setAutoFillBackground(False)
        self.hide()
        field.installEventFilter(self)
        field.textEdited.connect(lambda _t: self.offer())

    def offer(self, every: bool = False) -> None:
        """For what is in the field now. every: all that was searched for lately. Nothing to offer: no list."""
        if self._field.window().focusWidget() is not self._field:
            return self.hide()                  # such as when it is emptied with its button: the keys would not come here
        typed = "" if every else self._field.text().strip()
        if self.isHidden():
            self._known = self._names()         # they do not change while the user types
        words = typed.casefold()
        lately = [s for s in self._lately() if words in s[0].casefold() and words != s[0].casefold()]
        rows = [*(lately[:SUGGEST_LATELY] if typed else lately), *ranked(typed, self._known, SUGGEST_NAMES)]
        if lately:
            rows.append(Known(tr("Fjern alle tidligere søk"), "", "trash", FORGET))
        self.clear()
        self.on_cross = -1
        for what in rows:
            known = isinstance(what, Known)
            item = QListWidgetItem(what.name if known else what[0], self)
            item.setData(WHAT, what)
            item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, what.group if known else ", ".join(filter(None, (tr("Søkt etter før"), self.said(what[1])))))
        self.setCurrentRow(-1)
        if not rows:
            return self.hide()
        self.place()
        if self.isHidden():
            self.show()
            QApplication.instance().installEventFilter(self)    # a click anywhere else closes it
        self.raise_()

    def place(self) -> None:
        at = self._field.mapTo(self.window(), QPoint(0, self._field.height() + 4))
        self.setGeometry(at.x(), at.y(), self._field.width(), self.count() * SUGGEST_ROW + 2 * (EDGE + self.frameWidth()))

    def hideEvent(self, e) -> None:
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(e)

    def cross(self, row: QRect) -> QRect:
        return QRect(row.right() - CROSS, row.top(), CROSS, row.height())

    def choose(self, item: QListWidgetItem) -> None:
        what = item.data(WHAT)
        self.hide()
        if isinstance(what, Known) and what.spec == FORGET:
            return self.emptied.emit()
        self.opened.emit(what.spec) if isinstance(what, Known) else self.again.emit(*what)

    def drop(self, item: QListWidgetItem) -> None:
        self.dropped.emit(*item.data(WHAT))
        row = self.row(item)
        self.offer()
        while row >= 0 and (row >= self.count() or isinstance(self.item(row).data(WHAT), Known)):
            row -= 1                            # to another search, and never to what removes them all
        self.setCurrentRow(row)

    # ---- the mouse
    def _at(self, pos: QPoint) -> tuple[QListWidgetItem | None, bool]:
        item = self.itemAt(pos)
        return item, bool(item) and not isinstance(item.data(WHAT), Known) and self.cross(self.visualItemRect(item)).contains(pos)

    def mouseMoveEvent(self, e) -> None:
        item, cross = self._at(e.position().toPoint())
        self.on_cross = self.row(item) if cross else -1
        self.setCurrentItem(item) if item else self.setCurrentRow(-1)
        self.setToolTip(tr("Fjern fra søkene dine") if cross else "")
        self.viewport().update()

    def leaveEvent(self, _e) -> None:
        self.on_cross = -1
        self.setCurrentRow(-1)
        self.viewport().update()

    def mousePressEvent(self, e) -> None:
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        item, cross = self._at(e.position().toPoint())
        if item and e.button() == Qt.MouseButton.LeftButton:
            self.drop(item) if cross else self.choose(item)

    # ---- the field
    def eventFilter(self, w, e) -> bool:
        kind = e.type()
        if w is not self._field:
            if kind == QEvent.Type.MouseButtonPress and w.isWidgetType() and w not in (self, self.viewport()):
                self.hide()
            return False
        if kind == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton and self.isHidden():
            self.offer()
        elif kind in (QEvent.Type.FocusOut, QEvent.Type.Hide):
            self.hide()
        elif kind in (QEvent.Type.Resize, QEvent.Type.Move) and not self.isHidden():
            self.place()
        elif kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and not self.isHidden() and self._takes(e):
            if kind == QEvent.Type.KeyPress:
                self._press(e.key())
            e.accept()                          # not a shortcut for the window as well
            return True
        return False

    def _takes(self, e) -> bool:
        key, item = e.key(), self.currentItem()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not item:
            if e.type() == QEvent.Type.KeyPress:
                self.hide()                     # the field answers it: an ordinary search
            return False
        if e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        return key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter) or (
            key == Qt.Key.Key_Delete and item is not None and not isinstance(item.data(WHAT), Known))

    def _press(self, key: int) -> None:
        row = self.currentRow()
        if key == Qt.Key.Key_Escape:
            self.hide()
        elif key == Qt.Key.Key_Delete:
            self.drop(self.currentItem())
        elif key == Qt.Key.Key_Up:
            self.setCurrentRow(max(-1, row - 1))
        elif key == Qt.Key.Key_Down and row == self.count() - 1:
            self.hide()
            self.passed.emit()
        elif key == Qt.Key.Key_Down:
            self.setCurrentRow(row + 1)
        else:
            self.choose(self.currentItem())
