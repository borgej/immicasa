"""The row of cards over «Denne dagen»: one for each year, as the memories in Immich."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QScrollArea, QWidget

from core.config import CARD, CARD_GAP
from core.language import many, tr
from core.library import Asset, Section, View, is_month
from ui.theme import font, paint_icon, theme
from ui.tiles import Tiles

ROUND, SHADE = 8, 190                           # corners, and how dark it is behind the words


def cover(section: Section) -> Asset:
    """One with a star, or else the first. A video only when there is nothing else."""
    return min(section.assets, key=lambda a: (not a.is_image, not a.favorite))


class Card(QAbstractButton):
    reached = Signal()                          # with the keyboard

    def __init__(self, section: Section, years: int, thumbs, tiles: Tiles, parent):
        super().__init__(parent)
        self.section, self.cover, self._thumbs, self._tiles = section, cover(section), thumbs, tiles
        self.setText(many(years, "1 år siden", "{n} år siden"))
        self.setAccessibleName(section.title)
        self.setToolTip(tr("Vis som lysbilder"))
        self.setFixedSize(QSize(*CARD))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)    # after a click the arrow keys are still about the pictures below

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()                          # they are about this card now, not about the chosen pictures
            return True
        return super().event(e)

    def focusInEvent(self, e) -> None:
        super().focusInEvent(e)
        self.reached.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return None if e.isAutoRepeat() else self.click()
        super().keyPressEvent(e)

    def enterEvent(self, e) -> None:
        self.update()

    def leaveEvent(self, e) -> None:
        self.update()

    def paintEvent(self, _e) -> None:
        t, box, p = theme(), QRectF(self.rect()), QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(box, ROUND, ROUND)
        pm = self._thumbs.get(self.cover.cache_key)
        if pm is None:
            p.fillPath(path, t.placeholder)
        else:
            shape, w, h = box.width() / box.height(), float(pm.width()), float(pm.height())
            source = QRectF((w - h * shape) / 2, 0, h * shape, h) if w / h > shape else QRectF(0, (h - w / shape) / 3, w, w / shape)
            p.drawPixmap(box.topLeft(), self._tiles.get(pm, box.size().toSize(), source, ROUND, self.devicePixelRatioF()))
        dark = QLinearGradient(0, box.height() * .4, 0, box.height())
        dark.setColorAt(0, QColor(0, 0, 0, 0))
        dark.setColorAt(1, QColor(0, 0, 0, SHADE))
        p.fillPath(path, dark)
        p.setPen(QColor("white"))
        p.setFont(font(16, strong=True))
        p.drawText(box.adjusted(12, 0, -12, -10), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.text())
        if self.underMouse() or self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(t.accent if self.hasFocus() else QColor(255, 255, 255, 150), 2))
            p.drawRoundedRect(box.adjusted(1, 1, -1, -1), ROUND - 1, ROUND - 1)


class _Arrow(QAbstractButton):
    """Shown over the end of the row when there is more that way. With the keyboard, Tab goes through the cards."""

    def __init__(self, glyph: str, name: str, parent):
        super().__init__(parent)
        self._glyph = glyph
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(QColor(0, 0, 0, 210 if self.underMouse() else 160))
        p.drawEllipse(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5))
        paint_icon(p, self._glyph, QRectF(12, 12, 12, 12), QColor("white"))


class _Row(QScrollArea):
    def __init__(self, parent):
        super().__init__(parent, frameShape=QScrollArea.Shape.NoFrame)
        for bar in (self.setHorizontalScrollBarPolicy, self.setVerticalScrollBarPolicy):
            bar(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.viewport().setAutoFillBackground(False)

    def wheelEvent(self, e) -> None:
        aside = e.angleDelta().x()
        if abs(aside) > abs(e.angleDelta().y()):
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - aside)
            return e.accept()
        e.ignore()                              # up and down is for the pictures below


class Memories(QWidget):
    chosen = Signal(object)                     # Section
    reached = Signal()                          # a card has the keyboard, so it must be seen

    def __init__(self, thumbs, parent):
        super().__init__(parent)
        self._thumbs, self._tiles = thumbs, Tiles()
        self.cards: list[Card] = []
        self._day = ""
        self._row = _Row(self)
        self._left, self._right = _Arrow("left", tr("Forrige"), self), _Arrow("right", tr("Neste"), self)
        self._left.clicked.connect(lambda: self._turn(-1))
        self._right.clicked.connect(lambda: self._turn(1))
        bar = self._row.horizontalScrollBar()
        bar.valueChanged.connect(self._ends)
        bar.rangeChanged.connect(self._ends)
        thumbs.ready.connect(self._came)
        self.setFixedHeight(CARD[1])
        self.hide()

    def fill(self, view: View | None) -> None:
        """Earlier years with pictures from this day. Hidden when there are none, or when this is something else."""
        day, bar = view.memories if view else "", self._row.horizontalScrollBar()
        same, at = day and day == self._day, bar.value()
        held = next((c.section.bucket for c in self.cards if c.hasFocus()), None) if same else None
        self._day = day
        old = [(s, int(day[:4]) - int(s.bucket[:4])) for s in view.sections if s.assets and is_month(s.bucket)] if day else []
        inside = QWidget()
        inside.setAutoFillBackground(False)
        lay = QHBoxLayout(inside)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(CARD_GAP)
        self.cards = [Card(s, years, self._thumbs, self._tiles, inside) for s, years in old if years > 0]
        for card in self.cards:
            card.clicked.connect(lambda _on=False, s=card.section: self.chosen.emit(s))
            card.reached.connect(self.reached)
            lay.addWidget(card)
        inside.resize(inside.sizeHint())
        self._row.setWidget(inside)             # the one before is deleted
        inside.setAutoFillBackground(False)     # setWidget turns it on
        self.setVisible(bool(self.cards))
        bar.setValue(at if same else 0)
        for card in self.cards:
            if card.section.bucket == held:
                card.setFocus()

    def keys(self) -> list[tuple[str, str, str]]:
        """The small pictures it needs."""
        return [(c.cover.cache_key, "asset", c.cover.id) for c in self.cards]

    def seen(self) -> list[tuple[QRect, Asset]]:
        """Where the cards are in this widget, for the glass that lies over them."""
        return [(QRect(c.mapTo(self, QPoint(0, 0)), c.size()) & self.rect(), c.cover) for c in self.cards] if self.isVisible() else []

    def _came(self, key: str) -> None:
        for card in self.cards:
            if card.cover.cache_key == key:
                card.update()

    def _turn(self, way: int) -> None:
        bar, step = self._row.horizontalScrollBar(), CARD[0] + CARD_GAP
        whole = max(1, self.width() // step)
        bar.setValue((bar.value() + step // 2) // step * step + way * whole * step)

    def _ends(self, *_a) -> None:
        bar = self._row.horizontalScrollBar()
        self._left.setVisible(bar.value() > 0)
        self._right.setVisible(bar.value() < bar.maximum())

    def resizeEvent(self, _e) -> None:
        self._row.setGeometry(self.rect())
        y = (self.height() - self._left.height()) // 2
        self._left.move(8, y)
        self._right.move(self.width() - self._right.width() - 8, y)
        self._left.raise_()
        self._right.raise_()
        self._ends()
