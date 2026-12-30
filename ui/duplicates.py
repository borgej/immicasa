"""The page for going through duplicates quickly: the best picture is chosen, Enter clears what is on the screen."""

from __future__ import annotations

from bisect import bisect_left
from collections import deque
from contextlib import suppress
from pathlib import Path
from threading import Event

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QDialog, QHBoxLayout, QLabel, QProgressBar, QToolTip, QVBoxLayout,
                               QWidget)

from shiboken6 import isValid

from core import language
from core.language import many, tr, number
from core import config
from core.api import ReadOnlyError
from core.library import file_size
from core.duplicates import CHECK, SERIES, SURE, VIDEO, Copy, Group, make_group
from core.alike import Stopped
from core.problems import explain
from core.twins import InImmich, OnPC
from ui import glass, prefs, render
from ui.colour_bar import AtHand
from ui.dialogs import ask
from ui.glass import SHADOW, Glass, Over
from ui.glide import Glide
from ui.theme import BODY, CAPTION, Button, Choice, ShortLabel, font, paint_icon, theme
from ui.tiles import Tiles

CELL, PICTURE, TEXT, PAD, TOP = config.DUP_CELL, config.DUP_PICTURE, 64, 12, 34
KINDS = ((None, tr("Alle")), (SURE, tr("Sikre")), (CHECK, tr("Se over")), (VIDEO, tr("Video")), (SERIES, tr("Trolig ulike")))
KEYS = tr("Enter rydder, piltastene flytter, 1–9 velger, B beholder alle, og mellomrom sammenligner")


def moment(taken: str) -> str:
    if language.english:
        return f"{taken[:10]} {taken[11:19]}"
    return f"{taken[8:10]}.{taken[5:7]}.{taken[:4]} kl. {taken[11:19]}"


def small_print(thumbs, library, asset, cancel: Event) -> bytes | None:
    """What two pictures are compared by. None for one that cannot be drawn or reached now, which is only left out."""
    try:
        return None if cancel.is_set() else render.small_print(thumbs.fetch(library, asset.cache_key, "asset", asset.id))
    except Exception:
        return None


def badge(p: QPainter, at: QPointF, kept: bool) -> None:
    """In words as well as in colour."""
    t = theme()
    p.setFont(font(CAPTION, strong=True))
    text = tr("Behold") if kept else tr("Papirkurv")
    r = QRectF(at.x(), at.y(), p.fontMetrics().horizontalAdvance(text) + 30, 22)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(t.accent if kept else QColor(0, 0, 0, 170))
    p.drawRoundedRect(r, 5, 5)
    colour = t.on_accent if kept else QColor("white")
    paint_icon(p, "check" if kept else "trash", QRectF(r.x() + 6, r.y() + 5, 12, 12), colour)
    p.setPen(colour)
    p.drawText(r.adjusted(23, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)


class Wall(QAbstractScrollArea):
    changed = Signal()                          # what is on the screen, or what is chosen there
    compare = Signal(int)
    enter = Signal()

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs = thumbs
        self.groups: list[Group] = []
        self.message = ""
        self.current = 0
        self._cards: list[QRect] = []
        self._tops: list[int] = []
        self.pads = 0, 0                        # what lies over the list at the top and at the bottom
        self._tallest = 0
        self.drawn: set[str] = set()            # pictures that have been on the screen, all of them visible
        self._news = QTimer(self, singleShot=True, interval=0)
        self._news.timeout.connect(self.changed)
        self._over: tuple | None = None
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName(tr("Duplikater"))
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.glide = Glide(self)
        self._tiles, self._small = Tiles(), glass.Small()
        thumbs.ready.connect(self._ready)
        self._again = QTimer(self, interval=config.DUP_RETRY_MS)     # pictures the server could not give at once
        self._again.timeout.connect(self._fetch)
        self._soon = QTimer(self, singleShot=True, interval=config.DUP_SETTLE_MS)
        self._soon.timeout.connect(self._fetch)

    def set_pads(self, top: int, bottom: int) -> None:
        if self.pads != (top, bottom):
            y = self.verticalScrollBar().value() - self.pads[0]
            self.pads = top, bottom
            self._layout()
            self.verticalScrollBar().setValue(y + top if y + top > config.DUP_GAP else 0)

    def show_groups(self, groups: list[Group], message: str = "") -> None:
        self.groups, self.message = groups, message
        self.current = max(0, min(self.current, len(groups) - 1))
        self._layout()

    # ---- where everything is
    def _layout(self) -> None:
        room, gap = self.viewport().width() - 2 * config.MARGIN, config.DUP_GAP
        self._cards, x, y, tall = [], 0, self.pads[0] + config.DUP_GAP, 0
        for g in self.groups:
            across = max(1, min(len(g.copies), (room - PAD) // (CELL + PAD)))
            w = across * (CELL + PAD) + PAD
            h = TOP + -(-len(g.copies) // across) * (PICTURE + TEXT)
            if x and x + w > room:
                x, y, tall = 0, y + tall + gap, 0
            self._cards.append(QRect(config.MARGIN + x, y, w, h))
            x, tall = x + w + gap, max(tall, h)
        self._tops = [r.y() for r in self._cards]
        self._tallest = max((r.height() for r in self._cards), default=0)
        bar = self.verticalScrollBar()
        bar.setPageStep(max(1, self.viewport().height() - sum(self.pads)))
        bar.setSingleStep(60)
        bar.setRange(0, max(0, y + tall + gap + self.pads[1] - self.viewport().height()))
        self._fetch()
        self.viewport().update()

    def _near(self, top: int, bottom: int) -> list[int]:
        span = range(bisect_left(self._tops, top - self._tallest), bisect_left(self._tops, bottom))
        return [i for i in span if self._cards[i].bottom() > top]

    def _card(self, i: int) -> QRect:
        return self._cards[i].translated(0, -self.verticalScrollBar().value())

    def _cells(self, i: int):
        r, across = self._card(i), max(1, (self._cards[i].width() - PAD) // (CELL + PAD))
        for n, c in enumerate(self.groups[i].copies):
            yield c, QRect(r.x() + PAD + n % across * (CELL + PAD), r.y() + TOP + n // across * (PICTURE + TEXT),
                           CELL, PICTURE)

    def _link(self, i: int) -> QRect:
        r = self._card(i)
        return QRect(r.right() - 128, r.y() + 4, 92, 26)

    def _glass(self, i: int) -> QRect:
        r = self._card(i)
        return QRect(r.right() - 34, r.y() + 4, 26, 26)

    def _free(self) -> QRect:
        """What no bar lies over. A picture under one has not been seen."""
        return self.viewport().rect().adjusted(0, self.pads[0], 0, -self.pads[1])

    def _visible(self) -> tuple[list[int], int]:
        """The groups that can be seen in full; or else (-1 if none) one that is taller than the window."""
        free, y = self._free(), self.verticalScrollBar().value()
        near = self._near(y + free.top(), y + free.bottom() + 1)
        whole = [i for i in near if self._card(i).top() >= free.top() and self._card(i).bottom() <= free.bottom() + 1]
        return whole, -1 if whole else next((i for i in near if self._card(i).height() > free.height()), -1)

    def on_screen(self) -> list[Group]:
        """The groups that can be cleared: every picture in them has been seen."""
        whole, tall = self._visible()
        groups = [self.groups[i] for i in (whole or [tall] if tall >= 0 else whole)]
        return [g for g in groups if all(c.asset.id in self.drawn for c in g.copies)]

    def unseen(self) -> int | None:
        """Where to scroll to see the next part of a group that is taller than the window."""
        _whole, tall = self._visible()
        if tall < 0:
            return None
        for c, box in self._cells(tall):
            if c.asset.id not in self.drawn:
                return self.verticalScrollBar().value() + box.top() - TOP - self.pads[0]
        return None

    def _fetch(self) -> None:
        y, h = self.verticalScrollBar().value(), self.viewport().height()
        want = [(c.asset.cache_key, "asset", c.asset.id) for i in self._near(y, y + 2 * h) for c in self.groups[i].copies]
        if self.isVisible():
            self.thumbs.want(want)
        self.changed.emit()

    def _ready(self, _key: str) -> None:
        if self.isVisible():
            self.viewport().update()
            self.changed.emit()

    # ---- drawing
    def behind(self, area: QRect):
        """What lies under a bar, out of focus. area: on the screen."""
        r, t = QRect(self.viewport().mapFromGlobal(area.topLeft()), area.size()), theme()
        y = self.verticalScrollBar().value()

        def draw(p: QPainter) -> None:
            p.translate(-r.topLeft())
            for i in self._near(y + r.top(), y + r.bottom() + 1):
                p.fillRect(self._card(i), glass.calm(t.panel))
                for c, box in self._cells(i):
                    pm = self.thumbs.get(c.asset.cache_key)
                    if pm:
                        tiny = self._small.get(pm)
                        p.drawPixmap(QRectF(box), tiny, QRectF(tiny.rect()))
        return glass.out_of_focus(r.size(), draw)

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), t.canvas)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if not self.groups:
            p.setPen(t.muted)
            p.drawText(self._free().adjusted(40, 0, -40, 0),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        y = self.verticalScrollBar().value()
        before = len(self.drawn)
        for i in self._near(y, y + self.viewport().height()):
            self._paint_group(p, i)
        if len(self.drawn) != before:
            self._news.start()

    def _paint_group(self, p: QPainter, i: int) -> None:
        t, g, r = theme(), self.groups[i], self._card(i)
        p.setPen(QPen(t.accent, 2) if i == self.current and self.hasFocus() else QPen(t.line, 1))
        p.setBrush(t.panel)
        p.drawRoundedRect(QRectF(r).adjusted(.5, .5, -.5, -.5), 8, 8)
        link = self._link(i)
        p.setFont(font(CAPTION))
        p.setPen(t.muted)
        room = link.left() - r.x() - PAD - 6
        p.drawText(QRect(r.x() + PAD, r.y(), room, TOP), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(g.why, Qt.TextElideMode.ElideRight, room))
        for rect in (link, self._glass(i)):
            if self._over == ("rect", rect):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.hover)
                p.drawRoundedRect(rect, 5, 5)
        everyone = not g.trash
        p.setPen(t.accent)
        p.drawText(link, Qt.AlignmentFlag.AlignCenter,
                   tr("Behold beste") if everyone else tr("Behold begge") if len(g.copies) == 2 else tr("Behold alle"))
        paint_icon(p, "zoom_in", QRectF(self._glass(i)).adjusted(5, 5, -5, -5), t.text)
        for c, box in self._cells(i):
            if box.bottom() + TEXT > 0 and box.top() < self.viewport().height():
                self._paint_copy(p, g, c, box)

    def _paint_copy(self, p: QPainter, g: Group, c: Copy, box: QRect) -> None:
        t, kept, pm = theme(), c.asset.id in g.keep, self.thumbs.get(c.asset.cache_key)
        path = QPainterPath()
        path.addRoundedRect(QRectF(box), 5, 5)
        p.fillPath(path, t.placeholder)
        if pm:                                  # all of it: a different crop must be seen
            size = pm.size().scaled(box.size(), Qt.AspectRatioMode.KeepAspectRatio)
            at = QRect(box.x() + (box.width() - size.width()) // 2, box.y() + (box.height() - size.height()) // 2,
                       size.width(), size.height())
            p.setOpacity(1 if kept else .45)
            p.drawPixmap(at.topLeft(), self._tiles.get(pm, size, QRectF(pm.rect()), 0, self.devicePixelRatioF()))
            p.setOpacity(1)
            if self._free().contains(box) and not self.glide.moving:      # not what only rushes past
                self.drawn.add(c.asset.id)
        if kept or self._over == ("copy", c):
            p.setPen(QPen(t.accent if kept else t.muted, 3 if kept else 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        badge(p, QPointF(box.x() + 6, box.y() + 6), kept)
        best = max(x.width * x.height for x in g.copies)
        line = lambda n: QRect(box.x(), box.bottom() + 4 + n * 17, box.width(), 17)
        p.setPen(t.text if kept else t.muted)
        p.setFont(font(13, strong=c.width * c.height == best))
        p.drawText(line(0), Qt.AlignmentFlag.AlignVCenter, f"{c.width} × {c.height}, {file_size(c.size)}")
        p.setPen(t.muted)
        p.setFont(font(CAPTION))
        p.drawText(line(1), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(str(Path(Path(c.folder).name, c.name)), Qt.TextElideMode.ElideMiddle, box.width()))
        p.drawText(line(2), Qt.AlignmentFlag.AlignVCenter, moment(c.asset.taken))

    # ---- mouse and keys
    def _hit(self, pos):
        y = self.verticalScrollBar().value()
        for i in self._near(y, y + self.viewport().height()):
            if self._card(i).contains(pos):
                for rect, what in ((self._link(i), "all"), (self._glass(i), "compare")):
                    if rect.contains(pos):
                        return i, what, ("rect", rect)
                for c, box in self._cells(i):
                    if box.adjusted(0, 0, 0, TEXT - PAD).contains(pos):
                        return i, c, ("copy", c)
                return i, None, None
        return None, None, None

    def mousePressEvent(self, e) -> None:
        i, what, _over = self._hit(e.position().toPoint())
        if i is None or e.button() != Qt.MouseButton.LeftButton:
            return
        self.current, g = i, self.groups[i]
        if what == "all":
            g.keep_all()
        elif what == "compare":
            self.compare.emit(i)
        elif what is not None:
            several = e.modifiers() & Qt.KeyboardModifier.ControlModifier
            g.toggle(what.asset.id) if several else g.keep_only(what.asset.id)
        self.touched()

    def touched(self) -> None:
        self.viewport().update()
        self.changed.emit()

    def mouseMoveEvent(self, e) -> None:
        _i, what, over = self._hit(e.position().toPoint())
        if over != self._over:
            self._over = over
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
            tip = {"compare": tr("Sammenlign i stor visning (mellomrom)"), "all": tr("Behold alle, eller bare de beste (B)")}.get(
                what if isinstance(what, str) else "")
            if isinstance(what, Copy):
                tip = tr("{name}\nKlikk for å beholde bare dette. Ctrl+klikk for å beholde flere", name=str(Path(what.folder, what.name)))
            QToolTip.showText(e.globalPosition().toPoint(), tip or "", self.viewport())
            self.viewport().update()

    def leaveEvent(self, _e) -> None:
        self._over = None
        self.viewport().update()

    def _move(self, i: int) -> None:
        if not self.groups:
            return
        self.current = max(0, min(i, len(self.groups) - 1))
        r, bar = self._cards[self.current], self.verticalScrollBar()
        free = self._free()
        if r.top() < bar.value() + free.top() or r.height() > free.height():
            bar.setValue(r.top() - config.DUP_GAP - free.top())
        elif r.bottom() > bar.value() + free.bottom() + 1:
            bar.setValue(r.bottom() + config.DUP_GAP - free.bottom() - 1)
        self.viewport().update()

    def _row(self, step: int) -> int:
        """The group above or below the current one."""
        here = self._cards[self.current]
        rows = [i for i, r in enumerate(self._cards) if (r.y() - here.y()) * step > 0]
        if not rows:
            return self.current
        y = self._cards[rows[0] if step > 0 else rows[-1]].y()
        return min((i for i in rows if self._cards[i].y() == y), key=lambda i: abs(self._cards[i].x() - here.x()))

    def keyPressEvent(self, e) -> None:
        K, g = Qt.Key, self.groups[self.current] if self.groups else None
        if e.key() in (K.Key_Return, K.Key_Enter):
            if not e.isAutoRepeat() and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
                self.enter.emit()               # a key held down must not empty the library
            return
        if e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier or not g:
            return super().keyPressEvent(e)
        moves = {K.Key_Left: lambda: self.current - 1, K.Key_Right: lambda: self.current + 1,
                 K.Key_Up: lambda: self._row(-1), K.Key_Down: lambda: self._row(1),
                 K.Key_Home: lambda: 0, K.Key_End: lambda: len(self.groups) - 1}
        n = e.key() - K.Key_1
        if e.key() in moves:
            self._move(moves[e.key()]())
        elif 0 <= n < min(9, len(g.copies)):
            g.keep_only(g.copies[n].asset.id)
            self.touched()
        elif e.key() == K.Key_B:
            g.keep_all()
            self.touched()
        elif e.key() == K.Key_Space:
            self.compare.emit(self.current)
        else:
            super().keyPressEvent(e)

    def scrollContentsBy(self, _dx: int, _dy: int) -> None:
        if not self._soon.isActive():           # what is only passed by is not fetched for every step
            self._soon.start()
        self.changed.emit()
        self.viewport().update()

    def resizeEvent(self, _e) -> None:
        self._layout()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._again.start()
        self._layout()

    def hideEvent(self, e) -> None:
        self._again.stop()
        super().hideEvent(e)


class Compare(QDialog):
    """The pictures of one group, large and side by side. The arrows go to the next group."""

    def __init__(self, page: "DuplicatesPage", index: int):
        super().__init__(page.window())
        self.setWindowTitle(tr("Sammenlign"))
        self.resize(page.window().size() * 0.95)
        self.page, self.group, self.part = page, page.wall.groups[index], 0
        self.pictures: dict[str, QImage] = {}
        self.problems: dict[str, str] = {}
        self.setMouseTracking(True)
        self._load()

    @property
    def index(self) -> int:
        """Where the group is now, or -1: the list can change while this is open."""
        return next((i for i, g in enumerate(self.page.wall.groups) if g is self.group), -1)

    @property
    def copies(self) -> list[Copy]:
        """Those shown now. A few at a time: some groups have hundreds."""
        return self.group.copies[self.part * config.DUP_COMPARE:(self.part + 1) * config.DUP_COMPARE]

    def _load(self) -> None:
        self.pictures, self.problems, client = {}, {}, self.page.client
        for c in self.copies:
            ident = c.asset.id

            def done(image, ident=ident):
                if isValid(self):               # it may have been closed meanwhile
                    self.pictures[ident] = image
                    self.update()

            def failed(exc, ident=ident):
                if isValid(self):
                    self.problems[ident] = explain(exc)
                    self.update()
            self.page.tasks.run(lambda ident=ident: prefs.shown(render.decode(client.thumbnail(ident, "preview"))),
                                done, failed, quiet=True)
        self.update()

    def _boxes(self):
        copies = self.copies
        across = min(len(copies), 2 if len(copies) in (2, 4) else 3)
        down = -(-len(copies) // across)
        w, h = (self.width() - 16) / across, (self.height() - 52) / down
        for n, c in enumerate(copies):
            yield c, QRectF(16 + n % across * w, 16 + n // across * h, w - 16, h - 16)

    def paintEvent(self, _e) -> None:
        t, p, g = theme(), QPainter(self), self.group
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), t.canvas)
        for c, r in self._boxes():
            kept, area, image = c.asset.id in g.keep, r.adjusted(0, 0, 0, -44), self.pictures.get(c.asset.id)
            if image is not None:
                size = image.size().toSizeF().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
                at = QRectF(area.center().x() - size.width() / 2, area.center().y() - size.height() / 2,
                            size.width(), size.height())
                p.drawImage(at, image)
            else:
                at = area
                p.setPen(t.muted)
                p.drawText(area, Qt.AlignmentFlag.AlignCenter, self.problems.get(c.asset.id, tr("Laster …")))
            p.setPen(QPen(t.accent if kept else t.line, 4 if kept else 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(at)
            badge(p, at.topLeft() + QPointF(10, 10), kept)
            p.setPen(t.text)
            p.setFont(font(BODY, strong=True))
            words = QRectF(r.x(), r.bottom() - 40, r.width(), 20)
            p.drawText(words, Qt.AlignmentFlag.AlignCenter, f"{c.width} × {c.height}, {file_size(c.size)}")
            p.setPen(t.muted)
            p.setFont(font(CAPTION))
            p.drawText(words.translated(0, 20), Qt.AlignmentFlag.AlignCenter, p.fontMetrics().elidedText(
                f"{Path(c.folder, c.name)}, {moment(c.asset.taken)}", Qt.TextElideMode.ElideMiddle, int(r.width())))
        p.drawText(QRectF(0, self.height() - 32, self.width(), 24), Qt.AlignmentFlag.AlignCenter,
                   (tr("Viser {shown} av {total}. ", shown=len(self.copies), total=len(g.copies)) if len(g.copies) > config.DUP_COMPARE else "") +
                   tr("Klikk bildet du vil beholde, eller trykk tallet (1 er det første). B beholder alle, piltastene går videre, og Esc lukker"))

    def mousePressEvent(self, e) -> None:
        if self.index < 0:
            return self.reject()
        for c, r in self._boxes():
            if r.contains(e.position()):
                several = e.modifiers() & Qt.KeyboardModifier.ControlModifier
                self.group.toggle(c.asset.id) if several else self.group.keep_only(c.asset.id)
                self.page.wall.touched()
                self.update()

    def keyPressEvent(self, e) -> None:
        K, n, here = Qt.Key, e.key() - Qt.Key.Key_1, self.index
        if here < 0:
            return self.reject()
        step = {K.Key_Right: 1, K.Key_Left: -1}.get(e.key(), 0)
        if step:
            parts = -(-len(self.group.copies) // config.DUP_COMPARE)
            if 0 <= self.part + step < parts:
                self.part += step
                self._load()
            elif 0 <= here + step < len(self.page.wall.groups):
                self.group = self.page.wall.groups[here + step]
                self.part = 0
                self.page.wall._move(here + step)
                self._load()
        elif 0 <= n < len(self.copies) or e.key() == K.Key_B:
            self.group.keep_all() if e.key() == K.Key_B else self.group.keep_only(self.copies[n].asset.id)
            self.page.wall.touched()
            self.update()
        elif e.key() in (K.Key_Escape, K.Key_Space, K.Key_Return, K.Key_Enter):
            self.accept()


class DuplicatesPage(QWidget):
    notice = Signal(str)
    trashed = Signal(set)                       # ids of pictures now in the trash
    settled = Signal()                          # everything approved has been carried out
    searched = Signal(object, int, int)         # whose search, so many looked at, of so many

    def __init__(self, thumbs, tasks):
        super().__init__()
        self.setProperty("canvas", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.tasks, self.client, self.source, self._thumbs = tasks, None, None, thumbs
        self._cancel = Event()                  # the search on the PC
        self.searched.connect(self._tell)
        self.groups: list[Group] = []           # what is left to go through
        self._loaded = False
        self._turn = 0
        self._last: list[Group] = []            # cleared on screen, and still to be regretted
        self._outbox: deque[Group] = deque()
        self._sending = False
        self._done = self._total = 0
        self._then = None

        title = QLabel(tr("Duplikater"))
        title.setProperty("title", True)
        self.count = ShortLabel()
        self.count.setProperty("muted", True)
        self.count.setContentsMargins(0, 7, 0, 0)
        self.kind = Choice()
        for _kind, label in KINDS:
            self.kind.addItem(label)
        self.kind.setMinimumWidth(150)
        self.kind.setAccessibleName(tr("Vis"))
        self.kind.currentIndexChanged.connect(lambda _i: self._arrange(top=True))
        self.b_all = Button("check", tr("R&ydd alle …"), tr("Behold det beste i alle gruppene i listen"), self.clear_all, "plain")
        self.b_fetch = Button("reset", tip=tr("Hent listen på nytt"), slot=self.fetch)
        head = QHBoxLayout()
        head.setContentsMargins(*(SHADOW + n for n in (20, 5, 8, 5)))      # the last one is a bare icon with air of its own
        head.addStrut(config.HEAD)
        head.setSpacing(10)
        for w in (title, self.count):
            head.addWidget(w)
        head.addStretch()
        for w in (self.kind, self.b_all, self.b_fetch):
            head.addWidget(w)
        self.wall = Wall(thumbs)
        self.wall.changed.connect(self._refresh)
        self.wall.compare.connect(self._compare)
        self.wall.enter.connect(self.clear_screen)
        self._offered: set[int] = set()         # the groups the button is about
        self.status = ShortLabel()
        self.status.setProperty("muted", True)
        self.bar = QProgressBar(textVisible=False)
        self.bar.setFixedSize(160, 4)
        self.bar.setAccessibleName(tr("Fremdrift"))
        self.b_stop = Button("stop", tr("St&opp"), tr("Resten blir stående i listen"), self.stop, "plain")
        self.b_undo = Button("undo", tr("An&gre"), tr("Hent tilbake det siste du ryddet (Ctrl+Z)"), self.undo, "plain")
        self.b_clear = Button("check", tr("&Rydd"), tr("Behold de merkede og flytt resten til papirkurven (Enter)"), self.clear_screen,
                              "primary")
        foot = QHBoxLayout()
        foot.setContentsMargins(*(SHADOW + n for n in (20, 8, 10, 8)))
        foot.setSpacing(10)
        foot.addWidget(self.status)
        foot.addWidget(self.bar)
        foot.addWidget(self.b_stop)
        foot.addWidget(self.b_undo)
        foot.addStretch()
        foot.addWidget(self.b_clear)
        self.foot, self.head_glass = Glass(self, self.wall.behind), Glass(self, self.wall.behind)
        self.foot.setLayout(foot)
        self.head_glass.setLayout(head)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.wall, 1)
        self.over = Over(self, self.wall, self.head_glass, self.foot)
        self._regret = QTimer(self, singleShot=True, interval=config.DUP_REGRET_MS)
        self._regret.timeout.connect(self._commit)
        self._look = QTimer(self, singleShot=True, interval=config.DUP_LOOK_MS)     # nothing is cleared unseen
        self._look.timeout.connect(self._refresh)
        self._refresh()

    # ---- the list
    def set_client(self, client) -> None:
        """Another server: nothing here belongs to it."""
        self._turn += 1
        self._regret.stop()
        self._outbox.clear()
        self.wall.drawn.clear()
        self._last, self.groups, self._loaded, self.client, self._then = [], [], False, client, None
        self.give_up()
        at_hand = AtHand(client) if client and client.is_local else None
        self.source = client and (OnPC(client, lambda a, cancel: small_print(self._thumbs, at_hand, a, cancel)) if at_hand else InImmich(client))
        self._done = self._total = 0
        self._arrange(top=True)

    def give_up(self) -> None:
        """Nobody waits for the search any more."""
        self._cancel.set()
        self._cancel = Event()

    def _tell(self, cancel: Event, n: int, whole: int) -> None:
        if cancel is self._cancel and not self.groups:
            self.wall.show_groups([], tr("Leter etter duplikater … {n} av {whole}", n=number(n), whole=number(whole)))

    def open(self) -> None:
        self.wall.setFocus()
        if not self._loaded:
            self.fetch()

    def fetch(self) -> None:
        if not self.client or self.working:
            return
        self._turn += 1
        self.give_up()
        turn, source, cancel, self._loaded, self.groups = self._turn, self.source, self._cancel, True, []
        self._arrange(source.waiting, top=True)

        def tell(n: int, whole: int) -> None:
            with suppress(RuntimeError):        # the window closed meanwhile
                self.searched.emit(cancel, n, whole)
        self.b_fetch.setEnabled(False)

        def done(groups):
            if turn == self._turn:
                self.groups = groups
                self._arrange(top=True)

        def failed(exc):
            if turn == self._turn and not isinstance(exc, Stopped):
                self._loaded = False
                self._arrange(tr("Kunne ikke hente duplikatene: {why}", why=explain(exc)))
        self.tasks.run(lambda: source.find(tell, cancel), done, failed)

    def _arrange(self, message: str = "", top: bool = False) -> None:
        kind = KINDS[self.kind.currentIndex()][0]
        for i, (k, label) in enumerate(KINDS):
            self.kind.setItemText(i, f"{label} ({number(sum(k in (None, g.kind) for g in self.groups))})")
        shown = [g for g in self.groups if kind in (None, g.kind)]
        if top:
            self.wall.current = 0
        self.wall.show_groups(shown, message or (tr("Ingen duplikater igjen her.") if self._loaded else ""))
        if top:
            self.wall.verticalScrollBar().setValue(0)
        extra = [c for g in shown for c in g.trash]
        free = tr(", kan frigjøre {size}", size=file_size(sum(c.size for c in extra))) if extra else ""
        self.count.setText(many(len(shown), "1 gruppe", "{n} grupper") + free if shown else "")
        self._refresh()

    def _refresh(self) -> None:
        self.head_glass.refresh()                 # the glass shows what is behind it
        self.foot.refresh()
        now = self.wall.on_screen()
        if {id(g) for g in now} - self._offered:        # something new: give the eye time before Enter counts
            self._look.start()
        self._offered = {id(g) for g in now}
        extra = sum(len(g.trash) for g in now)
        self.b_clear.setText((many(len(now), "&Rydd 1 gruppe", "&Rydd {n} grupper") +
                              (many(extra, ", fjern 1 fil", ", fjern {n} filer") if extra else "")) if now else tr("&Rydd"))
        self.b_clear.setEnabled(bool(now) and not self._look.isActive())
        mixed = any(g.trash and len(g.keep) > 1 for g in now)
        self.b_all.setEnabled(bool(self.wall.groups))
        self.b_fetch.setEnabled(bool(self.client) and not self.working)
        self.b_undo.setVisible(bool(self._last))
        sending = self._total > 0
        self.bar.setVisible(sending)
        self.bar.setMaximum(self._total)
        self.bar.setValue(self._done)
        self.b_stop.setVisible(bool(self._outbox))
        self.status.setText(tr("Rydder {done} av {total}", done=number(self._done), total=number(self._total)) if sending else
                            many(len(self._last), "Ryddet 1 gruppe", "Ryddet {n} grupper") if self._last else
                            tr("Hele gruppen må ses før den kan ryddes. Enter ruller videre") if self.wall.unseen() is not None else
                            tr("Der flere beholdes, følger ikke album og stjerne med fra de som fjernes") if mixed else
                            KEYS if self.wall.groups else "")

    @property
    def part(self) -> float | None:
        """Of the groups that are being cleared, from 0 to 1."""
        return self._done / self._total if self._total else None

    def _compare(self, index: int) -> None:
        dialog = Compare(self, index)
        dialog.exec()
        dialog.deleteLater()
        self._arrange()

    def forget(self, ids: set[str]) -> None:
        """Pictures that went to the trash elsewhere in the app."""
        groups = []
        for g in self.groups:
            left = [c for c in g.copies if c.asset.id not in ids]
            if len(left) == len(g.copies):
                groups.append(g)
            elif len(left) > 1:
                groups.append(make_group(g.id, left, g.order))
        if groups != self.groups:
            self.groups = groups
            self._arrange()

    # ---- clearing
    @property
    def working(self) -> bool:
        return bool(self._last or self._outbox or self._sending)

    def _may(self) -> bool:
        if self.client and not self.client.read_only:
            return True
        self.notice.emit(tr("Skrivebeskyttet: klikk på hengelåsen for å rydde duplikater."))
        return False

    def _take(self, groups: list[Group]) -> None:
        gone = set(map(id, groups))
        self.groups = [g for g in self.groups if id(g) not in gone]
        self._arrange()

    def _put_back(self, groups: list[Group]) -> None:
        self.groups = sorted([*self.groups, *groups], key=lambda g: g.order)
        self._arrange()

    def clear_screen(self) -> None:
        if self._then:
            return                              # the window is closing
        self._refresh()
        groups, unseen = self.wall.on_screen(), self.wall.unseen()
        if unseen is not None:
            return self.wall.verticalScrollBar().setValue(unseen)
        if not groups or self._look.isActive() or not self._may():
            return
        self._commit()                          # the one before can no longer be regretted
        self._last = groups
        self._regret.start()
        self._take(groups)
        self.wall.setFocus()

    def clear_all(self) -> None:
        groups, turn = list(self.wall.groups), self._turn
        if self._then or not groups or not self._may():
            return
        extra, unsure = sum(len(g.trash) for g in groups), sum(g.kind != SURE and bool(g.trash) for g in groups)
        text = (self.source.to_trash(extra) + " " +
                tr("Bildene som er merket «Behold», blir igjen. Beholdes ett i gruppen, får det med seg album, stjerne og etiketter fra de andre.")
                if extra else tr("Ingen filer fjernes. Gruppene regnes ikke lenger som duplikater."))
        if unsure:
            text += " " + many(unsure, "1 gruppe er ikke et sikkert treff.", "{n} grupper er ikke sikre treff.")
            text += " " + tr("Der kan det være ulike bilder, for eksempel bilder tatt rett etter hverandre.")
        if ask(self, many(len(groups), "Rydde 1 gruppe?", "Rydde {n} grupper?"), text, tr("Rydd alle"), glyph="trash") and turn == self._turn:
            self._commit()
            self._outbox.extend(groups)
            self._total += len(groups)
            self._take(groups)
            self._send()

    def undo(self) -> None:
        """Nothing has been sent yet."""
        self._regret.stop()
        groups, self._last = self._last, []
        if groups:
            self._put_back(groups)

    def stop(self) -> None:
        groups = list(self._outbox)
        self._outbox.clear()
        self._total -= len(groups)
        self._put_back(groups)

    def _commit(self) -> None:
        self._regret.stop()
        self._outbox.extend(self._last)
        self._total += len(self._last)
        self._last = []
        self._send()

    def busy(self, then) -> bool:
        """True while something approved is not carried out yet; `then` is called when it is."""
        self._commit()
        self._then = then if self.working else None
        return self.working

    def _send(self) -> None:
        if self._sending or not self._outbox:
            return self._refresh()
        batch = [self._outbox.popleft() for _ in range(min(self.source.batch, len(self._outbox)))]
        source, turn, self._sending = self.source, self._turn, True

        def done(result):
            self._sending = False
            if turn != self._turn:
                return self._left_over()
            (cleared, changed, gone), refused = result
            missing = len(batch) - len(cleared) - len(refused) - len(changed)
            self._done += len(batch)
            self.trashed.emit(gone)
            words = source.said(len(refused), len(changed), missing)
            if refused or changed:
                self._then = None
                self._put_back(refused + changed)
            if words:
                self.notice.emit(" ".join(words))
            self._next()

        def failed(exc):
            self._sending = False
            if turn != self._turn:
                return self._left_over()
            back = [*batch, *self._outbox]
            self._outbox.clear()
            self._then = None
            self._put_back(back)
            self.notice.emit(tr("Skrivebeskyttet: resten ble ikke ryddet.") if isinstance(exc, ReadOnlyError) else
                             tr("Ikke ryddet: {why}", why=explain(exc)))
            self._next()
        self.tasks.run(lambda: source.settle(batch), done, failed)
        self._refresh()

    def _left_over(self) -> None:
        """An answer from the server before. The page may have waited for it."""
        self._send()
        if self.isVisible() and not self._loaded:
            self.fetch()

    def _next(self) -> None:
        if self._outbox:
            return self._send()
        self._done = self._total = 0
        self._refresh()
        if not self.working:
            self.settled.emit()
            then, self._then = self._then, None
            if then:
                then()

    def keyPressEvent(self, e) -> None:
        button = self.focusWidget()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):    # only the list itself clears on Enter
            if isinstance(button, QAbstractButton) and not e.isAutoRepeat():
                button.click()
        elif e.key() == Qt.Key.Key_Z and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.undo()
        else:
            super().keyPressEvent(e)
