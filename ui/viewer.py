"""One picture at a time: film strip on top, to the right the tools and below them the facts and people."""

from __future__ import annotations

import math
import os
import threading
from contextlib import suppress
from dataclasses import replace

from PySide6.QtCore import QBuffer, QByteArray, QMargins, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QFontDatabase, QImage, QKeySequence, QLinearGradient, QMovie, QPainter, QPainterPath, QPen, QPixmap, QTextCursor
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QApplication, QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from shiboken6 import isValid

from core.language import decimal, tr
from core.config import (REPLACED, CRISP_FROM, VIDEO_ZOOM, ZOOM_STEPS, ZOOM_WIDTH, STEP_TIGHT, AREA_LEAST, BAR_LEAST, BAR_ROOM, BOTH_ROOM, BUTTON_ZOOM, CAPTION_LINES, CROP_GRIP, CROP_LEAST, DETAIL_WAIT_MS, FACE_LEAST, FACTS_LEAST, GLASS_REST_MS,
                         MAX_ZOOM, GREY_DARK, GREY_REACH, MEND_LEAST, MEND_MOST, MEND_SIZE, DRAW_LEAST, DRAW_MOST, DRAW_SHORT, DRAW_SIZE, DRAW_STEP, SHAPES_KEPT, SPLIT_GAP, MOVING, MOVING_MOST, REDRAW_MS, SAME_SHAPE, SEEK_LEAST, SEEK_STEP_MS, SIDE, STEP_ICON, STEP_WIDTH, STRAIGHTEN, TEXT_FAINT, TEXT_FONTS, TEXT_LEAST, TEXT_MOST, TEXT_PLACE, TEXT_SIZE, TILES_MS, TOOLS_LEAST, TOOLS_ROOM, VIDEO_ROOM, WHEEL_ZOOM)
from core.api import ImmichError
from core.edits import FULL, Edits, Mend, Sheet, Stroke, Text, original_size
from core.library import Asset
from core.people import find, key
from core.problems import explain
from core.tone import Tone, as_setup
from ui import glass, mend, prefs, render
from ui.ahead import Ahead
from ui.fullscreen import FullScreen
from ui.exif_dialog import ExifDialog
from ui.glass import EDGE, Menu, Message, Under
from ui.topbar import TopBar
from ui.volume import Volume
from ui.dialogs import PersonDialog, SetupDialog, ShapeDialog, ask, ask_save
from ui.drawing import corners, drawn
from ui.effects import EFFECTS, FRAMED, SPOTTED, TINTED, with_effect
from ui.glide import Glide
from ui.letters import laid, lettered
from ui.screen import LIVE, Screen
from ui.sheet import laid_on, opening, seen_opening
from ui.overview import Overview
from ui.info import Facts, Histogram, LOCKED, People, describe, face_box, length
from ui.tasks import Tasks
from ui.theme import CAPTION, Button, Check, Choice, Slider, dark, font, icon, theme, signed


class Fade(QWidget):
    """A thin veil over the bottom of a panel that scrolls: what lies below the edge melts away instead of
    being cut in a thin strip. Only shown when there is more below, and never takes the mouse."""

    VEIL = 22

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        c = theme().panel
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), 0))
        g.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 250))
        p.fillRect(self.rect(), g)


class Block(QScrollArea):
    """As tall as there is room for. When that is too little for what is in it, it scrolls."""

    def __init__(self):
        super().__init__(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
        self._fade = Fade(self)
        self._fade.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._settle)
        bar.rangeChanged.connect(self._settle)

    def _settle(self) -> None:
        """The veil lies where the picture stops, and only when the picture goes on."""
        bar = self.verticalScrollBar()
        more = bar.maximum() > 0 and bar.value() < bar.maximum()
        vp = self.viewport()
        self._fade.setVisible(more and vp.height() > 0)
        self._fade.setGeometry(0, vp.height() - Fade.VEIL, vp.width(), Fade.VEIL)
        self._fade.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._settle()

    def sizeHint(self) -> QSize:
        size = self.widget().sizeHint() if self.widget() else super().sizeHint()
        return QSize(size.width(), self.minimumHeight())

    def event(self, e) -> bool:
        if e.type() == e.Type.LayoutRequest:            # another tab, or a button that came or went
            self.updateGeometry()
        return super().event(e)


class Lines(QPlainTextEdit):
    """What is to be written on the picture. The keys stay here, or an arrow would go on to the next picture."""

    def __init__(self):
        super().__init__(undoRedoEnabled=False, tabChangesFocus=True)      # the panel undoes it

    def keyPressEvent(self, e) -> None:
        S = QKeySequence.StandardKey
        if e.key() == Qt.Key.Key_Escape or e.matches(S.Undo) or e.matches(S.Redo):
            return e.ignore()
        super().keyPressEvent(e)
        e.accept()


class Caption(QPlainTextEdit):
    """As tall as what is written. Enter stores it, and Shift+Enter starts a new line."""
    editingFinished = Signal()

    def __init__(self):
        super().__init__(placeholderText=tr("Skriv en bildetekst"), tabChangesFocus=True)
        self.setAccessibleName(tr("Bildetekst"))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.viewport().setAcceptDrops(False)   # files are for the window
        self._begun = False                     # something was typed since it was sent
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self._fit())
        self._fit()

    def _fit(self) -> None:
        lines = max(1, min(CAPTION_LINES, round(self.document().size().height())))      # this one counts lines, not pixels
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + 20)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if lines < CAPTION_LINES else Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def sizeHint(self) -> QSize:
        return QSize(120, self.minimumHeight())  # as wide as the panel, which must not be wider for this

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)

    def isModified(self) -> bool:
        return self.document().isModified()

    def setModified(self, on: bool) -> None:
        self.document().setModified(on)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._begun = False
            return self.editingFinished.emit()
        if e.key() == Qt.Key.Key_Escape or Qt.Key.Key_F1 <= e.key() <= Qt.Key.Key_F35:
            return e.ignore()
        super().keyPressEvent(e)
        self._begun |= self.isModified()
        e.accept()                              # an arrow at the end must not go on to the next picture

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        if e.reason() != Qt.FocusReason.PopupFocusReason and self._begun:      # not again when it was refused, before more is typed
            self._begun = False
            self.editingFinished.emit()

    def insertFromMimeData(self, source) -> None:
        super().insertFromMimeData(source)
        self._begun = True                      # pasted, also from the menu


class Pen(QWidget):
    """Around the tools for text. A letter typed after a choice of font must not become a command to the window."""

    def keyPressEvent(self, e) -> None:
        S = QKeySequence.StandardKey
        e.setAccepted(e.key() != Qt.Key.Key_Escape and not e.matches(S.Undo) and not e.matches(S.Redo))


class Filmstrip(QWidget):
    picked = Signal(int)            # steps from the current picture
    resized = Signal()
    SIZE, GAP = 56, 6

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs = thumbs
        self.items: list[tuple[int, Asset | None]] = []
        self.setFixedHeight(self.SIZE + 12)
        thumbs.ready.connect(lambda _k: self.update())

    def reach(self) -> int:
        return max(0, self.width() // (self.SIZE + self.GAP) // 2)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.resized.emit()

    def _rect(self, n: int) -> QRect:
        return QRect(self.width() // 2 - self.SIZE // 2 + n * (self.SIZE + self.GAP), 6, self.SIZE, self.SIZE)

    def show_items(self, items: list[tuple[int, Asset | None]]) -> None:
        self.items = items
        self.thumbs.want([(a.cache_key, "asset", a.id) for _n, a in items if a])
        self.update()

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for n, a in self.items:
            r, pm = self._rect(n), self.thumbs.get(a.cache_key) if a else None
            if pm is None:
                p.fillRect(r, t.placeholder)
            else:
                side = min(pm.width(), pm.height())
                p.drawPixmap(r, pm, QRect((pm.width() - side) // 2, (pm.height() - side) // 2, side, side))
            if n == 0:
                p.setPen(QPen(t.accent, 3))
                p.drawRect(r.adjusted(-1, -1, 1, 1))

    def mousePressEvent(self, e) -> None:
        for n, _a in self.items:
            if n and self._rect(n).contains(e.position().toPoint()):
                return self.picked.emit(n)


class Canvas(QWidget):
    drew_all = Signal()                         # the button was let go
    drew = Signal(QPointF, bool)                # a place in the picture; whether the line begins there
    """Draws the picture fitted or zoomed, and the crop frame while cropping."""
    stepped = Signal(int)
    cropped = Signal()
    zoomed = Signal()
    fitted = Signal()                           # another picture, or a better one of the same
    full_wanted = Signal()
    pointed = Signal(QPointF)                   # a click where the effect is to be, in fractions
    taken = Signal(int, QPointF)                # one of the texts was pressed, there in the picture in fractions
    moved = Signal(QPointF)                     # and dragged to here
    marked = Signal(QRectF)                     # a frame drawn around a face, in fractions
    coloured = Signal()                         # what the glass around it shows has changed
    over = Signal(object)                       # where in the picture the mouse is, in fractions, or None

    def __init__(self):
        super().__init__()
        self.image: QImage | None = None
        self.message = ""
        self.dark = False                       # in full screen
        self.zoomed_to: float | None = None     # None: the size chosen in the settings
        self.whole: tuple[int, int] | None = None       # the size of the picture file; what is shown may be smaller
        self.offset = QPointF()
        self.crop: QRectF | None = None         # fractions, while the crop tool is on
        self.shape: float | None = None         # width / height the crop frame must keep
        self.before: QImage | None = None       # shown beside it, in the same place and size
        self.brush = 0.0                        # how large the ring around the mouse is, as a part of the longest side
        self._mouse = QPointF()
        self.pointing = False                   # a click says where the effect is
        self.marking = False                    # drawing a frame around a face
        self.mark: QRectF | None = None
        self.edged = False                      # it may end in the same colour as what is around it
        self.drawing = False                    # a drag draws on the picture
        self.texts: list[QRectF] = []           # where they are, in fractions, while they can be dragged
        self.text_on = -1                       # the one that is written in
        self.focus_box: QRectF | None = None    # the face pointed at, here or in the panel
        self.focus_name = ""                    # written below it
        self._drag = None
        self.detail: QImage | None = None       # the same picture in full size, drawn when zoomed in
        self._area: QRectF | None = None        # the frame being dragged to zoom to, on the screen
        self._inset = QMargins()                # covered by the bars; the picture may pass under them when it is large
        self._spread = False                    # it did, the last time it was drawn
        self._tiny: tuple[int, QPixmap] | None = None
        self._calm = QTimer(self, singleShot=True, interval=GLASS_REST_MS)      # not for every step of a slider
        self._calm.timeout.connect(self.coloured)
        self.setMouseTracking(True)
        self.overview = Overview(self)

    def set_inset(self, inset: QMargins) -> None:
        if inset != self._inset:
            self._inset = inset
            self._held()
            self.update()
            self.overview.follow()
            self.zoomed.emit()

    def free(self) -> QRectF:
        """What no bar lies over, and where the picture is. The one from before has as much room beside it, or above it."""
        room = QRectF(self.rect().marginsRemoved(self._inset))
        away = self._away()
        return room.adjusted(away.x(), away.y(), 0, 0)

    def _away(self) -> QPointF:
        """From the picture as it was to the picture as it is."""
        if self.before is None or self.image is None or self.image.isNull():
            return QPointF()
        room = QRectF(self.rect().marginsRemoved(self._inset))
        beside, below = QPointF((room.width() + SPLIT_GAP) / 2, 0), QPointF(0, (room.height() + SPLIT_GAP) / 2)
        size, keep = self.image.size().toSizeF(), Qt.AspectRatioMode.KeepAspectRatio
        one, other = (size.scaled(QSizeF(room.width() - d.x(), room.height() - d.y()), keep).width() for d in (beside, below))
        return beside if one >= other else below

    def _here(self, pos: QPointF) -> QPointF:
        """The same place in the picture as it is, when the mouse is over the one from before."""
        away, edge = self._away(), self.free().topLeft()
        over = away.x() and pos.x() < edge.x() - SPLIT_GAP / 2 or away.y() and pos.y() < edge.y() - SPLIT_GAP / 2
        return pos + away if over else pos

    def set_before(self, image: QImage | None) -> None:
        if (image is None) != (self.before is None):
            self.before = image
            self._held()
            self.zoomed.emit()
        self.before = image
        self.update()
        self.overview.follow()

    def _draw(self) -> None:
        """Only where the picture is: everything that lies over the rest would have to be drawn again too."""
        spread = self.before is not None or self.image is not None and not self.free().contains(self.target())
        self.update() if spread or self._spread else self.update(self.free().toAlignedRect())
        self.overview.follow()

    def behind(self, area: QRect) -> QPixmap:
        """What lies under a bar, out of focus, in the light from the picture. area: on the screen."""
        r = QRectF(QPointF(self.mapFromGlobal(area.topLeft())), area.size().toSizeF())

        def draw(p: QPainter) -> None:
            if self.image is None or self.image.isNull():
                return
            key = self.image.cacheKey(), dark()
            if self._tiny is None or self._tiny[0] != key:
                small = self.image.scaled(glass.TINY, glass.TINY, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
                self._tiny = key, QPixmap.fromImage(glass.calmed(small)), glass.glow(small)
            p.translate(-r.topLeft())
            _key, tiny, light = self._tiny
            p.drawPixmap(QRectF(self.rect()), light, QRectF(light.rect()))
            p.drawPixmap(self.target(), tiny, QRectF(tiny.rect()))
        return glass.out_of_focus(area.size(), draw)

    @property
    def home(self) -> float:
        """The size a picture is opened in. 1 is all of it, as large as the window allows."""
        if self.image is None or self.crop is not None or prefs.fit == "whole" or self.image.isNull():
            return 1.0
        area = self.free().size()
        size = QSizeF(self.image.size()).scaled(area, Qt.AspectRatioMode.KeepAspectRatio)
        if size.isEmpty():
            return 1.0
        if prefs.fit in ("own", "actual"):
            if not self.whole:
                return 1.0
            return min(1.0 if prefs.fit == "own" else MAX_ZOOM, self.real)
        across, down = area.width() / size.width(), area.height() / size.height()
        return min(MAX_ZOOM, {"width": across, "height": down}.get(prefs.fit, max(across, down)))

    @property
    def real(self) -> float:
        """The size where each point in the picture is one on the screen. 0: not known."""
        if self.image is None or self.image.isNull() or not self.whole:
            return 0.0
        size = QSizeF(self.image.size()).scaled(self.free().size(), Qt.AspectRatioMode.KeepAspectRatio)
        return 0.0 if size.isEmpty() else max(self.whole) / self.devicePixelRatioF() / max(size.width(), size.height())

    def show_scale(self, scale: float) -> None:
        self.zoomed_to = None if scale == self.home else min(MAX_ZOOM, scale)
        self.offset = QPointF()
        self.over.emit(None)
        self._draw()
        self.zoomed.emit()

    @property
    def scale(self) -> float:
        return self.home if self.zoomed_to is None else self.zoomed_to

    def set_marking(self, on: bool) -> None:
        self.marking, self.mark, self._drag = on, None, None
        self.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)
        self._draw()

    def set_focus_box(self, box: QRectF | None, name: str = "") -> None:
        if (box, name) != (self.focus_box, self.focus_name):
            self.focus_box, self.focus_name = box, name
            self._draw()

    def _tell_over(self, pos: QPointF) -> None:
        at, on_map = self._here(pos), self.overview.isVisible() and self.overview.geometry().contains(pos.toPoint())
        self.over.emit(self._fraction(at) if self.target().contains(at) and not on_map else None)

    def leaveEvent(self, e) -> None:
        self.over.emit(None)
        super().leaveEvent(e)

    def _fraction(self, pos: QPointF) -> QPointF:
        t = self.target()
        return QPointF(min(1.0, max(0.0, (pos.x() - t.x()) / t.width())),
                       min(1.0, max(0.0, (pos.y() - t.y()) / t.height())))

    def _text_under(self, pos: QPointF) -> int:
        """The uppermost one, or -1."""
        at, t = self._here(pos), self.target()
        if t.isEmpty():
            return -1
        at = QPointF((at.x() - t.x()) / t.width(), (at.y() - t.y()) / t.height())
        return next((n for n in reversed(range(len(self.texts))) if self.texts[n].contains(at)), -1)

    def _held(self) -> None:
        """A picture as large as in the settings goes no further than to its edge. Zoomed in, its edge goes to the middle."""
        if self.image is not None:
            t, room = self.target(), self.free()
            wide, high = (0, 0) if self.zoomed_to else (room.width(), room.height())
            x, y = max(0.0, (t.width() - wide) / 2), max(0.0, (t.height() - high) / 2)
            self.offset = QPointF(min(x, max(-x, self.offset.x())), min(y, max(-y, self.offset.y())))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._held()
        self.overview.follow()
        self.zoomed.emit()

    def look_at(self, place: QPointF) -> None:
        """A place in the picture, in fractions, comes to the middle."""
        t, room = self.target(), self.free()
        x, y = (max(0.0, (a - b) / 2) for a, b in ((t.width(), room.width()), (t.height(), room.height())))     # no further than to its edge
        self.offset = QPointF(min(x, max(-x, (.5 - place.x()) * t.width())), min(y, max(-y, (.5 - place.y()) * t.height())))
        self._draw()

    def set_image(self, image: QImage | None, keep_zoom: bool = False) -> None:
        self.image, self.detail = image, None
        self._calm.start()
        if image is None:
            self._let_go()
        if not keep_zoom:
            self.zoomed_to, self.offset = None, QPointF()
        self._draw()
        self.fitted.emit()

    def target(self) -> QRectF:
        if self.image is None:                  # it has not come yet
            return QRectF()
        pad = 14 if self.crop is not None else 0
        area = self.free().adjusted(pad, pad, -pad, -pad)
        size = self.image.size().toSizeF().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio) * self.scale
        c = area.center() + self.offset
        return QRectF(c.x() - size.width() / 2, c.y() - size.height() / 2, size.width(), size.height())

    def _crop_box(self) -> QRectF:
        t, c = self.target(), self.crop
        return QRectF(t.x() + c.x() * t.width(), t.y() + c.y() * t.height(), c.width() * t.width(),
                      c.height() * t.height())

    def _crop_words(self) -> str:
        """The size the crop frame marks, in the picture's own pixels."""
        if self.image is None:
            return ""
        return tr("{w} x {h}", w=max(1, round(self.crop.width() * self.image.width())),
                  h=max(1, round(self.crop.height() * self.image.height())))

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.black if self.dark else t.canvas)
        if self.image is None:
            p.setPen(Qt.GlobalColor.lightGray if self.dark else t.muted)
            p.drawText(self.free(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.target()
        self._spread = not self.free().contains(r)
        there = self.detail or self.image       # a smaller one, while the picture itself is on its way, has other points
        if prefs.crisp and self.real and self.scale / self.real >= CRISP_FROM and max(there.width(), there.height()) >= max(self.whole):
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        if self.before is not None:
            self._paint_before(p)
        p.drawImage(r, self.image if self.detail is None or self.scale <= 1.0 else self.detail)
        if self.edged:
            line = QColor(theme().muted)
            line.setAlpha(90)
            p.setPen(QPen(line, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        if self.before is not None:
            p.setClipping(False)
            for text, room in ((tr("Før"), self.free().translated(-self._away())), (tr("Etter"), self.free())):
                self._paint_word(p, text, room.intersected(r if room == self.free() else r.translated(-self._away())))
        for part in (self.focus_box, self.mark):
            if part is not None:
                box = QRectF(r.x() + part.x() * r.width(), r.y() + part.y() * r.height(), part.width() * r.width(),
                             part.height() * r.height())
                p.setPen(QPen(QColor(0, 0, 0, 150), 4))
                p.drawRoundedRect(box, 4, 4)
                p.setPen(QPen(QColor("white"), 2))
                p.drawRoundedRect(box, 4, 4)
                if part is self.focus_box and self.focus_name:
                    self._paint_name(p, self.focus_name, box)
        if 0 <= self.text_on < len(self.texts):
            part = self.texts[self.text_on]
            box = QRectF(r.x() + part.x() * r.width(), r.y() + part.y() * r.height(), part.width() * r.width(), part.height() * r.height())
            for pen in (QPen(QColor(0, 0, 0, 150), 3), QPen(QColor("white"), 1.5, Qt.PenStyle.DashLine)):
                p.setPen(pen)
                p.drawRect(box)
        if self.brush and self.underMouse():
            far = self.brush * max(r.width(), r.height())
            for pen in (QPen(QColor(0, 0, 0, 150), 3), QPen(QColor("white"), 1.5)):
                p.setPen(pen)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.drawEllipse(self._mouse, far, far)
        if self._area is not None:
            box = self._area.normalized()
            p.fillRect(box, QColor(255, 255, 255, 40))
            p.setPen(QPen(QColor(0, 0, 0, 150), 3))
            p.drawRect(box)
            p.setPen(QPen(QColor("white"), 1))
            p.drawRect(box)
        if self.marking:
            text = tr("Dra en ramme rundt ansiktet. Esc avbryter.")
            p.setFont(font())
            box = QRectF(0, 0, p.fontMetrics().horizontalAdvance(text) + 32, 36)
            box.moveCenter(QPointF(self.free().center().x(), self.free().top() + 34))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 190))
            p.drawRoundedRect(box, 8, 8)
            p.setPen(QColor("white"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            p.setBrush(Qt.BrushStyle.NoBrush)
        if self.crop is not None:
            box, dim = self._crop_box(), QColor(0, 0, 0, 140)
            p.fillRect(QRectF(r.left(), r.top(), r.width(), box.top() - r.top()), dim)
            p.fillRect(QRectF(r.left(), box.bottom(), r.width(), r.bottom() - box.bottom()), dim)
            p.fillRect(QRectF(r.left(), box.top(), box.left() - r.left(), box.height()), dim)
            p.fillRect(QRectF(box.right(), box.top(), r.right() - box.right(), box.height()), dim)
            p.setPen(QPen(QColor(255, 255, 255, 110), 1))
            for f in (1 / 3, 2 / 3):
                p.drawLine(QPointF(box.left() + f * box.width(), box.top()),
                           QPointF(box.left() + f * box.width(), box.bottom()))
                p.drawLine(QPointF(box.left(), box.top() + f * box.height()),
                           QPointF(box.right(), box.top() + f * box.height()))
            p.setPen(QPen(QColor("white"), 2))
            p.drawRect(box)
            # Hjørnehåndtakene er hvite knopper med mørk kant: de må sees som gripepunkter på et hvilket
            # som helst bilde (hvit på flatt lys parti ga bare 1,7:1), og kanten skiller dem fra den tynne hvite rammen.
            p.setPen(QPen(QColor(0, 0, 0, 170), 1))
            p.setBrush(QColor("white"))
            for c in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
                p.drawRoundedRect(QRectF(c.x() - 6, c.y() - 6, 12, 12), 2.5, 2.5)
            for c in (QPointF(box.center().x(), box.top()), QPointF(box.center().x(), box.bottom()),
                      QPointF(box.left(), box.center().y()), QPointF(box.right(), box.center().y())):
                p.drawRoundedRect(QRectF(c.x() - 5, c.y() - 5, 10, 10), 2.5, 2.5)   # kantene kan dras også
            p.setBrush(Qt.BrushStyle.NoBrush)
            if self.image is not None:                # the size the frame marks, the way XnView shows it
                words = self._crop_words()
                p.setFont(font(CAPTION))
                chip = QRectF(0, 0, p.fontMetrics().horizontalAdvance(words) + 20, 24)
                chip.moveCenter(QPointF(box.center().x(), box.bottom() + 22))
                room = self.free()
                if chip.bottom() > room.bottom():
                    chip.moveBottom(box.top() - 10)
                chip.moveLeft(max(room.left() + 4, min(chip.left(), room.right() - chip.width() - 4)))
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 170))
                p.drawRoundedRect(chip, 6, 6)
                p.setPen(QColor("white"))
                p.drawText(chip, Qt.AlignmentFlag.AlignCenter, words)
                p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_before(self, p: QPainter) -> None:
        """And leaves the painter with room only for what comes after."""
        away, room, whole = self._away(), self.free(), QRectF(self.rect())
        size = self.before.size().toSizeF().scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio) * self.scale
        old = QRectF(QPointF(), size)
        old.moveCenter(room.center() - away + self.offset)
        split = room.topLeft() - QPointF(SPLIT_GAP, SPLIT_GAP)
        p.setClipRect(QRectF(whole.topLeft(), QPointF(split.x(), whole.bottom() + 1)) if away.x() else
                      QRectF(whole.topLeft(), QPointF(whole.right() + 1, split.y())))
        p.drawImage(old, self.before)
        p.setClipRect(whole.adjusted(room.x(), 0, 0, 0) if away.x() else whole.adjusted(0, room.y(), 0, 0))

    def _paint_name(self, p: QPainter, name: str, face: QRectF) -> None:
        """Below the face, or above it when there is no room, and always where it can be read."""
        p.setFont(font())
        room, words = self.free().adjusted(8, 8, -8, -8), p.fontMetrics()
        name = words.elidedText(name, Qt.TextElideMode.ElideRight, max(40, int(room.width()) - 24))
        box = QRectF(0, 0, words.horizontalAdvance(name) + 24, words.height() + 12)
        box.moveCenter(face.center())
        box.moveTop(face.bottom() + 8)
        if box.bottom() > room.bottom():
            box.moveBottom(face.top() - 8)
        box.moveTop(max(room.top(), min(box.top(), room.bottom() - box.height())))
        box.moveLeft(max(room.left(), min(box.left(), room.right() - box.width())))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 190))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
        p.restore()

    @staticmethod
    def _paint_word(p: QPainter, text: str, room: QRectF) -> None:
        p.setFont(font(CAPTION))
        box = QRectF(0, 0, p.fontMetrics().horizontalAdvance(text) + 20, 24)
        box.moveTopLeft(room.topLeft() + QPointF(8, 8))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _shaped(self, box: QRectF, grip: tuple[int, int]) -> QRectF:
        """The frame with the wanted shape, held in the corner or edge opposite the one being dragged."""
        shape = self.shape * self.image.height() / self.image.width()       # in fractions of the picture
        w = box.height() * shape if grip[0] == 0 else box.width()
        x = 0.0 if grip[0] > 0 else 1.0 if grip[0] < 0 else 0.5             # which part of the frame stays put
        y = 0.0 if grip[1] > 0 else 1.0 if grip[1] < 0 else 0.5
        at = QPointF(box.left() + x * box.width(), box.top() + y * box.height())
        room_x = min((at.x() / x if x else 9), ((1 - at.x()) / (1 - x) if x < 1 else 9))
        room_y = min((at.y() / y if y else 9), ((1 - at.y()) / (1 - y) if y < 1 else 9))
        w = min(w, room_x, room_y * shape)
        return QRectF(at.x() - x * w, at.y() - y * w / shape, w, w / shape)

    def set_shape(self, shape: float | None) -> None:
        """Keep a shape while cropping: starts with the largest frame that fits around the same middle."""
        self.shape = shape
        if shape and self.crop is not None and self.image is not None:
            wide = shape * self.image.height() / self.image.width()
            w = min(1.0, wide)
            h = w / wide
            c = self.crop.center()
            self.crop = QRectF(min(1 - w, max(0.0, c.x() - w / 2)), min(1 - h, max(0.0, c.y() - h / 2)), w, h)
        self._draw()

    def _grip(self, pos: QPointF) -> tuple[int, int] | None:
        """Which edges of the crop frame are under the mouse: (-1/0/1, -1/0/1); (0, 0) moves it."""
        b = self._crop_box()
        if not b.adjusted(-CROP_GRIP, -CROP_GRIP, CROP_GRIP, CROP_GRIP).contains(pos):
            return None
        x = -1 if abs(pos.x() - b.left()) < CROP_GRIP else 1 if abs(pos.x() - b.right()) < CROP_GRIP else 0
        y = -1 if abs(pos.y() - b.top()) < CROP_GRIP else 1 if abs(pos.y() - b.bottom()) < CROP_GRIP else 0
        return x, y

    def _let_go(self) -> None:
        self._drag = self._area = None

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.crop is None and not self.marking and not self.pointing:
            self._let_go()
            return self.full_wanted.emit()
        super().mouseDoubleClickEvent(e)

    def hideEvent(self, e) -> None:
        self._let_go()
        super().hideEvent(e)

    def mousePressEvent(self, e) -> None:
        if self._area is not None:              # one drag at a time
            return
        if self.image is not None and e.button() == prefs.AREA_BUTTONS[prefs.area]:
            self._drag = self.mark = None
            self._area = QRectF(e.position(), e.position())
            self.over.emit(None)
            return
        if self.marking:
            if e.button() == Qt.MouseButton.LeftButton and self.image is not None:
                self._drag = self._fraction(self._here(e.position()))
            return
        if self.drawing and e.button() == Qt.MouseButton.LeftButton and self.image is not None:
            if self.target().contains(self._here(e.position())):
                self._drag = "draw"
                self.drew.emit(self._fraction(self._here(e.position())), True)
            return
        if e.button() == Qt.MouseButton.LeftButton and (n := self._text_under(e.position())) >= 0:
            self._drag = e.position()
            return self.taken.emit(n, self._fraction(self._here(e.position())))
        if e.button() == Qt.MouseButton.LeftButton and self.image is not None:
            grip = self._grip(e.position()) if self.crop is not None else None
            self._drag = (e.position(), QPointF(self.offset), grip, QRectF(self.crop or QRectF()))

    def mouseMoveEvent(self, e) -> None:
        S = Qt.CursorShape
        self._mouse = e.position()
        if self.brush:
            self.update()
        button = prefs.AREA_BUTTONS[prefs.area]
        if self._area is not None and not (button and e.buttons() & button):
            self._area = None                   # the release went somewhere else
            self._draw()
        if self._drag is not None and not e.buttons() & Qt.MouseButton.LeftButton:
            self._drag = None
        if self._area is not None:
            self._area.setBottomRight(e.position())
            return self._draw()
        if self.marking:
            self.over.emit(None)
            if self._drag is not None:
                self.mark = QRectF(self._drag, self._fraction(self._here(e.position()))).normalized()
                self._draw()
            return
        if self._drag is None:
            grip = self._grip(e.position()) if self.crop is not None and self.image is not None else None
            shape = S.SizeAllCursor if self._text_under(e.position()) >= 0 else S.CrossCursor if self.pointing and self.image is not None and self.target().contains(self._here(e.position())) else S.ArrowCursor
            if grip is not None:
                shape = (S.SizeAllCursor if grip == (0, 0) else S.SizeVerCursor if not grip[0] else
                         S.SizeHorCursor if not grip[1] else
                         S.SizeFDiagCursor if grip[0] == grip[1] else S.SizeBDiagCursor)
            self.setCursor(shape)
            return self._tell_over(e.position())
        if self._drag == "draw":
            return self.drew.emit(self._fraction(self._here(e.position())), False)
        if isinstance(self._drag, QPointF):     # a text. A click with a shaky hand does not move it
            if self._drag.isNull() or (e.position() - self._drag).manhattanLength() >= QApplication.startDragDistance():
                self._drag = QPointF()
                self.moved.emit(self._fraction(self._here(e.position())))
            return
        start, offset, grip, crop = self._drag
        move = e.position() - start
        if self.crop is None:
            if self.scale > 1:
                self.offset = offset + move
                self._held()
        elif grip is not None:
            t = self.target()
            dx, dy = move.x() / t.width(), move.y() / t.height()
            if grip == (0, 0):
                dx = max(-crop.left(), min(dx, 1 - crop.right()))
                dy = max(-crop.top(), min(dy, 1 - crop.bottom()))
                self.crop = crop.translated(dx, dy)
            else:
                left, top, right, bottom = crop.left(), crop.top(), crop.right(), crop.bottom()
                if grip[0] < 0:
                    left = max(0, min(left + dx, right - CROP_LEAST))
                elif grip[0] > 0:
                    right = min(1, max(right + dx, left + CROP_LEAST))
                if grip[1] < 0:
                    top = max(0, min(top + dy, bottom - CROP_LEAST))
                elif grip[1] > 0:
                    bottom = min(1, max(bottom + dy, top + CROP_LEAST))
                self.crop = QRectF(left, top, right - left, bottom - top)
                if self.shape:
                    self.crop = self._shaped(self.crop, grip)
            self.cropped.emit()
        self._draw()

    def mouseReleaseEvent(self, e) -> None:
        if self._area is not None:
            if e.button() == prefs.AREA_BUTTONS[prefs.area]:
                area, self._area = self._area.normalized(), None
                self.zoom_to(area) if max(area.width(), area.height()) >= AREA_LEAST else self.zoom(0)
            return
        held, self._drag = self._drag, None
        if held == "draw":
            return self.drew_all.emit()
        if self.pointing and isinstance(held, tuple) and self.crop is None and self.target().contains(self._here(e.position())) and (
                (e.position() - held[0]).manhattanLength() < QApplication.startDragDistance()):
            self.pointed.emit(self._fraction(self._here(e.position())))
        if self.marking and self.mark is not None:
            if min(self.mark.width(), self.mark.height()) >= FACE_LEAST:
                self.marked.emit(self.mark)
            else:
                self.mark = None
                self._draw()

    def zoom(self, factor: float, at: QPointF | None = None) -> None:
        """What is under `at` (the middle if not given) stays where it is. 0 goes back to the usual size."""
        old, home = self.scale, self.home
        new = max(min(1.0, home), min(MAX_ZOOM, old * factor)) if factor else home
        if (old - home) * (new - home) < 0:     # do not pass the usual size without stopping there
            new = home
        self.zoomed_to = None if new == home else new
        away = (self._here(at) if at else self.free().center()) - self.free().center()
        self.offset = QPointF() if new <= 1 or new == home else away - (away - self.offset) * (self.scale / old)
        self._tell_over(at) if at else self.over.emit(None)
        self._draw()
        self.zoomed.emit()

    def zoom_to(self, area: QRectF) -> None:
        """Fill the window with a part of the picture, given on the screen."""
        area = area.translated(self._here(area.topLeft()) - area.topLeft()).intersected(self.target()) if self.image is not None else QRectF()
        if area.width() < 1 or area.height() < 1:
            return self._draw()
        old = self.scale
        self.zoomed_to = max(min(1.0, self.home), min(MAX_ZOOM, old * min(self.free().width() / area.width(), self.free().height() / area.height())))
        self.offset = (self.offset + self.free().center() - area.center()) * (self.scale / old)
        self._draw()
        self.zoomed.emit()

    def wheelEvent(self, e) -> None:
        up = e.angleDelta().y() > 0
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(WHEEL_ZOOM if up else 1 / WHEEL_ZOOM, e.position())
        elif self.crop is None and not self.marking:     # like Picasa: the wheel turns the page
            self.stepped.emit(-1 if up else 1)


def trash_tip(in_trash: bool, local: bool = False) -> str:
    return (tr("Flytt tilbake til biblioteket (Delete)") if in_trash else
            tr("Flytt til papirkurven i Windows (Delete)" if local else "Flytt til papirkurven i Immich (Delete)"))


TINTS = (("#ffffff", tr("Hvit")), ("#1c1c1c", tr("Svart")), ("#c0392b", tr("Rød")), ("#e08a2e", tr("Oransje")), ("#e5c14a", tr("Gul")),
         ("#4f9a5b", tr("Grønn")), ("#3b7dc4", tr("Blå")), ("#8256b0", tr("Lilla")))


class Swatch(QAbstractButton):
    """A colour for the effect."""

    def __init__(self, colour: str, name: str, slot):
        super().__init__()
        self.colour = QColor(colour)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCheckable(True)
        self.setFixedSize(26, 26)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clicked.connect(lambda: slot())

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        here = self.isChecked() or self.hasFocus()
        if here or self.underMouse():
            p.setPen(QPen(t.accent if here else t.muted, 2))
            p.drawEllipse(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5))
        p.setPen(QPen(t.muted, 1))
        p.setBrush(self.colour)
        p.drawEllipse(QRectF(self.rect()).adjusted(5, 5, -5, -5))


class EffectTile(QAbstractButton):
    """An effect shown on the picture itself, all of it, whatever its shape."""
    WIDTH, PICTURE = 78, 66

    def __init__(self, label: str, slot):
        super().__init__()
        self.setText(label)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.preview: QPixmap | None = None
        self.setCheckable(True)
        self.setFixedSize(self.WIDTH, self.PICTURE + 24)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clicked.connect(lambda: slot())

    def picture_rect(self) -> QRectF:
        """The same height for all shapes: nothing below may jump when the user goes to the next picture."""
        room = QRectF(2, 2, self.width() - 4, self.PICTURE)
        if self.preview is None or self.preview.isNull():
            return room
        size = QSizeF(self.preview.size()).scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
        r = QRectF(QPointF(0, 0), size)
        r.moveCenter(room.center())
        return r

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = self.picture_rect()
        path = QPainterPath()
        path.addRoundedRect(r, 5, 5)
        p.fillPath(path, t.placeholder)
        if self.preview is not None and self.isEnabled():
            p.save()
            p.setClipPath(path)
            p.drawPixmap(r, self.preview, QRectF(self.preview.rect()))
            p.restore()
        if self.isChecked() or self.hasFocus() or self.underMouse():
            p.setPen(QPen(t.accent if self.isChecked() or self.hasFocus() else t.muted, 3 if self.isChecked() else 2))
            p.drawPath(path)
        p.setFont(font(CAPTION, strong=self.isChecked()))
        p.setPen(t.text if self.isEnabled() else t.muted)
        p.drawText(QRectF(0, self.PICTURE + 4, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.text())


SHAPES = ((tr("Fritt"), None), (tr("Som bildet"), 0.0), (tr("Kvadrat"), 1.0), ("4:3", 4 / 3), ("10 × 15 (3:2)", 3 / 2),
          ("13 × 18", 18 / 13), ("20 × 25", 25 / 20), ("A4", 2 ** 0.5), ("16:10", 16 / 10), (tr("16:9 (TV)"), 16 / 9))


SHEETS = ((tr("Som bildet"), 0.0), (tr("Kvadrat"), 1.0), (tr("4:5 (stående)"), 4 / 5), (tr("9:16 (mobil)"), 9 / 16), ("4:3", 4 / 3), ("3:2", 3 / 2), (tr("16:9 (TV)"), 16 / 9))


NO_PLAY = {                                     # Qt says it in English
    QMediaPlayer.Error.ResourceError: tr("Filen finnes ikke lenger, eller den er skadet."),
    QMediaPlayer.Error.FormatError: tr("Appen kjenner ikke formatet, eller filen er skadet."),
    QMediaPlayer.Error.NetworkError: tr("Fikk ikke kontakt med serveren."),
    QMediaPlayer.Error.AccessDeniedError: tr("Du har ikke tilgang til filen."),
}


class Viewer(QWidget):
    closed = Signal()
    star_wanted = Signal(object)
    trash_wanted = Signal(object)
    labels_wanted = Signal(object)
    slideshow_wanted = Signal()
    setup_changed = Signal(str, object)         # light and effect saved under a name, or None: deleted
    shapes_changed = Signal(list)               # own shapes for cropping, to be remembered
    file_wanted = Signal(object)                # to see it in Explorer
    changed = Signal(object)                    # Asset whose picture was edited
    stored = Signal()                           # something was saved from here
    linked = Signal(tuple)                      # show other pictures: (kind, value, title)
    notice = Signal(str)
    named = Signal(str)                         # the file that is shown
    replaced = Signal(object)                   # render.Over: the picture has new contents, and perhaps another id
    copied = Signal()                           # a new picture was added to the library
    carried = Signal(str, object)               # name, Tone: to be used on other pictures
    people_changed = Signal()
    cover_changed = Signal()
    chosen = Signal(str, object)                # from the menu, for the window to do: what, and the Asset

    def __init__(self, box, thumbs, tasks, atlas):
        super().__init__()
        self.box, self.tasks = box, tasks
        self.atlas = atlas
        self.client = None
        self.relay = None
        self.pos: tuple[int, int] | None = None
        self.asset: Asset | None = None
        self.info: dict | None = None
        self.saved = self.edits = Edits()
        self._undo: list[tuple[Edits, Tone]] = []
        self._redo: list[tuple[Edits, Tone]] = []
        self._last_slider = ""
        self._raw: QImage | None = None         # the picture without edits
        self._before: tuple | None = None       # what the canvas has beside the picture, and what it was made from
        self._plain: QImage | None = None       # as the server shows it
        self._raw_waiting: list = []            # what to do once _raw arrives
        self._base: QImage | None = None        # what is on screen, before light and colour
        self.tone = Tone()
        self._new_people: dict[str, str] = {}   # made here: name -> id
        self.people: list[dict] = []            # everyone with a name
        self._print: list = []                  # of the face in the frame, once it is known
        self.likeness = None                    # (picture, frame, name it has) -> the print of the face, and everyone in order. Set by the window
        self._copying: tuple | None = None      # the state now being saved as a copy
        self._saves = 0                         # how many are on their way, also for pictures left behind
        self._saving: Edits | None = None       # the edits now being stored
        self._people_lock = threading.Lock()    # looking for a name and making the person is one step
        self._gave_way = False                  # the facts, to the tools in a narrow window
        self._copies = 0                        # uploads on their way
        self._changing: set[str] = set()        # pictures that are being saved over. Nothing new is done to them meanwhile
        self._when_copied: list = []
        self.editing = False                    # the tools are only shown while editing
        self._full: QImage | None = None        # full size, fetched when zooming in
        self._full_wanted = False
        self._mapped: tuple | None = None       # (gamma tables, the full picture drawn with them)
        self._mapping = False
        self._ticket = 0
        self._build(thumbs)
        box.section_ready.connect(self._section_ready)

    def _build(self, thumbs) -> None:
        def button(glyph, text, slot, tip="", kind="quiet"):
            b = Button(glyph, text, tip, slot, kind)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            return b

        def heading(text):
            label = QLabel(text)
            label.setStyleSheet("font-weight: 600;")
            return label

        def pair(label, *buttons, air=2):               # the icons have air of their own, and end where the numbers below them do
            row = QHBoxLayout()
            row.setContentsMargins(12, 0, air, 0)
            row.setSpacing(2)
            row.addWidget(QLabel(label), 1)
            for b in buttons:
                row.addWidget(b)
            return row
        self.loose = False
        self.alone = False                      # opened from Explorer, with no library behind it
        back = self.b_leave = button("back", tr("&Biblioteket"), self.leave, tr("Tilbake til biblioteket"))
        self.b_crop = button("crop", "", self._crop_start, tr("Beskjær"))
        self.b_left = button("turn_left", "", lambda: self._apply(self.edits.turned(270)), tr("Roter mot venstre (Ctrl+Shift+R)"))
        self.b_right = button("turn", "", lambda: self._apply(self.edits.turned(90)), tr("Roter mot høyre (Ctrl+R)"))
        self.b_fliph = button("flip_h", "", lambda: self._apply(self.edits.flipped("horizontal")), tr("Speil sideveis"))
        self.b_flipv = button("flip_v", "", lambda: self._apply(self.edits.flipped("vertical")), tr("Speil opp ned"))
        self.b_undo = button("undo", "", self._undo_one, tr("Angre (Ctrl+Z)"))
        self.b_redo = button("redo", "", self._redo_one, tr("Gjør om (Ctrl+Y)"))
        self.b_reset = button("reset", tr("Or&iginal"), self._original, tr("Tilbake til originalen"))
        self.autos = {}
        for kind, glyph, label, tip in (
                ("lucky", "enhance", tr("F&orbedre"), tr("Kontrast, farge og mellomtoner i ett, som «I'm Feeling Lucky» i Picasa")),
                ("contrast", "contrast", tr("Auto&kontrast"), tr("Bruker hele skalaen fra svart til hvitt")),
                ("colour", "colour", tr("Autofar&ge"), tr("Fjerner fargestikk, for eksempel gult lampelys"))):
            self.autos[kind] = button(glyph, label, lambda k=kind: self._auto(k), tip)
        self.looks = {kind: EffectTile(label, lambda k=kind: self._look(k)) for kind, (label, _f) in EFFECTS.items()}
        for b in self.autos.values():
            b.setCheckable(True)
        self.b_carry = button("duplicates", "", self._carry, tr("Kopier lys, farge og effekt, så de kan brukes på flere bilder (Ctrl+Shift+C)"))
        carry = QAction(self, shortcut=QKeySequence("Ctrl+Shift+C"), shortcutContext=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        carry.triggered.connect(self._carry)
        self.addAction(carry)
        self.b_copy = button("save_copy", tr("Lagre &som kopi"), lambda: self._save_copy(),
                             tr("Originalen blir ikke endret"), "plain")
        self.sliders: dict[str, Slider] = {}
        self.values: dict[str, QLabel] = {}

        def slider(name, label, least=-100, tip=""):
            s = Slider(Qt.Orientation.Horizontal, minimum=least, maximum=100)
            s.setFocusPolicy(Qt.FocusPolicy.TabFocus)       # the arrow keys belong to the pictures
            s.setAccessibleName(label)
            s.setProperty("both", least < 0)
            s.setToolTip(tip)
            s.valueChanged.connect(lambda v: self._slid(name, v))
            value = QLabel("0")
            value.setProperty("muted", True)
            top = QHBoxLayout()
            top.addWidget(QLabel(label), 1)
            top.addWidget(value)
            col = QVBoxLayout()
            col.setContentsMargins(12, 0, 12, 0)
            col.setSpacing(0)
            col.addLayout(top)
            col.addWidget(s)
            self.sliders[name], self.values[name] = s, value
            return col
        straight = slider("straighten", tr("Rett opp"), tip=tr("Vipper bildet noen grader og beskjærer hjørnene"))
        fill = slider("fill", tr("Fyll-lys"), 0, tr("Lysner skyggene uten å bleke resten"))
        lights = [slider("highlights", tr("Høylys"), 0, tr("Gjør de lyse partiene lysere")),
                  slider("shadows", tr("Skygger"), 0, tr("Gjør de mørke partiene mørkere")),
                  slider("brightness", tr("Lysstyrke")), slider("contrast", tr("Kontrast")),
                  slider("gamma", tr("Gamma"), tip=tr("Lysner eller mørkner mellomtonene. Svart og hvitt står stille")),
                  slider("warmth", tr("Fargetemperatur"), tip=tr("Kaldere til venstre, varmere til høyre"))]
        b_grey = button("dropper", tr("Nøy&tral farge"), lambda: self._mend("" if self.mending == "grey" else "grey"),
                                               tr("Tar bort fargestikk: klikk på noe som skal være grått eller hvitt"))
        b_grey.setCheckable(True)
        self.grey_hint = QLabel(wordWrap=True)
        self.grey_hint.setProperty("muted", True)
        self.grey_hint.setContentsMargins(12, 0, 12, 4)
        self.grey_hint.hide()
        self.b_setups = button("star", tr("&Mine oppsett"), self._show_setups, tr("Lagre lys, farge og effekt under et navn, og bruk dem på andre bilder"))
        effects = QGridLayout()
        effects.setContentsMargins(2, 0, 0, 0)
        effects.setSpacing(4)
        for n, tile in enumerate(self.looks.values()):
            effects.addWidget(tile, n // 3, n % 3)
        self.strength_box = QWidget()
        sb = QVBoxLayout(self.strength_box)
        sb.setContentsMargins(0, 0, 0, 0)
        self.tint_box = QWidget()
        tb = QHBoxLayout(self.tint_box)
        tb.setContentsMargins(8, 4, 8, 4)
        tb.setSpacing(2)
        self.tints = {colour: Swatch(colour, name, lambda c=colour: self._tinted(c)) for colour, name in TINTS}
        for swatch in self.tints.values():
            tb.addWidget(swatch)
        tb.addStretch()
        sb.addWidget(self.tint_box)
        self.spot_hint = QLabel(tr("Klikk i bildet der effekten skal være."), wordWrap=True)
        self.spot_hint.setProperty("muted", True)
        self.spot_hint.setContentsMargins(12, 4, 12, 4)
        sb.addWidget(self.spot_hint)
        sb.addLayout(slider("strength", tr("Styrke"), 0))
        self._tiles_due = QTimer(self, singleShot=True, interval=TILES_MS)
        self._tiles_due.timeout.connect(self._draw_tiles)
        self._redraw = QTimer(self, singleShot=True, interval=0)     # many slider steps, one drawing
        self._redraw.timeout.connect(self._draw_tone)
        self.b_save = button("save", tr("L&agre"), lambda: self._save(), tr("Lagre endringene på bildet"), "primary")
        self.b_back = button("reset", tr("&Hent tilbake originalen"), self._bring_back,
                             tr("Bildet blir som før det ble redigert. Det redigerte legges i papirkurven."), "plain")
        self.tools = [self.b_crop, self.b_left, self.b_right, self.b_fliph, self.b_flipv]
        self.menders = {kind: button(glyph, "", lambda k=kind: self._mend("" if self.mending == k else k), tip) for kind, glyph, tip in (
            ("spot", "patch", tr("Fjern flekker og riper: klikk på dem")), ("eye", "eye", tr("Røde øyne: klikk på hvert øye")))}
        self.menders["draw"] = button("pen", "", lambda: self._mend("" if self.mending == "draw" else "draw"), tr("Tegn på bildet"))
        self.menders["text"] = button("text", "", lambda: self._mend("" if self.mending == "text" else "text"), tr("Skriv på bildet"))
        for b in self.menders.values():
            b.setCheckable(True)
        self.menders["grey"] = b_grey
        self.mending = ""                       # which of them is in use
        self.mend_box = QWidget()
        mb = QVBoxLayout(self.mend_box)
        mb.setContentsMargins(0, 0, 0, 0)
        self.mend_size = Slider(Qt.Orientation.Horizontal, minimum=MEND_LEAST, maximum=MEND_MOST, value=MEND_SIZE)
        self.mend_size.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.mend_size.setAccessibleName(tr("Størrelse"))
        self.mend_size.valueChanged.connect(lambda _v: self._show_brush())
        self.mend_hint = QLabel(wordWrap=True)
        self.mend_hint.setProperty("muted", True)
        inside = QVBoxLayout()
        inside.setContentsMargins(12, 0, 12, 4)
        for w in (self.mend_hint, QLabel(tr("Størrelse")), self.mend_size):
            inside.addWidget(w)
        mb.addLayout(inside)
        self._build_text()
        self._build_drawing()
        self._build_sheet()
        self.crop_bar = QWidget()
        self.shape = Choice()
        self._fill_shapes()
        self.shape.setAccessibleName(tr("Format"))
        self.shape.activated.connect(self._shape_chosen)
        crop_lay = QVBoxLayout(self.crop_bar)
        crop_lay.setContentsMargins(12, 4, 12, 4)
        crop_lay.addWidget(self.shape)
        cb = QHBoxLayout()
        crop_lay.addLayout(cb)
        cb.addWidget(button("check", tr("Br&uk"), self._crop_done, "Enter", "primary"), 1)
        cb.addWidget(button("close", tr("A&vbryt"), self._crop_cancel, "Esc", "plain"), 1)
        self.undo_bar = QWidget()
        ub = QHBoxLayout(self.undo_bar)
        ub.setContentsMargins(0, 0, 0, 0)
        ub.setSpacing(2)
        ub.addWidget(self.b_undo)
        ub.addWidget(self.b_redo)
        ub.addWidget(self.b_reset)
        ub.addWidget(self.b_carry)
        ub.addStretch()
        self.hint = QLabel("", wordWrap=True)
        self.hint.setProperty("muted", True)
        self.facts = Facts(self.atlas)
        self.facts.linked.connect(self._follow)
        self.facts.file_wanted.connect(lambda: self.file_wanted.emit(self.asset))
        self.histogram = Histogram()
        self.faces = People(thumbs)
        self.faces.linked.connect(self._follow)
        self.faces.named.connect(self._name_face)
        self.faces.removed.connect(self._remove_face)
        self.faces.chosen.connect(self._set_cover)
        self.b_label = button("tag", tr("Endre &etiketter"), lambda: self.labels_wanted.emit(self.asset))
        self.b_exif = button("info", tr("E&XIF-data …"), self._show_exif, tr("Se alle EXIF-data i bildet, og endre dem"))
        self.b_person = button("add_person", tr("&Legg til person"), self._mark_start)
        for b in (self.b_label, self.b_person, self.b_exif):
            b.setProperty("flush", True)        # the icon lines up with those above it

        def panel(*parts) -> QScrollArea:
            inner = QWidget()
            sl = QVBoxLayout(inner)
            sl.setContentsMargins(12, 10, 12, 16)
            sl.setSpacing(4)
            for part in parts:
                if isinstance(part, int):
                    sl.addSpacing(part)
                elif isinstance(part, QWidget):
                    sl.addWidget(part)
                else:
                    sl.addLayout(part)
            sl.addStretch()
            area = Block()
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            Glide(area)
            area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            area.setWidget(inner)
            for w in (inner, area.viewport()):
                w.setAutoFillBackground(False)      # the glass is behind it
            area.setFixedWidth(SIDE)
            return area

        def left(widget) -> QHBoxLayout:
            row = QHBoxLayout()
            row.addWidget(widget)
            row.addStretch()
            return row

        def page(*parts) -> QWidget:
            w = QWidget()
            pl = QVBoxLayout(w)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(4)
            for part in parts:
                (pl.addSpacing if isinstance(part, int) else pl.addWidget if isinstance(part, QWidget) else pl.addLayout)(part)
            return w
        self.only_pictures = page(pair(tr("Beskjær"), self.b_crop)), page(8, straight), page(pair(tr("Retusjer"), self.menders["spot"], self.menders["eye"])), page(pair(tr("Tekst"), self.menders["text"])), page(pair(tr("Tegn"), self.menders["draw"])), page(4, pair(tr("Lerret"), self.sheet_shape, air=12), self.sheet_box), page(left(b_grey), self.grey_hint)
        crop_row, straight_row, mend_row, text_row, draw_row, sheet_row, grey_row = self.only_pictures
        self.tabs = [page(crop_row, self.crop_bar, pair(tr("Roter"), self.b_left, self.b_right),
                          pair(tr("Speil"), self.b_fliph, self.b_flipv), mend_row, self.mend_box, text_row, self.text_box, draw_row, self.draw_box, straight_row, sheet_row, 8, *map(left, self.autos.values()), 8, fill),
                     page(4, *(x for light in lights for x in (light, 4)), 4, grey_row), page(left(self.b_setups), 4, effects)]
        self.tab_buttons = []
        tab_row = QHBoxLayout()
        tab_row.setSpacing(2)
        for n, (glyph, label) in enumerate((("tools", tr("E&nkelt")), ("sun", tr("L&ys")), ("brush", tr("E&ffekter")))):
            b = button(glyph, label, lambda n=n: self._open_tab(n))
            b.setProperty("tab", True)
            b.setCheckable(True)
            self.tab_buttons.append(b)
            tab_row.addWidget(b, 1)
        self.tool_area = panel(*self.tabs)
        self.tool_area.setMinimumHeight(TOOLS_ROOM)
        self.side = QWidget()                   # the tabs and what to do with the result stay put; what is between them scrolls
        self.side.setFixedWidth(SIDE)
        column = QVBoxLayout(self.side)
        column.setContentsMargins(0, 10, 0, 12)
        column.setSpacing(0)
        tab_row.setContentsMargins(12, 0, 12, 0)
        column.addLayout(tab_row)
        column.addWidget(self.tool_area, 1)
        foot = page(self.strength_box, self.undo_bar, self.b_save, self.b_copy, self.b_back, self.hint)
        foot.layout().setContentsMargins(12, 6, 12, 0)
        column.addWidget(foot)
        self._open_tab(0)
        self.people_title, self.about_title = heading(tr("Personer")), heading(tr("Om bildet"))
        self.caption = Caption()
        self.caption.editingFinished.connect(self._save_caption)
        self.caption_box = page(heading(tr("Bildetekst")), 2, self.caption)
        self.about = panel(6, self.about_title, 6, self.facts, 4, left(self.b_label), 12, self.histogram, 20, self.people_title, 4, self.faces,
                           left(self.b_person), 20, self.caption_box, 8, left(self.b_exif))

        self.film = Filmstrip(thumbs)
        self.film.picked.connect(self.step)
        self.canvas = Canvas()
        self.canvas.stepped.connect(self.step)
        self.canvas.marked.connect(self._marked)
        self.canvas.pointed.connect(self._pointed)
        self.canvas.drew.connect(self._draw_on)
        self.canvas.drew_all.connect(self._drew)
        self.canvas.taken.connect(self._take_text)
        self.canvas.moved.connect(self._move_text)
        self.canvas.zoomed.connect(self._want_detail)
        self.canvas.full_wanted.connect(self.toggle_full)
        self.ahead, self._way = Ahead(self.tasks, self), 1
        self.movie: QMovie | None = None
        self.details = Tasks(self)              # a slow download of a large file must not hold up the next picture
        self.details.pool.setMaxThreadCount(1)
        self._detail_due = QTimer(self, singleShot=True, interval=DETAIL_WAIT_MS)
        self._detail_due.timeout.connect(lambda: self._want_detail(True))
        self.faces.hovered.connect(self._point_at)
        self.canvas.over.connect(self._over_picture)
        self.video: Screen | QVideoWidget = Screen()
        self.video.stepped.connect(self.step)
        self.video.began.connect(self._film_began)
        self.video.broken.connect(self._plain_video, Qt.ConnectionType.QueuedConnection)
        self.player: QMediaPlayer | None = None
        self._pressed: QPointF | None = None    # where the button went down on the video, until it turns into a drag
        self._before = None                     # how the video was before the first click
        self._held: tuple | None = None         # what a video showed when a face was to be marked: (picture, where, was it playing)
        self._clicked: int | None = None        # when it was last clicked
        self.stack = QStackedWidget()
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(self.video)
        self.b_play = button("pause", "", self._toggle_play, tr("Spill av eller pause (mellomrom)"))
        self.seek = Slider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName(tr("Sted i videoen"))
        self.seek.setFocusPolicy(Qt.FocusPolicy.TabFocus)       # the arrow keys still browse after a click on it
        self.seek.setMinimumWidth(SEEK_LEAST)
        self.clock = QLabel()
        self.clock.setProperty("muted", True)
        self.seek.setSingleStep(SEEK_STEP_MS)
        self.seek.setPageStep(4 * SEEK_STEP_MS)
        self.seek.actionTriggered.connect(self._go_there)       # dragged, clicked, or moved with the keys; not when the video moves it
        self.volume = Volume()
        self.b_star = button("star", "", lambda: self.star_wanted.emit(self.asset), tr("Stjerne (Shift+mellomrom)"))
        self.b_trash = button("trash", tr("&Papirkurv"), lambda: self.trash_wanted.emit(self.asset),
                              tr("Flytt til papirkurven i Immich (Delete)"))
        self.b_before = button("compare", "", lambda: None, tr("Hold inne for å se bildet før endringene"))
        self.b_split = button("split", "", self._split, tr("Før og etter ved siden av hverandre"))
        self.b_split.setCheckable(True)
        self.b_before.pressed.connect(lambda: self._compare(True))
        self.b_before.released.connect(lambda: self._compare(False))
        self.b_slides = button("slides", "", self.slideshow_wanted.emit, tr("Lysbilder (Ctrl+4)"))
        self.b_full = button("full", "", self.toggle_full, tr("Fullskjerm (F11)"))
        self.b_about = button("info", "", self._show_about,
                              tr("Vis eller skjul panelet om bildet (I)"))
        self.b_about.setCheckable(True)
        self.b_about.setChecked(True)
        self.bottom_bar = QWidget()
        self.bottom_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(self.bottom_bar)
        bar.setContentsMargins(12, 8, 12, 10)
        bar.setSpacing(4)
        self.b_out, self.b_in = (button("zoom_out", "", lambda: self._zoom(1 / BUTTON_ZOOM), tr("Zoom ut")),
                                 button("zoom_in", "", lambda: self._zoom(BUTTON_ZOOM), tr("Zoom inn")))
        self.b_real = button("", "100 %", self._actual_size, tr("Faktisk størrelse (100 %)"))
        self.zoomer = Slider(Qt.Orientation.Horizontal)
        self.zoomer.setRange(0, ZOOM_STEPS)
        self.zoomer.setPageStep(ZOOM_STEPS // 10)
        self.zoomer.setFixedWidth(ZOOM_WIDTH)
        self.zoomer.setFocusPolicy(Qt.FocusPolicy.TabFocus)     # the arrow keys still browse after a click on it
        self.zoomer.setAccessibleName(tr("Zoom"))
        self.zoomer.valueChanged.connect(self._zoom_slid)
        self.canvas.zoomed.connect(self._show_zoom)
        self.canvas.fitted.connect(self._show_zoom)
        self.zoomer.sliderReleased.connect(self._show_zoom)     # it may have stopped at the usual size on the way
        self.video.rescaled.connect(self._show_zoom)
        self.zoom_word = QLabel(tr("{n} %", n=100), self)          # the size in the corner, the way XnView shows it
        self.zoom_word.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.zoom_word.setStyleSheet("background: rgba(0, 0, 0, 168); color: white; border-radius: 6px; padding: 2px 9px;")
        self.zoom_word.hide()
        self.pos_word = QLabel(tr("{n} av {all}", n=1, all=1), self)      # where in the pictures this one is
        self.pos_word.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.pos_word.setStyleSheet("background: rgba(0, 0, 0, 168); color: white; border-radius: 6px; padding: 2px 9px;")
        self.pos_word.hide()
        self.b_prev, self.b_next = (button("left", "", lambda: self.step(-1), tr("Forrige (venstre pil)"), "plain"),
                                    button("right", "", lambda: self.step(1), tr("Neste (høyre pil)"), "plain"))
        # What is done all the time is in the middle, how one looks at it on the left, and what is done with it on the right.
        ends = QWidget(), QWidget()
        for end, buttons in zip(ends, ((self.b_out, self.zoomer, self.b_in, self.b_real, self.b_slides, self.b_full, self.b_before, self.b_split),
                                       (self.b_star, self.b_trash, self.b_about))):
            row = QHBoxLayout(end)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            if end is ends[1]:
                row.addStretch()
            for w in buttons:
                row.addWidget(w)
            if end is ends[0]:
                row.addStretch()
        for w in (self.b_prev, self.b_next):
            w.enlarge(STEP_ICON, STEP_WIDTH)
        bar.addWidget(ends[0], 1)
        for w in (self.b_prev, self.b_play, self.b_next):
            bar.addWidget(w)
        bar.addWidget(self.seek, 100)           # has nearly all the room when there is a video
        bar.addSpacing(4)
        bar.addWidget(self.clock)
        bar.addWidget(self.volume)
        bar.addWidget(ends[1], 1)
        self.b_edit = button("edit", tr("&Rediger"), self.toggle_editing, tr("Vis redigeringsverktøyene (E)"), "primary")
        self.room = QWidget()                           # where nothing lies over the picture
        self.room.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.top_bar = TopBar(back, self.film, self.b_edit, self.room)
        self.film.resized.connect(lambda: self.asset and self._fill_film())
        for block, least in ((self.side, TOOLS_LEAST), (self.about, FACTS_LEAST)):      # both as tall as there is room for
            block.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
            block.setMinimumHeight(least)
        middle, under, lay = QVBoxLayout(), QHBoxLayout(), QVBoxLayout(self)
        for box in (middle, under, lay):
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(0)
        for box in (middle, under, lay):
            box.setSpacing(EDGE)
        self._outer = lay
        lay.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        self.stack.setParent(self)
        middle.addWidget(self.room, 1)
        middle.addWidget(self.bottom_bar)
        under.addWidget(self.side)                      # where the list is in the library
        under.addLayout(middle, 1)
        under.addWidget(self.about)
        lay.addWidget(self.top_bar)
        lay.addLayout(under, 1)
        QWidget.setTabOrder(back, self.b_edit)
        self.full = FullScreen(self, (self.top_bar, lay, 0), (self.bottom_bar, middle, 1), (self.about, under, 2))
        self.full.came.connect(self._make_room)
        self.glasses = [Under(bar, self.canvas.behind) for bar in (self.top_bar, self.bottom_bar, self.side, self.about)]
        self.canvas.coloured.connect(self._recolour)
        self.room.installEventFilter(self)
        self.stack.currentChanged.connect(lambda _n: self._lay_picture())
        self.stack.lower()
        self.video.installEventFilter(self)
        self.bottom_bar.installEventFilter(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._set_editing(False)

    # ---- full screen
    @property
    def showing_video(self) -> bool:
        return self.stack.currentWidget() is self.video

    @property
    def video_on_top(self) -> bool:
        """Without the graphics card a video has a window of its own, and covers everything that is not one too."""
        return self.showing_video and not isinstance(self.video, Screen)

    @property
    def live(self) -> bool:
        """A video that can be seen in another light, turned and zoomed. The file stays as it is."""
        return self.showing_video and isinstance(self.video, Screen) and self.video.ready

    def _film_began(self) -> None:
        self._refresh()
        self._tiles_due.start()

    def _plain_video(self) -> None:
        """The graphics card cannot be used: the video is played as it is."""
        old, self.video = self.video, QVideoWidget()
        if not isinstance(old, Screen):
            self.video = old
            return
        shown = self.stack.currentWidget() is old
        self.stack.addWidget(self.video)
        self.video.installEventFilter(self)
        if self.player:
            self.player.setVideoOutput(self.video)
        if shown:
            self.stack.setCurrentWidget(self.video)
            self.full.over_video()
        self.stack.removeWidget(old)
        old.deleteLater()
        if shown:
            self._set_tone(Tone())
            self.edits = self.saved
            self._forget()
            self._refresh()

    def _zoom(self, factor: float) -> None:
        (self.video if self.live else self.canvas).zoom(factor)

    def _actual_size(self) -> None:
        """The 100 % button by the zoom slider: the picture at its own pixels."""
        if not self.live and self.canvas.real:
            self.canvas.show_scale(self.canvas.real)

    def _reach(self) -> tuple[float, float]:
        """How large it is shown, and the least it can be."""
        return (self.video.zoomed, 1.0) if self.live else (self.canvas.scale, min(1.0, self.canvas.home))

    def _show_zoom(self) -> None:
        if self.zoomer.isSliderDown():
            self._zoom_word()              # the number follows the handle even while it is dragged
            return
        now, least = self._reach()
        self.zoomer.blockSignals(True)
        self.zoomer.setValue(round(ZOOM_STEPS * math.log(max(1.0, now / least)) / math.log(MAX_ZOOM / least)))
        self.zoomer.blockSignals(False)
        self._zoom_word()

    def _zoom_word(self) -> None:
        """The size in the corner, as a percentage of the picture's own pixels: 100 % is the original."""
        now, _ = self._reach()
        home = 1.0 if self.live else self.canvas.home
        real = 0.0 if self.live else self.canvas.real
        base = real or home or 1.0                # the own pixels once known, else the size it was opened at
        self.zoom_word.setText(tr("{n} %", n=round(now / base * 100)))
        self.zoom_word.setVisible(self.zoomer.isSliderDown() or now > home * 1.005)
        self._place_zoom_word()

    def _place_zoom_word(self) -> None:
        """The number in the corner of the picture, the way XnView puts it."""
        room = self.rect() if self.full.on or self.room.width() < 10 else QRect(self.room.mapTo(self, QPoint(0, 0)),
                                                                                 self.room.size())
        self.zoom_word.adjustSize()
        size = self.zoom_word.size()
        self.zoom_word.move(room.right() - size.width() - EDGE, room.bottom() - size.height() - EDGE)

    def _pos_word(self) -> None:
        """Which picture this is among all in the view, «16 av 19», the way XnView counts them."""
        view, pos = self.box.view_data, self.pos
        if not view or not pos:
            self.pos_word.hide()
            return
        before = sum(s.count for s in view.sections[:pos[0]])
        self.pos_word.setText(tr("{n} av {all}", n=before + pos[1] + 1, all=view.total))
        self.pos_word.show()
        self._place_pos_word()

    def _place_pos_word(self) -> None:
        """At the bottom left, opposite the zoom number."""
        room = self.rect() if self.full.on or self.room.width() < 10 else QRect(self.room.mapTo(self, QPoint(0, 0)),
                                                                                 self.room.size())
        self.pos_word.adjustSize()
        size = self.pos_word.size()
        self.pos_word.move(room.left() + EDGE, room.bottom() - size.height() - EDGE)

    def _zoom_slid(self, value: int) -> None:
        """Each step is as many times larger as the one before it, as with the buttons."""
        now, least = self._reach()
        self._zoom(least * (MAX_ZOOM / least) ** (value / ZOOM_STEPS) / now)

    def _split(self) -> None:
        self._show_before()
        self._want_detail()

    def _show_before(self) -> None:
        """The picture as it was, beside it as it is, when that is wanted."""
        picture = bool(self.asset and self.asset.is_image)
        self.b_split.setVisible(self.editing and picture)
        on = self.b_split.isChecked() and self.editing and picture and self.canvas.crop is None and self._plain is not None
        self.b_split.setEnabled(self.canvas.crop is None)
        if not on:
            self._before = None
            if self.canvas.before is not None:
                self.canvas.set_before(None)
            return
        sheet = self._sheet_shown()
        key = self._plain.cacheKey(), prefs.gamma, sheet
        if self._before is None or self._before[0] != key:
            self._before = key, prefs.shown(laid_on(self._plain, sheet))
        if self.canvas.before is not self._before[1]:
            self.canvas.set_before(self._before[1])

    def _compare(self, on: bool) -> None:
        if self.live:
            self.video.compare(on)
        elif on:
            self.canvas.set_image(prefs.shown(laid_on(self._plain, self._sheet_shown())), keep_zoom=True)
        else:
            self._draw_tone()

    def eventFilter(self, w, e) -> bool:
        if w is self.video and self._on_video(e):
            return True
        if w is self.bottom_bar and e.type() == e.Type.Resize and e.size().width() != e.oldSize().width():
            self._make_room()
        if w is self.room and e.type() in (e.Type.Resize, e.Type.Move):
            self._lay_picture()
        return super().eventFilter(w, e)

    def _on_video(self, e) -> bool:
        """A click pauses the video or lets it go on, a double-click is for the full screen, and a drag moves what is zoomed in.
        The first click does not wait to see if there is another one: that one takes it back."""
        kind = e.type()
        if kind == e.Type.MouseMove:
            if self._pressed is not None and (e.position() - self._pressed).manhattanLength() >= QApplication.startDragDistance():
                self._pressed = None
        elif kind in (e.Type.MouseButtonPress, e.Type.MouseButtonRelease, e.Type.MouseButtonDblClick) and e.button() == Qt.MouseButton.LeftButton:
            pressed, self._pressed = self._pressed, e.position() if kind == e.Type.MouseButtonPress else None
            if kind == e.Type.MouseButtonRelease and pressed is not None:
                self._before = (self.player.playbackState(), self.player.position()) if self.player else None
                self._toggle_play()
                self._clicked = e.timestamp()
            elif kind == e.Type.MouseButtonDblClick:
                if self._clicked is not None and e.timestamp() - self._clicked <= QApplication.doubleClickInterval():
                    self._toggle_play()
                    if self._before and self._before[0] == QMediaPlayer.PlaybackState.StoppedState:     # it was over
                        self.player.setPosition(self._before[1])
                self._clicked = None
                self.toggle_full()
                return True
        return False

    def _lay_picture(self) -> None:
        """A picture has the whole window and may pass under the glass. A video covers what is below it, so it keeps to its room."""
        room = self.rect() if self.full.on else QRect(self.room.mapTo(self, QPoint(0, 0)), self.room.size())
        self.stack.setGeometry(room if self.showing_video else self.rect())
        self.canvas.set_inset(QMargins() if self.full.on else QMargins(room.left(), room.top(), self.width() - room.right() - 1,
                                                                       self.height() - room.bottom() - 1))
        self._place_pos_word()

    def _recolour(self) -> None:
        for g in self.glasses:
            g.refresh()

    def toggle_full(self) -> None:
        if self.full.on:
            return self.leave_full()
        if self.editing:
            self.toggle_editing()
        if self.editing or not self.asset:      # there was something to save, and the user changed their mind
            return
        self._about_was = self.b_about.isChecked()
        self.b_about.setChecked(False)
        self.canvas.dark = self.video.dark = True
        self.b_full.set_glyph("full_end")
        self.b_full.setToolTip(tr("Avslutt fullskjerm (F11 eller Esc)"))
        self._outer.setContentsMargins(0, 0, 0, 0)
        self.full.enter()
        self._lay_picture()
        self.setFocus()

    def leave_full(self) -> None:
        if not self.full.on:
            return
        self.canvas.dark = self.video.dark = False
        self._outer.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        self.full.leave()
        self._lay_picture()
        self.b_full.set_glyph("full")
        self.b_full.setToolTip(tr("Fullskjerm (F11)"))
        self.b_about.setChecked(self._about_was)
        self._show_about()
        self.setFocus()

    def _show_about(self) -> None:
        shown = self.b_about.isChecked()
        self.full.pin(shown) if self.full.on else self.about.setVisible(shown)
        self._gave_way = False
        self._make_room()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._make_room()
        self._lay_picture()
        if self.full.on:
            self.full.place()

    def _make_room(self) -> None:
        video = bool(self.asset and not self.asset.is_image)
        width = self.bottom_bar.width()
        if not self.full.on:                    # as it will be; the panels may just have come or gone
            width = self.width() - 2 * EDGE - (SIDE + EDGE) * (self.editing + self.b_about.isChecked())
        crowded = video or self.editing
        roomy = not crowded or width >= (VIDEO_ROOM if video else BAR_ROOM)
        self.b_slides.setVisible(roomy)
        for w in (self.b_out, self.b_in):       # the wheel does it too
            w.setVisible(width >= BAR_ROOM and self.live if video else width >= BAR_LEAST)
        zoomy = not self.b_in.isHidden() and width >= (VIDEO_ZOOM if video else BAR_ROOM)
        self.zoomer.setVisible(zoomy)
        self.b_real.setVisible(not video and zoomy)           # with the zoom slider, where there is room for the words
        self.b_real.setEnabled(bool(self.canvas.real))
        for w in (self.b_prev, self.b_next):
            w.setMinimumWidth(STEP_WIDTH if width >= (VIDEO_ROOM if video else BAR_ROOM) else STEP_TIGHT)
        self._show_zoom()
        words = tr("&Gjenopprett") if self.in_trash else tr("&Papirkurv")
        said = words if width >= (VIDEO_ROOM if video else BAR_ROOM) else ""
        if self.b_trash.text() != said:
            self.b_trash.shorten(said)
        self.b_trash.setAccessibleName(words.replace("&", ""))

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        if not e.spontaneous():                 # not when the window is only minimised
            self.leave_full()
            self.ahead.clear()

    # ---- looking or editing
    def _set_editing(self, on: bool) -> None:
        if on:
            self.leave_full()
            self._stand_still()
        self.editing = on
        self._point_at(None)
        self.side.setVisible(on)
        if not on:
            self._mend("")
        if on and self.b_about.isChecked() and self.width() < BOTH_ROOM:       # the picture needs the room more
            self.b_about.setChecked(False)
            self.about.hide()
            self._gave_way = True
        elif not on and self._gave_way:
            self.b_about.setChecked(True)
            self.about.show()
            self._gave_way = False
        self._make_room()
        self.b_before.setVisible(on)
        self._show_before()
        self.b_edit.setText(tr("Fer&dig") if on else tr("&Rediger"))
        self.b_edit.setProperty("kind", "plain" if on else "primary")    # "Lagre" is the one that matters then
        self.b_edit.style().polish(self.b_edit)
        self.b_edit.glyph = "check" if on else "edit"
        self.b_edit.restyle()
        self.b_edit.setToolTip(tr("Tilbake til visning (E eller Esc)") if on else tr("Vis redigeringsverktøyene (E)"))
        self._tiles_due.start()

    def toggle_editing(self) -> None:
        if not self.editing:
            if self.b_edit.isEnabled():
                self._set_editing(True)
            return
        if self.canvas.crop is not None:
            self._crop_cancel()
        if self.unsaved:
            answer = self._ask_save() if self.writable else QMessageBox.StandardButton.Discard
            if answer in (QMessageBox.StandardButton.Save, QMessageBox.StandardButton.SaveAll):
                (self._save if answer == QMessageBox.StandardButton.Save else self._save_copy)()
            elif answer == QMessageBox.StandardButton.Discard:
                self._discard()
            else:
                return
        self._set_editing(False)
        self._refresh()
        self.setFocus()

    def _discard(self) -> None:
        self.edits = self.saved
        self._forget()
        self._set_tone(Tone())
        if self._plain is not None:
            self._present(self._plain, keep_zoom=True)
        self._refresh()

    def _want_detail(self, now: bool = False) -> None:
        """Zoomed in further than the preview has pixels for: use the full picture, if nothing is changed."""
        if (self.canvas.scale <= 1.0 or self._plain is None or self.info is None or self.canvas.crop is not None
                or self.edits != self.saved or self.tone != Tone()):
            return
        if self._full is not None:
            curves = prefs.tables()
            if curves is None:
                self._draw_detail(self._full)
            elif self._mapped and self._mapped[0] is curves:
                self._draw_detail(self._mapped[1])
            else:
                self._map_full(curves)
            return
        wide = self.canvas.target().width() * self.devicePixelRatioF()
        if self._full_wanted or wide <= self._plain.width():
            return
        if self.canvas.zoomed_to is None and not now:       # not asked for: wait until the picture is really looked at
            return self._detail_due.start()
        self._full_wanted = True                # asked once; without it the preview is shown larger
        info, c, ticket, saved = self.info, self.client, self._ticket, self.saved
        edited = bool(self.info.get("isEdited")) or saved != Edits()

        def done(image):
            if ticket != self._ticket or saved != self.saved or self._plain is None:
                return
            same = self._plain.width() * image.height() / (self._plain.height() * image.width())
            if image.width() > self._plain.width() and abs(same - 1) < SAME_SHAPE:
                self._full = image
                self._want_detail()
        self.details.run(lambda: render.largest(c, info, edited) if ticket == self._ticket else None, done,
                         lambda _exc: None, quiet=True)

    def _draw_detail(self, image: QImage) -> None:
        if self.canvas.detail is None:
            self.canvas.detail = image
            self.canvas.update()

    def _map_full(self, curves) -> None:
        """The full picture in the display gamma. One at a time; if the gamma moves on meanwhile, once more."""
        if self._mapping:
            return
        self._mapping, full = True, self._full

        def done(image):
            self._mapping = False
            if full is self._full:
                self._mapped = curves, image
            self._want_detail()

        def failed(_exc):
            self._mapping = False
        self.tasks.run(lambda: prefs.shown_with(full, curves), done, failed)

    def display_changed(self) -> None:
        """The display gamma changed."""
        self.canvas.detail = None
        self._draw_tone()
        self.faces.set_picture(self._plain)
        self._want_detail()

    def redraw_thumbs(self) -> None:
        self._fill_film()
        self.faces.fetch_thumbs()
        self._tiles_due.start()

    # ---- moving around
    def set_client(self, client, relay) -> None:
        self.client, self.relay = client, relay
        self.ahead.set_client(client)
        self._new_people = {}
        self.loose = bool(client and getattr(client, "is_loose", False))       # nothing that has to be remembered about it
        for w in (self.b_star, self.b_label, self.people_title, self.faces, self.b_person, self.caption_box):
            w.setHidden(self.loose)

    def stand_alone(self) -> None:
        self.alone = True
        self.b_leave.setText(tr("Lu&kk"))
        self.b_leave.set_glyph("close")
        self.b_leave.setToolTip(tr("Lukk (Esc)"))

    def open(self, pos: tuple[int, int]) -> None:
        self.pos = pos
        self._set_editing(False)
        self.setFocus()
        self.canvas.zoomed_to = None
        self._show()

    def step(self, n: int) -> None:
        if self.pos is None or not self._may_leave():
            return
        pos = self.box.step(self.pos, n)
        if pos:
            self.pos, self._way = pos, 1 if n > 0 else -1
            self._show()

    def refresh_star(self) -> None:
        on = bool(self.asset and self.asset.favorite)
        self.b_star.set_glyph("star_fill" if on else "star")
        self.b_star.setAccessibleName(tr("Fjern stjerne") if on else tr("Sett stjerne"))
        what = self.b_star.accessibleName()
        self.b_star.setToolTip(tr("{what} (Shift+mellomrom)", what=what))

    def refresh_labels(self, ids: set[str]) -> None:
        a, c, ticket = self.asset, self.client, self._ticket
        if not a or a.id not in ids or not self.isVisible():
            return

        def done(info):
            if ticket == self._ticket and self.info:
                self.info["tags"] = info.get("tags")
                self.facts.show_facts(describe(self.info))
        self.tasks.run(lambda: c.asset(a.id), done, lambda _exc: None)

    def moved(self) -> None:
        """Pictures were removed around the open one: same picture, new place."""
        pos = self.box.find(self.asset.id) if self.asset else None
        if pos:
            self.pos = pos
            self._pos_word()
            self._fill_film()

    def leave(self) -> None:
        if self._may_leave():
            self.stop()
            self.closed.emit()

    def stop(self) -> None:
        self._ticket += 1
        self._end_movie()
        self.facts.stop()                         # or an excerpt is still fetching when the atlas closes
        if self.player:
            self.player.stop()
            self.player.setSource(QUrl())

    def _section_ready(self) -> None:
        if self.isVisible() and self.pos:
            self._show() if self.asset is None else self._fill_film()

    def _fill_film(self) -> None:
        items = []
        reach = self.film.reach()
        for n in range(-reach, reach + 1):
            pos = self.box.step(self.pos, n)
            if pos:
                items.append((n, self.box.asset_at(pos)))
        self.film.show_items(items)

    def _show(self) -> None:
        self.stop()
        ticket = self._ticket
        self.canvas.crop, self.canvas.edged, self._held = None, False, None
        self.canvas.set_marking(False)
        self._set_tone(Tone())
        self.asset = a = self.box.asset_at(self.pos)
        self._pos_word()
        self.info = self._raw = self._plain = self._base = self._full = None
        self._full_wanted, self._mapped = False, None
        self.saved = self.edits = Edits()
        self._forget()
        if isinstance(self.video, Screen):
            self.video.clear()
            self.video.compare(False)
            self.video.show_edits(self.edits)
        self._raw_waiting, self._typed = [], None
        self._copying = self._saving = None
        self.caption.setText("")
        if (keys := self.window().focusWidget()) and self.facts.isAncestorOf(keys):     # what has the keys there goes away
            self.setFocus()
        self.facts.show_facts([])
        self.faces.set_picture(None)
        self.histogram.show_pixels(b"")
        self.faces.show_faces([], False)
        self.faces.local = self.local
        self.canvas.message = tr("Laster …")
        self._detail_due.stop()
        self._show_before()
        self.canvas.set_image(None, prefs.keep_zoom)
        self.canvas.whole = None
        self._fill_film()
        self._refresh()
        if a is None:
            return
        self.box.go_to(self.pos)
        thumb = self.film.thumbs.get(a.cache_key)
        if thumb:
            self.canvas.set_image(thumb.toImage(), prefs.keep_zoom)     # already in the display gamma
        c = self.client

        def info_done(result):
            if ticket != self._ticket:
                return
            self.info, items, faces = result
            self.named.emit(self.info.get("originalFileName") or "")
            w, h = original_size(self.info)
            if w and h and a.is_image:
                self.saved = self.edits = Edits.from_api(items, w, h)
            self.caption.setText((self.info.get("exifInfo") or {}).get("description") or "" if self._typed is None else self._typed)
            self.caption.setModified(self._typed is not None)
            self._typed = None
            self.facts.show_facts(describe(self.info))
            self.faces.show_faces(faces, self.writable and not self.in_trash)
            self._refresh()
            self._want_detail()
            if a.is_image:
                self._look_for_movement(a)

        def failed(exc):
            if ticket == self._ticket:
                self.canvas.message = tr("Kunne ikke hente bildet: {why}", why=explain(exc))
                self.named.emit("")
                self.canvas.update()

        def picture_done(image):
            if ticket == self._ticket:
                self._plain = image
                self.faces.set_picture(image)
                if not self._undo and self.canvas.crop is None:
                    self._present(image, keep_zoom=True)
                self._refresh()
                near = (self.box.step(self.pos, n * self._way) for n in (1, -1, 2))
                self.ahead.want([self.box.asset_at(p) for p in near if p])

        def get_info():
            info = c.asset(a.id)
            try:
                faces = c.faces(a.id)
            except ImmichError:                 # a key without access to faces can still edit
                faces = []
            return info, c.edits(a.id) if info.get("isEdited") else [], faces
        self.tasks.run(get_info, info_done, failed)
        if a.is_image:
            self.stack.setCurrentWidget(self.canvas)
            self.ahead.ask(a, picture_done, failed)
        else:
            self._play(a)

    # ---- animations
    def _look_for_movement(self, a: Asset) -> None:
        name = str(self.info.get("originalFileName") or "").lower()
        size = (self.info.get("exifInfo") or {}).get("fileSizeInByte") or 0
        if os.path.splitext(name)[1] not in MOVING or size > MOVING_MOST or self.info.get("isEdited") or self.saved != Edits():
            return
        c, ticket = self.client, self._ticket

        def load():
            data = c.original(a.id) if ticket == self._ticket else b""
            return data if render.moves(data) else b""

        def done(data):
            if not data or ticket != self._ticket or self.editing or self.unsaved:
                return
            source = QBuffer(self)
            source.setData(QByteArray(data))
            source.open(QBuffer.OpenModeFlag.ReadOnly)
            self.movie = QMovie(source, b"", self)
            source.setParent(self.movie)
            self.movie.frameChanged.connect(self._frame)
            begin = QTimer(self.movie, singleShot=True, interval=0)
            begin.timeout.connect(self.movie.start)     # not from Python, which would hold its lock while decoding
            begin.start()
        self.details.run(load, done, lambda _exc: None, quiet=True)

    def _frame(self, _n: int) -> None:
        image = self.movie.currentImage() if self.movie else None
        if image is not None and not image.isNull():
            self.canvas.set_image(prefs.shown(image), keep_zoom=True)

    def _end_movie(self) -> None:
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None

    def _stand_still(self) -> None:
        """The first picture of an animation, to be edited."""
        if self.movie:
            self._end_movie()
            if self._plain is not None:
                self._present(self._plain, keep_zoom=True)

    def _play(self, a: Asset) -> None:
        if self.player is None:
            self.player = QMediaPlayer(self)
            sound = QAudioOutput(self)
            self.volume.use(sound)
            self.player.setAudioOutput(sound)
            self.player.setVideoSink(self.video.sink) if isinstance(self.video, Screen) else self.player.setVideoOutput(self.video)
            self.player.durationChanged.connect(self.seek.setMaximum)
            self.player.durationChanged.connect(lambda _v: self._tell_time())
            self.player.positionChanged.connect(lambda v: self.seek.isSliderDown() or self.seek.setValue(v))
            self.player.positionChanged.connect(lambda _v: self._tell_time())
            self.player.playbackStateChanged.connect(lambda _s: self._play_text())
            self.player.errorOccurred.connect(self._play_error)
        self.stack.setCurrentWidget(self.video)
        self.full.over_video()
        self.player.setSource(QUrl(self.relay.url(a.id)))
        self.player.setLoops(QMediaPlayer.Loops.Infinite if prefs.loop else QMediaPlayer.Loops.Once)
        self.player.play() if prefs.autoplay else self.player.pause()       # paused, it shows the first picture

    def let_go(self, ids: set[str]) -> bool:
        """Windows cannot move a video that is open in the player. True if it was."""
        if not (self.player and self.asset and self.asset.id in ids and not self.player.source().isEmpty()):
            return False
        self.player.stop()
        self.player.setSource(QUrl())
        return True

    def play_again(self, ids: set[str]) -> None:
        if self.asset and self.asset.id in ids and self.isVisible():
            self._play(self.asset)

    def _play_error(self, code, _text: str) -> None:
        self.canvas.set_image(None)
        self.canvas.message = tr("Kunne ikke spille av videoen: {why}", why=NO_PLAY.get(code, NO_PLAY[QMediaPlayer.Error.FormatError]))
        self.stack.setCurrentWidget(self.canvas)
        self._refresh()

    def _tell_time(self) -> None:
        end = length(self.player.duration())
        now = length(self.player.position())
        text = f"{now} / {end}"
        if text != self.clock.text():
            self.clock.setText(text)
            self.clock.setMinimumWidth(self.clock.fontMetrics().horizontalAdvance(f"{end} / {end}") + 4)    # stays put

    def _play_text(self) -> None:
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.b_play.set_glyph("pause" if playing else "play")

    def _go_there(self, _how: int) -> None:
        where = self.seek.sliderPosition()
        self._let_move()
        if self.player:
            self.player.setPosition(where)

    def _let_move(self) -> None:
        """The video is wanted again, and not the picture a face was to be marked in."""
        if self._held:
            self._held = (*self._held[:2], False)
            self._mark_end()

    def _toggle_play(self) -> None:
        self._let_move()
        if self.player:
            playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            self.player.pause() if playing else self.player.play()

    def _follow(self, link: tuple) -> None:
        if link[0] == "time":
            self._let_move()
            if self.player:
                if self.player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
                    self.player.pause()         # or nothing would be shown there
                self.player.setPosition(link[1])
            return
        if self.alone:
            return self.notice.emit(tr("Dette finner du i biblioteket. Åpne ImmiCasa for å lete videre."))
        if self._may_leave():
            if link[0] not in ("spot", "moment"):               # that may be refused, and then this goes on
                self.stop()
            self.linked.emit(link)

    # ---- people
    def _mark_start(self) -> None:
        if self.canvas.marking:
            self._mark_end()
        elif self.asset and not self.asset.is_image:
            self._hold_still()
        else:
            self.canvas.set_marking(True)
        self.setFocus()

    def _hold_still(self) -> None:
        """What the video shows now, as a picture to mark a face in."""
        frame = (self.video.sink if isinstance(self.video, Screen) else self.player.videoSink()).videoFrame() if self.player else None
        image = frame.toImage() if frame and frame.isValid() else QImage()
        if image.isNull():
            return self.notice.emit(tr("Vent til videoen vises, og prøv igjen."))
        went = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.player.pause()
        self._held = image, max(0, self.player.position()), went
        self.canvas.message = ""
        self.canvas.set_image(prefs.shown(image))
        self.canvas.set_marking(True)
        self.stack.setCurrentWidget(self.canvas)

    def _mark_end(self) -> None:
        self.canvas.set_marking(False)
        if self._held:
            went, self._held = self._held[2], None
            self.canvas.set_image(None)
            self.stack.setCurrentWidget(self.video)
            if went:
                self.player.play()

    def _ask_person(self, box: QRectF, but: str = "") -> tuple[str | None, str] | None:
        """but: the name the face has now."""
        dialog, picture = PersonDialog(self, self.people, self.film.thumbs), self._held[0] if self._held else self._plain
        self._print = print_ = []               # of this frame, and no other

        def know(answer) -> None:
            print_[:], near = [answer[0]], answer[1]
            if near and isValid(dialog):
                dialog.suggest(near)
        if self.likeness and picture is not None:
            self.tasks.run(lambda: self.likeness(picture, box, but), know, lambda _exc: None, quiet=True)      # it is only a hint
        dialog.exec()
        dialog.deleteLater()
        return dialog.choice

    def _marked(self, mark: QRectF) -> None:
        a, c, ticket = self.asset, self.client, self._ticket
        picture, where = (self._held[0], {"at": self._held[1]}) if self._held else (self._plain, {})
        choice = self._ask_person(mark)
        if ticket != self._ticket:
            return
        self._mark_end()
        if not choice:
            return
        w, h = picture.width(), picture.height()
        box = (round(mark.x() * w), round(mark.y() * h), max(1, round(mark.width() * w)),
               max(1, round(mark.height() * h)))
        name, print_ = choice[1], self._print

        def add() -> None:
            person, more = self._person_id(choice), ()
            if c.is_local:
                with suppress(Exception):       # the user was quicker than the hint. Without it they are only known in this picture
                    more = print_ or [self.likeness(picture, mark)[0]]
            c.add_face(a.id, person, box, (w, h), *more, **where)
        self._change_people(add,
                            tr("La til {name} i videoen.", name=name) if where else tr("La til {name} i bildet.", name=name))

    def _name_face(self, face: dict) -> None:
        c, person, ticket = self.client, face.get("person") or {}, self._ticket
        choice = self._ask_person(face_box(face), person.get("name") or "")
        if not choice or ticket != self._ticket:
            return
        ident, name = choice
        if ident is None and person.get("id") and not person.get("name"):
            # Immich has already gathered this person's faces; naming them names all of them.
            def give_name():
                with self._people_lock:
                    known = find(c.people(hidden=True), name)
                    ident = known["id"] if known else self._new_people.get(key(name))
                    if ident is None:
                        c.name_person(person["id"], name)
                        self._new_people[key(name)] = person["id"]
                if ident and c.is_local:
                    c.join(person["id"], ident)
                elif ident:                     # someone got this name a moment ago, or is hidden
                    c.move_face(face["id"], ident)
            return self._change_people(give_name, tr("Ansiktet er nå {name}.", name=name))
        self._change_people(lambda: c.move_face(face["id"], self._person_id(choice)),
                            tr("Ansiktet er nå {name}.", name=name))

    def _remove_face(self, face: dict) -> None:
        c, name = self.client, (face.get("person") or {}).get("name") or "ansiktet"
        if self.asset and not self.asset.is_image:
            if ask(self, tr("Fjerne {name} fra videoen?", name=name), tr("Bare koblingen mellom personen og videoen fjernes. Videoen blir ikke endret."),
                   tr("Fjern fra videoen")):
                self._change_people(lambda: c.remove_face(face["id"]), tr("Fjernet {name} fra videoen.", name=name))
        elif ask(self, tr("Fjerne {name} fra bildet?", name=name), tr("Bare koblingen mellom ansiktet og dette bildet fjernes. "
               "Bildet blir ikke endret."), tr("Fjern fra bildet")):
            self._change_people(lambda: c.remove_face(face["id"]), tr("Fjernet {name} fra bildet.", name=name))

    def _set_cover(self, face: dict) -> None:
        c, person = self.client, face["person"]
        self._change_people(lambda: c.set_cover(person["id"], face["id"]), tr("{name} vises nå med dette ansiktet.", name=person["name"]), self.cover_changed)

    def _fetch_faces(self) -> None:
        a, c, ticket = self.asset, self.client, self._ticket
        self.faces.show_faces([], False)        # the old boxes no longer fit
        self.tasks.run(lambda: c.faces(a.id),
                       lambda faces: ticket == self._ticket and self.faces.show_faces(faces, self.writable),
                       lambda exc: self.notice.emit(tr("Kunne ikke hente ansiktene: {why}", why=explain(exc))))

    def _point_at(self, box: QRectF | None, name: str = "") -> None:
        same = self.edits == self.saved and not self.tone.straighten and self.tone.look not in FRAMED and self.canvas.crop is None
        self.canvas.set_focus_box(*(box, name) if same else (None, ""))

    def _over_picture(self, at: QPointF | None) -> None:
        """Who is under the mouse? The smallest frame, when one lies in another. Not while editing: it would be in the way."""
        near = [] if at is None or self.editing else [f for f in self.faces.faces if face_box(f).contains(at)]
        face = min(near, key=lambda f: face_box(f).width() * face_box(f).height(), default=None)
        self._point_at(face and face_box(face), face and ((face.get("person") or {}).get("name") or tr("Ukjent")) or "")

    def _person_id(self, choice: tuple[str | None, str]) -> str:
        """Runs in the background. A new person is only made once, even if the next step must be tried again."""
        ident, name = choice
        if ident is None:                       # the list on screen may be old, so ask the server too
            with self._people_lock:
                known = find(self.client.people(hidden=True), name)
                ident = known["id"] if known else self._new_people.get(key(name)) or self.client.create_person(name)
                self._new_people[key(name)] = ident
        return ident

    def _change_people(self, job, text: str, news=None) -> None:
        a, c, ticket = self.asset, self.client, self._ticket

        def work():
            job()
            return c.faces(a.id)

        def done(faces):
            if ticket == self._ticket:
                self.faces.show_faces(faces, self.writable)
            self.notice.emit(text)
            self.stored.emit()
            (news or self.people_changed).emit()
        self.tasks.run(work, done, lambda exc: Message.warning(self, tr("Ikke lagret"),
                                                                  tr("Endringen ble ikke lagret: {why}", why=explain(exc))))

    # ---- light and colour
    def _present(self, image: QImage, keep_zoom: bool = False) -> None:
        self._base = image
        shown = self._shown(image)
        self._shown_size = shown.size()
        self._show_before()
        self.canvas.edged = self._sheet_shown() is not None
        self.canvas.set_image(prefs.shown(laid_on(shown, self._sheet_shown())), keep_zoom)
        self._want_detail()
        self.histogram.show_pixels(render.small_pixels(shown))
        self._tiles_due.start()

    def _sheet_shown(self) -> Sheet | None:
        """Not while something in the picture is to be clicked on, or it is cropped."""
        return self.edits.sheet if self.canvas.crop is None and not self.mending else None

    def _shown(self, image: QImage) -> QImage:
        """Without what it lies on."""
        writing, level = self.mending in ("text", "draw"), self.canvas.crop is None      # crop frames the level picture
        tone = self.tone                        # a frame would move what is to be clicked on
        if self.mending and (not writing or tone.look in FRAMED):
            tone = replace(tone, look="")
        self.canvas.texts = []
        if not (self.edits.texts or self.edits.strokes):
            self._lit_up = None
            return render.toned(image, tone, straighten=level)
        if tone.look in FRAMED:
            if level:
                return render.marked(image, self.edits, tone)
            tone = replace(tone, look="")       # it would move what is drawn away from its place
        state = image.cacheKey(), tone, level   # while a text is written or dragged, only that is drawn anew
        if self._lit_up is None or self._lit_up[0] != state:
            self._lit_up = state, render.toned(image, tone, straighten=level)
        lit = self._lit_up[1]
        w, h = lit.width(), lit.height()
        edits, size, degrees = self.edits if level else replace(self.edits, crop=FULL), (image.width(), image.height()), tone.straighten / 100 * STRAIGHTEN if level else 0.0
        texts = laid(edits, size, degrees, (w, h))
        if self.mending == "text":
            self.canvas.texts = [QRectF(t.box.x() / w, t.box.y() / h, t.box.width() / w, t.box.height() / h) for t in texts]
        return lettered(drawn(lit, edits, size, degrees), texts)

    def _open_tab(self, n: int) -> None:
        if self.mending and n != (1 if self.mending == "grey" else 0):
            self._mend("")
        for i, (b, w) in enumerate(zip(self.tab_buttons, self.tabs)):
            b.setChecked(i == n)
            w.setVisible(i == n)
        self.strength_box.setVisible(bool(self.tone.look) and n == 2)
        self._tiles_due.start()

    def _picture(self) -> QImage | None:
        """What the automatic fixes look at, and the small effects are drawn on."""
        return self.video.still() if self.live else self._base

    def _draw_tiles(self) -> None:
        base = self._picture() if self.tabs[2].isVisible() else None
        if base is None or base.isNull():
            return
        small = base.scaled(160, 160, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        small = render.toned(small, replace(self.tone, look="", straighten=0))
        for kind, tile in self.looks.items():
            if tile.isHidden():
                continue
            tile.preview = QPixmap.fromImage(prefs.shown(with_effect(small, kind, 100)))
            tile.update()

    def _fill_shapes(self) -> None:
        self.shape.clear()
        self.shape.addItems([label for label, _v in SHAPES] + [decimal(f"{w:g} × {h:g}") for w, h in prefs.shapes] + [tr("Eget format …")])
        self._shape_was = 0                     # to go back to when nothing is chosen

    def _shape_chosen(self, index: int) -> None:
        image, own = self.canvas.image, index - len(SHAPES)
        if own >= len(prefs.shapes):            # the last one: another
            dialog = ShapeDialog(self)
            chosen = dialog.exec() and dialog.shape
            dialog.deleteLater()
            if self.canvas.crop is None:        # the picture went away meanwhile
                return
            if not chosen:
                self.shape.setCurrentIndex(self._shape_was)
                return self.setFocus()
            prefs.shapes = [chosen, *(s for s in prefs.shapes if s != chosen)][:SHAPES_KEPT]
            self._fill_shapes()
            self.shape.setCurrentIndex(index := len(SHAPES))
            self.shapes_changed.emit(prefs.shapes)
            own = 0
        self._shape_was = index
        if own >= 0:                            # exactly as it was given, also for a picture that lies
            wide, high = prefs.shapes[own]
            self.canvas.set_shape(wide / high)
            return self.setFocus()
        shape = SHAPES[index][1]
        if shape == 0.0:
            shape = image.width() / image.height()
        elif shape and image.width() < image.height():
            shape = 1 / shape                   # a standing picture gets a standing frame
        self.canvas.set_shape(shape)
        self.setFocus()                         # Enter and Esc belong to the frame again

    def _draw_tone(self) -> None:
        if self.showing_video:
            if isinstance(self.video, Screen):
                self.video.set_look(self.tone, prefs.tables())
                self._tiles_due.start()
        elif self._base is not None:
            self._present(self._base, keep_zoom=True)

    def _set_tone(self, tone: Tone) -> None:
        self.tone = tone
        for name, slider in self.sliders.items():
            v = getattr(tone, name)
            slider.blockSignals(True)
            slider.setValue(v)
            slider.blockSignals(False)
            self.values[name].setText(decimal(f"{v / 100 * STRAIGHTEN:+.1f}°") if v and name == "straighten"
                                      else f"{v:+d}" if v else "0")
        for kind, b in self.autos.items():
            b.setChecked(tone.auto == kind)
        for kind, b in self.looks.items():
            b.setChecked(tone.look == kind)
        self.tint_box.setVisible(tone.look in TINTED)
        for colour, b in self.tints.items():
            b.setChecked(colour == (tone.tint or TINTED.get(tone.look)))
        self.spot_hint.setVisible(tone.look in SPOTTED)
        self.canvas.pointing = tone.look in SPOTTED or bool(self.mending)
        self._redraw.start()

    def _change_tone(self, tone: Tone, slider: str = "") -> None:
        self._remember(slider)
        self._set_tone(tone)
        self._refresh()

    def _slid(self, name: str, value: int) -> None:
        self._change_tone(replace(self.tone, **{name: value}), name)

    def _auto(self, kind: str) -> None:
        kind = "" if self.tone.auto == kind else kind
        base = self._picture()
        if base is not None and not base.isNull():
            self._change_tone(self.tone.with_auto(kind, render.small_pixels(base)))

    def _look(self, kind: str) -> None:
        self._change_tone(replace(self.tone, look="" if self.tone.look == kind else kind, strength=100, tint="", spot=Tone().spot))

    def _show_setups(self) -> None:
        menu = Menu(self)
        for name, saved in prefs.setups.items():
            menu.addAction(name.replace("&", "&&"), lambda t=saved: self._use_setup(t))
        if prefs.setups:
            menu.addSeparator()
        keep = menu.addAction(tr("&Lagre dette oppsettet …"), self._keep_setup)
        keep.setEnabled(bool(as_setup(self.tone)))
        if not keep.isEnabled():
            keep.setText(tr("&Lagre dette oppsettet … (velg lys eller effekt først)"))
        if prefs.setups:
            gone = menu.addMenu(tr("&Slett oppsett"))
            for name in prefs.setups:
                gone.addAction(name.replace("&", "&&"), lambda n=name: self._drop_setup(n))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.b_setups.mapToGlobal(QPoint(0, self.b_setups.height())))

    def _drop_setup(self, name: str) -> None:
        if ask(self, tr("Slette oppsettet «{name}»?", name=name), tr("Bildene du har brukt det på, endres ikke."), tr("Slett"), glyph="trash"):
            self.setup_changed.emit(name, None)

    def _use_setup(self, saved: Tone) -> None:
        if self.showing_video and saved.look not in LIVE:
            saved = replace(saved, look="", strength=100, tint="")
        tone = replace(saved, straighten=self.tone.straighten, spot=self.tone.spot, auto="", grey=self.tone.grey)
        base = self._picture() if saved.auto else None
        if base is not None and not base.isNull():          # found anew: this picture has other colours
            tone = tone.with_auto(saved.auto, render.small_pixels(base))
        self._change_tone(tone)

    def _keep_setup(self) -> None:
        dialog = SetupDialog(self.window(), prefs.setups)
        if dialog.exec():
            self.setup_changed.emit(dialog.name, as_setup(self.tone))
        dialog.deleteLater()

    def _tinted(self, colour: str) -> None:
        self._change_tone(replace(self.tone, tint="" if colour == TINTED[self.tone.look] else colour))

    def _mend(self, kind: str) -> None:
        before, self.mending = self.mending, kind if self.editing and self.canvas.image is not None else ""
        if before != self.mending and (self.tone.look or self.edits.texts or self.edits.strokes or self.edits.sheet):
            self._redraw.start()
        self._stroke = None
        if "text" in (before, self.mending) and before != self.mending:
            self._text_at, self._text_new = len(self.edits.texts) - 1 if self.mending else -1, True
            self._last_slider, self.canvas.texts = "", []       # they come when it is drawn
            self._show_text()
            if self.mending:
                self.words.setFocus()
            elif (keys := self.window().focusWidget()) and self.text_box.isAncestorOf(keys):
                self.setFocus()
        self.mend_hint.setText(tr("Klikk på flekken eller ripa. Ringen må gå litt utenfor den. Esc avslutter.") if kind == "spot" else
                               tr("Klikk midt i hvert røde øye. Ringen må dekke pupillen. Esc avslutter."))
        self._show_brush()
        if self.edits.sheet and before != self.mending:     # what is shown has another size now
            self._refresh()

    def _show_brush(self) -> None:
        for kind, b in self.menders.items():
            b.setChecked(kind == self.mending)
        self.mend_box.setVisible(self.mending in ("spot", "eye"))
        self.text_box.setVisible(self.mending == "text")
        self.draw_box.setVisible(self.mending == "draw")
        self.canvas.drawing = self.mending == "draw"
        self.grey_hint.setText(tr("Klikk på noe i bildet som skal være grått eller hvitt. Esc avslutter."))
        self.grey_hint.setVisible(self.mending == "grey")
        self.canvas.pointing = bool(self.mending) or self.tone.look in SPOTTED
        self.canvas.brush = self.mend_size.value() / 1000 if self.mending in ("spot", "eye") else 0.0
        self.canvas.update()

    # ---- what the picture lies on
    def _build_sheet(self) -> None:
        self._paper = Sheet(1.0).paper          # the last one chosen
        self.sheet_shape = Choice()
        self.sheet_shape.addItems([name for name, _shape in SHEETS])
        self.sheet_shape.setAccessibleName(tr("Lerret"))
        self.sheet_shape.setToolTip(tr("Gir bildet et annet format uten å beskjære det"))
        self.sheet_shape.activated.connect(lambda n: self._lay_on(SHEETS[n][1], self._paper))
        self.sheet_box = QWidget()
        lay, colours = QVBoxLayout(self.sheet_box), QHBoxLayout()
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(6)
        colours.setSpacing(2)
        self.sheet_colours = {colour: Swatch(colour, name, lambda c=colour: self._lay_on(None, c)) for colour, name in TINTS}
        for b in self.sheet_colours.values():
            colours.addWidget(b)
        colours.addStretch()
        self.sheet_blur = Check(tr("Bildet uskarpt bak"))
        self.sheet_blur.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.sheet_blur.clicked.connect(lambda on: self._lay_on(None, "blur" if on else "#ffffff"))
        lay.addLayout(colours)
        lay.addWidget(self.sheet_blur)
        self.sheet_box.hide()

    def _lay_on(self, shape: float | None, paper: str) -> None:
        """shape: None is the one it has, and 0 takes it away."""
        self._mend("")
        self._paper = paper
        if shape is None:
            shape = self.edits.sheet.shape if self.edits.sheet else 0
        sheet = Sheet(shape, paper) if shape else None
        if sheet and self._base is not None and opening(self._shown_size, sheet)[0] == self._shown_size:
            sheet = None                        # nothing to add
        self._apply(replace(self.edits, sheet=sheet))
        self._show_sheet()                      # also when nothing was changed
        self.setFocus()

    def _show_sheet(self) -> None:
        sheet = self.edits.sheet
        self.sheet_shape.setCurrentIndex(next((n for n, (_name, shape) in enumerate(SHEETS) if sheet and shape == sheet.shape), 0))
        self.sheet_box.setVisible(sheet is not None)
        for colour, b in self.sheet_colours.items():
            b.setChecked(bool(sheet) and sheet.paper == colour)
        self.sheet_blur.setChecked(bool(sheet) and sheet.paper == "blur")

    # ---- drawing on the picture
    def _build_drawing(self) -> None:
        self._crayon = Stroke("pen", (), DRAW_SIZE / 1000, "#c0392b")       # what the next one will look like
        self._stroke: QPointF | None = None     # where the one that is being drawn began
        self._stroke_there = False              # it is in the picture already
        self.draw_box = QWidget()
        whole = QVBoxLayout(self.draw_box)
        whole.setContentsMargins(0, 0, 0, 8)
        whole.setSpacing(6)
        above, lay = QVBoxLayout(), QVBoxLayout()
        for part in (above, lay):
            part.setContentsMargins(12, 0, 12, 0)
            part.setSpacing(6)
        hint = QLabel(tr("Dra i bildet for å tegne. Hold Shift for rette linjer, kvadrater og sirkler. Esc avslutter."), wordWrap=True)
        hint.setProperty("muted", True)
        above.addWidget(hint)
        kinds, colours = QHBoxLayout(), QHBoxLayout()
        for row in (kinds, colours):
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(2)
        kinds.setContentsMargins(4, 0, 0, 0)    # the icons have air of their own
        kinds.setSpacing(0)
        self.draw_kinds = {kind: Button(kind, "", tip, lambda k=kind: self._draw_with(kind=k)) for kind, tip in (
            ("pen", tr("Penn")), ("marker", tr("Merketusj")), ("line", tr("Linje")), ("arrow", tr("Pil")), ("box", tr("Rektangel")), ("ring", tr("Sirkel")))}
        for b in self.draw_kinds.values():
            b.setCheckable(True)
            kinds.addWidget(b)
        self.draw_colours = {colour: Swatch(colour, name, lambda c=colour: self._draw_with(colour=c)) for colour, name in TINTS}
        for b in self.draw_colours.values():
            colours.addWidget(b)
        for row in (kinds, colours):
            row.addStretch()
        self.draw_size = Slider(Qt.Orientation.Horizontal, minimum=DRAW_LEAST, maximum=DRAW_MOST, value=DRAW_SIZE)
        self.draw_size.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.draw_size.setAccessibleName(tr("Tykkelse"))
        self.draw_size.valueChanged.connect(lambda v: self._draw_with(width=v / 1000))
        for part in (above, kinds, lay):
            whole.addLayout(part)
        lay.addWidget(QLabel(tr("Tykkelse")))
        lay.addWidget(self.draw_size)
        lay.addLayout(colours)
        self._draw_with()
        self.draw_box.hide()

    def _draw_with(self, **changes) -> None:
        self._crayon = replace(self._crayon, **changes)
        for kind, b in self.draw_kinds.items():
            b.setChecked(kind == self._crayon.kind)
        for colour, b in self.draw_colours.items():
            b.setChecked(colour == self._crayon.colour)

    def _draw_on(self, at: QPointF, begins: bool) -> None:
        if self.mending != "draw" or self._base is None or self.storing:
            return
        free = self._crayon.kind in ("pen", "marker")
        if begins:
            self._stroke, self._stroke_there = at, False
        if self._stroke is None:                # undone, or ended with Esc, while the button is down
            return
        size, strokes = (self._base.width(), self._base.height()), self.edits.strokes
        longest = max(size) / max(1.0, self.canvas.scale)       # as far on the screen when zoomed in
        if free:
            points = strokes[-1].points if self._stroke_there else ()
            new = self._original_place(at)
            if points:
                was = self.edits.ahead(*points[-1])
                now = self.edits.ahead(*new)
                if math.hypot((now[0] - was[0]) * size[0], (now[1] - was[1]) * size[1]) < DRAW_STEP * longest:
                    return
            points += (new,)
        else:
            if not self._stroke_there and math.hypot((at.x() - self._stroke.x()) * size[0], (at.y() - self._stroke.y()) * size[1]) < DRAW_SHORT * longest:
                return
            even = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
            points = tuple(self._original_place(p) for p in corners(self._crayon.kind, self._stroke, at, size, even))
        first = not self._stroke_there
        if first:
            self._remember()
        self._stroke_there = True
        self.edits = replace(self.edits, strokes=(strokes if first else strokes[:-1]) + (replace(self._crayon, points=points),))
        self._redraw.start()
        if first:
            self._refresh()

    def _drew(self) -> None:
        began, self._stroke = self._stroke, None
        if began is None or not self._stroke_there or self._crayon.kind in ("pen", "marker") or self.storing or not self._undo:
            return
        (x, y), (x2, y2) = self.edits.ahead(*self.edits.strokes[-1].points[0]), self.edits.ahead(*self.edits.strokes[-1].points[1 if self._crayon.kind in ("line", "arrow") else 2])
        w, h = self._base.width(), self._base.height()
        if math.hypot((x2 - x) * w, (y2 - y) * h) < DRAW_SHORT * max(w, h) / max(1.0, self.canvas.scale):
            self._apply(self._undo.pop()[0], remember=False)    # dragged back to where it began: never mind
            self._refresh()

    # ---- text on the picture
    def _build_text(self) -> None:
        self._pen = Text("", 0.5, 0.5, TEXT_SIZE / 1000, TEXT_FONTS[0])    # what is written now, or what the next one will look like
        self._text_at = -1                      # which of the texts that is. -1: nothing is written yet
        self._text_new = True                   # nobody has said where the next one goes
        self._text_grip = QPointF()             # from where it is held to the middle of it
        self._lit_up = None
        self.text_box = Pen()
        lay = QVBoxLayout(self.text_box)
        lay.setContentsMargins(12, 0, 12, 8)
        lay.setSpacing(6)
        hint = QLabel(tr("Dra teksten dit den skal være. Klikk et annet sted for å skrive en til. Esc avslutter."), wordWrap=True)
        hint.setProperty("muted", True)
        self.words = Lines()
        self.words.setPlaceholderText(tr("Skriv teksten her"))
        self.words.setAccessibleName(tr("Tekst på bildet"))
        self.words.setFixedHeight(72)
        self.words.textChanged.connect(lambda: self._write(words=self.words.toPlainText()))
        there = set(QFontDatabase.families())
        self.text_font = Choice()
        self.text_font.addItems([f for f in TEXT_FONTS if f in there] or [font().family()])
        self.text_font.setAccessibleName(tr("Skrift"))
        self.text_font.activated.connect(lambda _n: self._write(font=self.text_font.currentText()))
        self.text_style = Choice()
        self.text_styles = {"shadow": tr("Med skygge"), "outline": tr("Med omriss"), "box": tr("Med bakgrunn"), "plain": tr("Bare tekst")}
        self.text_style.addItems(list(self.text_styles.values()))
        self.text_style.setAccessibleName(tr("Utseende"))
        self.text_style.activated.connect(lambda n: self._write(style=list(self.text_styles)[n]))
        self.text_size = Slider(Qt.Orientation.Horizontal, minimum=TEXT_LEAST, maximum=TEXT_MOST, value=TEXT_SIZE)
        self.text_size.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.text_size.setAccessibleName(tr("Størrelse"))
        self.text_size.valueChanged.connect(lambda v: self._write(size=v / 1000))
        self.text_strength = Slider(Qt.Orientation.Horizontal, minimum=TEXT_FAINT, maximum=100, value=100)
        self.text_strength.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.text_strength.setAccessibleName(tr("Styrke"))
        self.text_strength.setToolTip(tr("Lavere lar bildet skinne gjennom, som et vannmerke"))
        self.text_strength.valueChanged.connect(lambda v: self._write(strength=v))
        colours = QHBoxLayout()
        colours.setContentsMargins(0, 0, 0, 0)
        colours.setSpacing(2)
        self.text_colours = {colour: Swatch(colour, name, lambda c=colour: self._write(colour=c)) for colour, name in TINTS}
        for swatch in self.text_colours.values():
            colours.addWidget(swatch)
        colours.addStretch()
        self.text_bold = Check(tr("Fet skrift"))
        self.text_bold.toggled.connect(lambda on: self._write(bold=on))
        self.b_text_gone = Button("trash", "", tr("Fjern teksten"), self._drop_text)
        for w in (self.text_font, self.text_style, self.text_bold):
            w.setFocusPolicy(Qt.FocusPolicy.TabFocus)       # after a click one goes on writing
        for part in (hint, self.words, self.text_font, self.text_style, QLabel(tr("Størrelse")), self.text_size, QLabel(tr("Styrke")), self.text_strength):
            lay.addWidget(part)
        lay.addLayout(colours)
        last = QHBoxLayout()
        last.addWidget(self.text_bold, 1)
        last.addWidget(self.b_text_gone)
        lay.addLayout(last)
        self.text_box.hide()

    def _show_text(self) -> None:
        """The chosen one in the panel, and the frame around it."""
        texts = self.edits.texts
        if not 0 <= self._text_at < len(texts):
            self._text_at = -1
        self._pen = texts[self._text_at] if self._text_at >= 0 else replace(self._pen, words="")
        parts = self.words, self.text_font, self.text_style, self.text_size, self.text_strength, self.text_bold
        for w in parts:
            w.blockSignals(True)
        if self.words.toPlainText() != self._pen.words:
            self.words.setPlainText(self._pen.words)
            self.words.moveCursor(QTextCursor.MoveOperation.End)
        self.text_font.setCurrentText(self._pen.font)
        self.text_style.setCurrentIndex(list(self.text_styles).index(self._pen.style))
        self.text_size.setValue(round(self._pen.size * 1000))
        self.text_strength.setValue(self._pen.strength)
        self.text_bold.setChecked(self._pen.bold)
        for w in parts:
            w.blockSignals(False)
        for colour, b in self.text_colours.items():
            b.setChecked(colour == self._pen.colour)
        self.b_text_gone.setEnabled(self._text_at >= 0)
        self.canvas.text_on = self._text_at if self.mending == "text" else -1
        self.canvas.update()

    def _original_place(self, at: QPointF) -> tuple[float, float]:
        """From a place in the picture as it is seen."""
        degrees = self.tone.straighten / 100 * STRAIGHTEN
        w, h = self._base.width(), self._base.height()
        shrink = render.level_shrink(w, h, degrees)
        return mend.place(at, (max(1, int(w * shrink)), max(1, int(h * shrink))), degrees, shrink, self.edits)

    def _write(self, at_once: bool = False, **changes) -> None:
        """at_once: a step of its own to undo."""
        if self.mending != "text" or self._base is None or self.storing:
            return self._show_text()
        was, texts = self._pen, list(self.edits.texts)
        place = self._text_at if self._text_at >= 0 else len(texts)
        self._pen = replace(was, **changes)
        if self._text_at < 0:
            if not self._pen.words.strip():     # how the next one will look
                return self._show_text() if "words" not in changes else None
            if not was.words.strip() and self._text_new:
                x, y = self._original_place(QPointF(*TEXT_PLACE))
                self._pen = replace(self._pen, x=x, y=y)
            self._text_at = len(texts)
            texts.append(self._pen)
        elif self._pen.words.strip():
            texts[self._text_at] = self._pen
        else:                                   # taken away, but one may go on writing in the same place
            del texts[self._text_at]
            self._text_at, self._text_new = -1, False
        if tuple(texts) != self.edits.texts:
            self._remember("" if at_once else f"text {place} {' '.join(changes)}")
            self._apply(replace(self.edits, texts=tuple(texts)), remember=False)

    def _drop_text(self) -> None:
        if self._text_at >= 0:
            self._write(at_once=True, words="")
            self._show_text()
            self.words.setFocus()

    def _take_text(self, n: int, at: QPointF) -> None:
        self._text_at = n
        self._last_slider = ""
        self._show_text()
        box = self.canvas.texts[n]
        self._text_grip = box.center() - at
        self.words.setFocus()

    def _move_text(self, at: QPointF) -> None:
        at += self._text_grip
        x, y = self._original_place(QPointF(min(1.0, max(0.0, at.x())), min(1.0, max(0.0, at.y()))))
        self._write(x=x, y=y)

    def _text_here(self, at: QPointF) -> None:
        """A click where there is no text: the next one goes there."""
        x, y = self._original_place(at)
        self._text_at, self._text_new = -1, False
        self._pen = replace(self._pen, words="", x=x, y=y)
        self._show_text()
        self.words.setFocus()

    def _make_grey(self, at: QPointF) -> None:
        if self._base is None or self.storing:
            return
        seen = render.toned(self._base, Tone(straighten=self.tone.straighten))
        w, h = seen.width(), seen.height()
        far = max(1, round(GREY_REACH * max(w, h)))
        spot = QRect(round(at.x() * w) - far, round(at.y() * h) - far, 2 * far + 1, 2 * far + 1).intersected(seen.rect())
        if spot.isEmpty():
            return
        rgbx = render.small_pixels(seen.copy(spot))
        colour = [sum(rgbx[c::4]) / len(rgbx[c::4]) for c in range(3)]
        if max(colour) < GREY_DARK:
            return self.grey_hint.setText(tr("Der er det for mørkt til å se fargen. Prøv et lysere sted."))
        self._mend("")
        self._change_tone(self.tone.with_grey(*colour))

    def _put_right(self, at: QPointF) -> None:
        kind, image = self.mending, self.canvas.image
        shown, size = (image.width(), image.height()), self.mend_size.value() / 1000

        def draw() -> None:
            if self.storing or self._raw is None or self.mending != kind:
                return
            degrees = self.tone.straighten / 100 * STRAIGHTEN
            turned = self._raw.size() if self.edits.angle % 180 == 0 else self._raw.size().transposed()
            left, top, right, bottom = self.edits.shown_crop()
            wide, high = max(1, turned.width() * (right - left)), max(1, turned.height() * (bottom - top))
            shrink = render.level_shrink(wide, high, degrees)
            x, y = mend.place(at, shown, degrees, shrink, self.edits)
            r = size * shrink * max(wide, high) / max(turned.width(), turned.height())
            new = mend.spot(mend.mended(self._raw, self.edits.mends), x, y, r) if kind == "spot" else Mend(kind, x, y, r)
            self._apply(replace(self.edits, mends=(*self.edits.mends, new)))
        self._with_raw(draw)

    def _pointed(self, at: QPointF) -> None:
        if self.mending == "grey":
            return self._make_grey(at)
        if self.mending == "text":
            return self._text_here(at) if self._base is not None and not self.storing else None
        if self.mending:
            return self._put_right(at)
        if self.editing and self.tone.look in SPOTTED and not self.storing:
            if sheet := self._sheet_shown():
                room = seen_opening(self._shown_size, sheet)
                at = QPointF((at.x() - room.x()) / room.width(), (at.y() - room.y()) / room.height())
            if 0 <= at.x() <= 1 and 0 <= at.y() <= 1:
                self._change_tone(replace(self.tone, spot=(at.x(), at.y())))

    def _carry(self) -> None:
        """Light, colour and effect, but not what belongs to this picture alone."""
        if self.asset and not self.asset.is_image:
            return
        tone = replace(self.tone, straighten=0, levels=None, spot=Tone().spot)
        if self.info and tone != Tone():
            self.carried.emit(self.info["originalFileName"], tone)

    # ---- undo, for everything in the panel
    def _remember(self, slider: str = "") -> None:
        """Keep the state before a change. One slider moved many times is one change."""
        if not slider or slider != self._last_slider:
            self._undo.append((self.edits, self.tone))
        self._last_slider = slider
        self._redo.clear()

    def _forget(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._last_slider = ""
        self._mend("")

    def _go(self, source: list, back: list) -> None:
        if source and self.canvas.crop is None and not self.storing:
            back.append((self.edits, self.tone))
            edits, tone = source.pop()
            was, now = self.edits.texts, edits.texts
            self._stroke = None
            self._last_slider = ""
            self._set_tone(tone)
            self._apply(edits, remember=False)
            if self.mending == "text" and was != now:       # the one it was about
                self._text_at = next((n for n, t in enumerate(now) if was[n:n + 1] != (t,)), -1)
                self._show_text()
            self._refresh()

    def _undo_one(self) -> None:
        self._go(self._undo, self._redo)

    def _redo_one(self) -> None:
        self._go(self._redo, self._undo)

    def _original(self) -> None:
        self._remember()
        self._set_tone(Tone())
        self._apply(Edits(), remember=False)
        self._refresh()

    def _save_copy(self, then=None, over: bool = False) -> None:
        """over: in the place of the picture."""
        if self.mending == "text":              # what is typed from now on would be lost
            self._mend("")
        self._copying = self.edits, self.tone
        if then:
            self._when_copied.append(then)
        self._send_copy(self.client, self.info, self._copying, self._ticket, over)
        self._refresh()

    def _save(self, then=None) -> None:
        """On the picture itself."""
        self._save_copy(then, over=True) if self._lit or self.local else self._save_edits(then)

    def _send_copy(self, c, info: dict, state: tuple[Edits, Tone], ticket: int, over: bool) -> None:
        self._copies += 1
        if over:
            self._changing.add(info["id"])

        def here() -> bool:
            return ticket == self._ticket and self._copying == state

        def done(result):
            self._copies -= 1
            self._changing.discard(info["id"])
            swapped = over and result.new
            if here() and swapped:
                self._copying = None            # what is on screen is what the picture is now
                self.saved, self.tone = self.edits, Tone()
                self._forget()
            elif here():
                self._copying = None
                self.edits = self.saved         # the original stays as it was
                self._forget()
                self._set_tone(Tone())
                if self._plain is not None:
                    self._present(self._plain)
            self._refresh()
            self.stored.emit()
            self.notice.emit(result.text if over else str(result))
            if swapped:
                self.replaced.emit(result)
            else:
                self.copied.emit()
            self._arrived()

        def failed(exc):
            self._copies -= 1
            self._changing.discard(info["id"])
            if here():                          # everything is still on screen
                self._copying = None
                self._when_copied = []
                self._set_editing(True)
                return self._save_failed(exc)
            self._refresh()
            # The user has moved on, so the changes only exist here.
            if ask(self, tr("Endringene ble ikke lagret") if over else tr("Kopien ble ikke lagret"), f"{tr('«{name}»', name=info['originalFileName'])}: {explain(exc)}", tr("Prøv igjen"), glyph="refresh"):
                self._send_copy(c, info, state, ticket, over)
            elif not self._copies:
                self._when_copied = []
        self.notice.emit(tr("Lagrer i full størrelse …") if over else tr("Lagrer kopien i full størrelse …"))
        self.tasks.run(lambda: (render.save_over if over else render.save_copy)(c, info, *state), done, failed)

    def _bring_back(self) -> None:
        c, i = self.client, self.asset.id
        self._anew(lambda: c.bring_back(i), tr("Originalen er tilbake. Det redigerte bildet ligger i papirkurven."), tr("Originalen ble ikke hentet"))

    def _anew(self, change, said: str, sorry: str) -> None:
        """change: gives the file on the PC new contents. The picture is shown as it is then."""
        a, c, ticket = self.asset, self.client, self._ticket
        self._copying = self.edits, self.tone   # nothing is changed meanwhile
        self._copies += 1
        self._changing.add(a.id)

        def work():
            change()
            return render.Over(a.id, a.id, c.asset(a.id), render.decode(c.thumbnail(a.id, "preview")))

        def ended():
            self._copies -= 1
            self._changing.discard(a.id)
            if ticket == self._ticket:
                self._copying = None
            self._refresh()

        def done(result):
            ended()
            self.stored.emit()
            self.notice.emit(said)
            self.replaced.emit(result)
            self._arrived()

        def failed(exc):
            ended()
            self._when_copied = []
            Message.warning(self, sorry, explain(exc))
        self.tasks.run(work, done, failed)
        self._refresh()

    def _show_exif(self) -> None:
        """All of it, and changes where they can be made: in a JPEG or PNG in the library on this PC."""
        a, c, name = self.asset, self.client, str((self.info or {}).get("originalFileName") or "")
        if not a or not self.info:
            return
        self._save_caption()
        why_not = (tr("Bildet ligger på Immich-serveren, der filen ikke kan endres. Dato, sted og bildetekst endrer du i appen.") if not self.local else
                   tr("Legg til mappen i biblioteket for å endre EXIF-data.") if self.loose or not self.writable else
                   tr("EXIF-data kan bare endres i JPEG og PNG.") if os.path.splitext(name)[1].lower() not in REPLACED else "")
        dialog = ExifDialog(self, self.tasks, lambda: c.original(a.id), name, why_not)
        yes, wanted = dialog.exec(), dialog.wanted
        dialog.deleteLater()
        if yes and wanted and a is self.asset and c is self.client:
            self._anew(lambda: c.write_tags(a.id, wanted), tr("EXIF-data er lagret. Originalen er tatt vare på."), tr("EXIF-data ble ikke lagret"))

    def swapped(self, result: render.Over) -> None:
        """The picture has got new contents, and perhaps another id. The list knows already."""
        self.ahead.forget(result.old)
        a = self.asset
        if not a or a.id != result.new:
            return
        if result.preview is not None:
            self.ahead.keep(a, result.preview)
        typed = self.caption.text() if self.caption.isModified() else None
        self._show()
        self._typed = typed                     # a caption that was begun meanwhile

    @property
    def _lit(self) -> bool:
        """Something Immich cannot keep as an edit, so the picture itself becomes another."""
        return self.tone != Tone() or bool(self.edits.mends or self.edits.texts or self.edits.strokes or self.edits.sheet)

    def _only_copy(self) -> str:
        """Why what has been done here cannot be saved on the picture itself."""
        return "" if not self.info or not self._lit and not self.local else render.why_not_over(self.client, self.info)

    @property
    def half_done(self) -> bool:
        """Whether there is something here that would be lost if the picture was shown anew."""
        return self.unsaved or self.storing or self.caption.isModified() or self.canvas.crop is not None or self.canvas.marking

    def changing(self, items) -> int:
        """How many of these are being saved over now."""
        return sum(a.id in self._changing for a in items)

    def busy(self, then) -> bool:
        """True while something is being saved; `then` is called when all of it has arrived."""
        waiting = bool(self._copies or self._saves)
        if waiting and then not in self._when_copied:
            self._when_copied.append(then)
        return waiting

    def _arrived(self) -> None:
        if not self._copies and not self._saves:
            waiting, self._when_copied = self._when_copied, []
            for job in waiting:
                job()

    @property
    def unsaved(self) -> bool:
        if self.asset and not self.asset.is_image:      # only the view was changed
            return False
        state = self.edits, self.tone
        return state != (self.saved, Tone()) and state not in (self._copying, (self._saving, Tone()))

    @property
    def storing(self) -> bool:
        """What is on screen is on its way to the server, so it must not change."""
        return self._copying is not None or self._saving is not None or bool(self.asset and self.asset.id in self._changing)

    # ---- editing
    @property
    def writable(self) -> bool:
        return bool(self.client and not self.client.read_only)

    @property
    def local(self) -> bool:
        """On this PC every change of the picture becomes a new file."""
        return bool(self.client and self.client.is_local)

    @property
    def in_trash(self) -> bool:
        return bool(self.box.view_data and self.box.view_data.trash)

    def _refresh(self) -> None:
        image, live = bool(self.asset and self.asset.is_image), self.live
        video = bool(self.asset) and not image
        self.b_edit.setEnabled(image or live or self.editing)
        cropping = self.canvas.crop is not None
        known = self.info is not None and all(original_size(self.info))
        whole = None
        if known:
            (w, h), (left, top, right, bottom) = original_size(self.info), self.edits.crop
            whole = max(1, round(w * (right - left))), max(1, round(h * (bottom - top)))
            if sheet := self._sheet_shown():
                turned = self.edits.angle % 180 != 0        # the sheet is as it is seen, and this is not turned yet
                there = opening(QSize(*(reversed(whole) if turned else whole)), sheet)[0]
                whole = (there.height(), there.width()) if turned else (there.width(), there.height())
        if whole != self.canvas.whole:
            self.canvas.whole = whole
            self.canvas.update()
        self.canvas.overview.follow()           # also when a tool was taken up or put away
        dirty, lit = self.edits != self.saved, self._lit
        self._show_sheet()
        ready = image and known and self._plain is not None and not self.storing
        for w in (self.sheet_shape, self.sheet_box):
            w.setEnabled(ready and not cropping)
        bent = dirty or bool(self.tone.straighten)          # not the picture the server knows
        for b in self.tools:
            b.setEnabled((image and known or live) and not cropping and not self.storing)
        for w in (*self.only_pictures, self.b_carry):
            w.setVisible(not video)
        self.b_undo.setEnabled(bool(self._undo) and not cropping and not self.storing)
        self.b_redo.setEnabled(bool(self._redo) and not cropping and not self.storing)
        self.b_carry.setEnabled(replace(self.tone, straighten=0, levels=None) != Tone() and not cropping)
        self.b_reset.setEnabled((lit or self.edits != Edits()) and not cropping and not self.storing)
        copy, only = (lit or dirty) and not cropping and not video, self._only_copy()
        self.b_save.setEnabled(copy and self.writable and known and not only and not self.in_trash and not self.storing)
        self.crop_bar.setVisible(cropping)
        self.undo_bar.setVisible(not cropping and (bool(self._undo or self._redo) or lit or self.edits != Edits()))
        self.b_save.setVisible(copy and not only)
        self.b_copy.setVisible(copy)
        self.b_back.setVisible(not (video or lit or dirty or cropping) and bool(self.info and self.info.get("kept")))
        self.b_back.setEnabled(self.writable and not self.storing)
        self.b_copy.setEnabled(self.writable and known and not self.in_trash and not self.storing)
        self.strength_box.setVisible(bool(self.tone.look) and self.tab_buttons[2].isChecked())
        for kind, tile in self.looks.items():
            tile.setVisible(not video or kind in LIVE)
        self.b_before.setEnabled((ready or live) and not cropping and (lit or dirty))
        for w in (self.b_setups, *self.autos.values(), *self.looks.values(), *self.sliders.values(), *self.menders.values()):
            w.setEnabled((ready or live) and not cropping)
        can_mark = (ready and known and not (bent or cropping) or video and self.local and self.info is not None) and self.writable and not self.in_trash
        self.b_person.setEnabled(can_mark)
        self.b_person.setToolTip(LOCKED if not self.writable else tr("Videoer i Immich får personene sine fra Immich") if video and not self.local else
                                 tr("Stopper videoen, så du kan dra en ramme rundt et ansikt og si hvem det er") if video else
                                 tr("Lagre eller angre endringene først") if bent else tr("Dra en ramme rundt et ansikt og si hvem det er"))
        self.b_label.setEnabled(self.writable and known and not self.in_trash)
        self.b_label.setToolTip(tr("Legg til eller fjern etiketter (T)") if self.writable else LOCKED)
        if self.canvas.marking and not can_mark:
            self._mark_end()
        self.refresh_star()
        self.b_trash.set_glyph("reset" if self.in_trash else "trash")
        self.b_trash.setToolTip(trash_tip(self.in_trash, self.local))
        self.hint.setText(tr("Dette endrer bare hvordan videoen vises nå. Filen blir ikke endret.") if live
                          else tr("Skrivebeskyttet: du kan prøve verktøyene, men ikke lagre.") if (dirty or lit) and not self.writable
                          else only if copy and only
                          else tr("Når du lagrer, tas originalen vare på, så du kan hente den tilbake.") if copy and self.local
                          else tr("Når du lagrer, overtar det nye bildet plassen, og det gamle legges i papirkurven i Immich.") if copy and lit
                          else tr("Originalen beholdes i Immich, så du kan angre senere.") if copy
                          else tr("Dra i rammen for å velge utsnitt.") if cropping
                          else tr("Bildet lagres. Du kan redigere videre når det er ferdig.") if self.storing else "")
        self.hint.setVisible(bool(self.hint.text()))
        self.caption.setReadOnly(not self.writable)
        self.caption_box.setVisible(not self.loose and (self.writable or bool(self.caption.text())))
        self.b_star.setEnabled(self.writable and self.asset is not None and not self.in_trash)
        self.b_exif.setVisible(not video and self.asset is not None)
        self.b_exif.setEnabled(bool(self.info) and not self.unsaved and not self.storing)
        self.b_exif.setToolTip(tr("Lagre eller angre endringene først") if self.unsaved else tr("Se alle EXIF-data i bildet, og endre dem"))
        self.b_trash.setEnabled(self.writable and self.asset is not None)
        self.b_play.setVisible(video)
        self.seek.setVisible(video)
        self.volume.setVisible(video)
        self.clock.setVisible(video)
        self.about_title.setText(tr("Om videoen") if video else tr("Om bildet"))
        self._make_room()
        self.histogram.setVisible(not video)

    def _with_raw(self, then) -> None:
        """Edits are drawn on the unedited picture, fetched once, the first time it is needed."""
        if self._raw is not None:
            return then()
        self._raw_waiting.append(then)
        if len(self._raw_waiting) > 1:
            return
        ticket, a, c = self._ticket, self.asset, self.client

        def done(image):
            if ticket == self._ticket:
                self._raw = image
                waiting, self._raw_waiting = self._raw_waiting, []
                for job in waiting:
                    job()

        def failed(exc):
            if ticket == self._ticket:          # nothing was drawn, so nothing was edited
                self._raw_waiting = []
                self.edits = self.saved
                self._forget()
                self._refresh()
                self.hint.setText(tr("Kunne ikke hente originalen: {why}", why=explain(exc)))
                self.hint.show()
        self.tasks.run(lambda: render.decode(c.thumbnail(a.id, "preview", edited=False)), done, failed)

    def _render(self, cropped: bool = True) -> QImage:
        return render.edited(self._raw, self.edits, cropped)

    def _apply(self, edits: Edits, remember: bool = True) -> None:
        if edits == self.edits or self.storing:
            return
        if remember:
            self._remember()
            if self.tone.look in SPOTTED:       # it stays on the same thing in the picture
                x, y = edits.ahead(*self.edits.behind(*self.tone.spot))
                self._set_tone(replace(self.tone, spot=(min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))))
        only = dict(mends=(), texts=(), strokes=(), sheet=None)
        same_cut = replace(edits, **only) == replace(self.edits, **only)
        only_text = same_cut and edits.mends == self.edits.mends and self._base is not None and self.canvas.crop is None
        self.edits = edits
        if self.mending == "text":
            self._show_text()
        if only_text:
            self._redraw.start()
            return self._refresh()
        if self.asset and not self.asset.is_image:
            if isinstance(self.video, Screen):
                self.video.show_edits(edits)
                self._tiles_due.start()
            return self._refresh()
        self._with_raw(lambda: self._present(self._render(cropped=self.canvas.crop is None), keep_zoom=same_cut))
        self._refresh()

    def turn(self, degrees: int) -> None:
        if self.asset and self.asset.is_image:
            self._set_editing(True)             # so that the change can be seen, undone and saved
        self._apply(self.edits.turned(degrees))

    def _crop_at_once(self) -> None:
        self._set_editing(True)
        self._crop_start()

    def _crop_start(self) -> None:
        self._mend("")
        def begin():
            if self.storing or not self.editing:    # the wait was long enough to do something else
                return
            left, top, right, bottom = self.edits.shown_crop()
            self.canvas.crop = QRectF(left, top, right - left, bottom - top)
            self._fill_shapes()
            self.shape.setCurrentIndex(0)
            self.canvas.shape = None
            self._show_before()
            self._present(self._render(cropped=False))
            self._refresh()
        self._with_raw(begin)

    def _crop_done(self) -> None:
        r = self.canvas.crop
        self.canvas.crop = None
        edits = self.edits.with_shown_crop((r.left(), r.top(), r.right(), r.bottom()))
        if edits == self.edits:
            self._present(self._render())
        self._apply(edits)
        self._refresh()

    def _crop_cancel(self) -> None:
        self.canvas.crop = None
        self._present(self._render())
        self._refresh()

    def _save_edits(self, then=None) -> None:
        a, c, edits, ticket = self.asset, self.client, self.edits, self._ticket
        items = edits.to_api(*original_size(self.info))
        self._saving = edits
        self._saves += 1
        if then:
            self._when_copied.append(then)

        def done(_):
            self._saves -= 1
            if ticket == self._ticket:
                self.saved, self._saving = edits, None
                self._forget()
                self._full, self._full_wanted, self._mapped = None, True, None      # the server needs time to draw the new one
                if self._raw is not None:       # faces and "before" belong to the picture as it is now
                    self._plain = render.edited(self._raw, edits)
                    self.faces.set_picture(self._plain)
                    self._show_before()
                self._refresh()
                self._fetch_faces()
            self.stored.emit()
            self.ahead.forget(a.id)
            QTimer.singleShot(REDRAW_MS, lambda: (self.ahead.forget(a.id), self.changed.emit(a)))
            self._arrived()

        def failed(exc):
            self._saves -= 1
            self._when_copied = []              # nobody leaves before the user has seen this
            if ticket == self._ticket:
                self._saving = None
                self._set_editing(True)         # with the buttons to try again or undo
            self._save_failed(exc)
        self.tasks.run(lambda: c.set_edits(a.id, items), done, failed)
        self._refresh()

    def _save_failed(self, exc) -> None:
        self._refresh()
        Message.warning(self, tr("Ikke lagret"), tr("Endringene ble ikke lagret: {why}", why=explain(exc)))

    def _save_caption(self) -> None:
        if not (self.asset and self.info and self.writable and self.caption.isModified()):
            return                              # only what was typed here is ever sent
        a, c, info, ticket = self.asset, self.client, self.info, self._ticket
        text = self.caption.text().strip()
        self.caption.setModified(False)

        def done(_):
            info.setdefault("exifInfo", {})["description"] = text
            self.stored.emit()

        def failed(exc):
            if ticket == self._ticket:
                self.caption.setModified(True)  # so that Enter tries again
            self._save_failed(exc)
        self.tasks.run(lambda: c.update_assets([a.id], description=text), done, failed)

    def _may_leave(self, after_save=None) -> bool:
        """after_save: called once the edits are stored; the answer is then False for now."""
        self._save_caption()
        if not self.unsaved or not self.writable:
            return True
        answer = self._ask_save()
        if answer in (QMessageBox.StandardButton.Save, QMessageBox.StandardButton.SaveAll):
            (self._save if answer == QMessageBox.StandardButton.Save else self._save_copy)(after_save)
            return after_save is None
        return answer == QMessageBox.StandardButton.Discard

    def may_close(self, close) -> bool:
        if self._copies or self._saves:         # the window waits for busy(), and the changes stay until then
            return True
        if self._may_leave(after_save=close):
            if self.unsaved:
                self._discard()
            return True
        return False

    def _ask_save(self):
        """Save is on the picture itself, and SaveAll a copy."""
        only = self._only_copy()
        return ask_save(self, tr("Lagre endringene?"), tr("Bildet har endringer som ikke er lagret.") +
                        (" " + only if only else
                         tr(" Lagrer du på bildet, tas originalen vare på.") if self.local else
                         tr(" Lagrer du på bildet, legges det gamle i papirkurven i Immich.") if self._lit else
                         tr(" Originalen beholdes i Immich.")), not only)

    def focusNextPrevChild(self, forward: bool) -> bool:
        if self.full.on:
            self.full.by_keys()
        return super().focusNextPrevChild(forward)

    def go_back(self) -> None:
        """One step: out of what one is doing, then out of the full screen or the editing, then to the library."""
        if self.mending:
            return self._mend("")
        if self.canvas.marking:
            self._mark_end()
        elif self.full.on:
            self.leave_full()
        elif self.canvas.crop is not None:
            self._crop_cancel()
        elif self.editing:
            self.toggle_editing()
        else:
            self.leave()

    def contextMenuEvent(self, e) -> None:
        by_mouse = e.reason() == e.Reason.Mouse
        if (not self.asset or self.editing or self.in_trash or self.full.on or by_mouse and (
                prefs.area == "right" or not self.showing_video and not self.canvas.target().contains(QPointF(self.canvas.mapFrom(self, e.pos()))))):
            return super().contextMenuEvent(e)
        menu, asset, canvas = Menu(self), self.asset, self.canvas
        wish = lambda what: lambda: self.chosen.emit(what, asset)

        def add(glyph, text, slot, on=True) -> None:
            menu.addAction(icon(glyph), text, slot).setEnabled(bool(on))
        add("full", tr("F&ullskjerm\tF11"), self.toggle_full)
        add("slides", tr("L&ysbilder herfra"), self.slideshow_wanted.emit)
        if asset.is_image:
            add("whole", tr("&Hele bildet"), lambda: canvas.show_scale(1.0), canvas.scale != 1.0)
            add("actual", tr("Fak&tisk størrelse (100 %)"), lambda: canvas.show_scale(canvas.real), canvas.real)
            menu.addSeparator()
            add("crop", tr("&Beskjær"), self._crop_at_once, self.b_crop.isEnabled())
        else:
            menu.addSeparator()
        if asset.is_image or self.live:
            add("turn_left", tr("&Roter mot venstre\tCtrl+Shift+R"), lambda: self.turn(270), self.b_left.isEnabled())
            add("turn", tr("R&oter mot høyre\tCtrl+R"), lambda: self.turn(90), self.b_right.isEnabled())
        menu.addSeparator()
        add("duplicates", tr("Kop&ier\tCtrl+C"), wish("copy"), self.local or asset.is_image)
        add("export", tr("E&ksporter …\tCtrl+Shift+S"), wish("export"))
        if not self.alone:                      # the library is not open there
            add("album", tr("&Legg i album …"), wish("album"), self.writable)
        if not self.local and not self.alone:
            add("lock", tr("Flytt til l&åst mappe …"), wish("lock"), self.writable)
        if asset.is_image:
            add("print", tr("&Skriv ut …\tCtrl+P"), wish("print"))
        if self.local:
            add("folder", tr("Flytt til m&appe …"), wish("move"))
            add("letters", tr("Gi &nytt navn …\tF2"), wish("rename"))
        if not self.alone:
            add("year", tr("&Endre dato …"), lambda: self._follow(("moment", None, "")))
        add("trash", tr("&Papirkurv\tDelete"), wish("trash"), self.b_trash.isEnabled())
        menu.addSeparator()
        if self.local:
            add("open", tr("&Åpne med …"), wish("open"))
            add("folder", tr("&Vis i Utforsker"), wish("show"))
            add("file", tr("E&genskaper"), wish("properties"))
            menu.addSeparator()
        for glyph, text, kind in () if self.alone else (("search", tr("&Finn like bilder"), "alike"), ("today", tr("Sa&mme dag hvert år"), "yearly")):
            add(glyph, text, lambda k=kind: self._follow((k, asset, "")))
        menu.exec(e.globalPos())
        menu.deleteLater()

    def keyPressEvent(self, e) -> None:
        K, ctrl = Qt.Key, bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        cropping = self.canvas.crop is not None
        if e.key() == K.Key_F11:
            self.toggle_full()
        elif e.key() == K.Key_Escape:
            self.go_back()
        elif cropping:
            if e.key() in (K.Key_Return, K.Key_Enter):
                self._crop_done()
        elif prefs.step_for(e):
            self.step(prefs.step_for(e))
        elif ctrl and e.key() == K.Key_R and self.b_left.isEnabled():
            self.turn(270 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 90)
        elif e.key() in (K.Key_Up, K.Key_Down) and self.showing_video:
            self.volume.step(1 if e.key() == K.Key_Up else -1)
        elif e.key() == K.Key_M and not ctrl and self.showing_video:
            self.volume.toggle()
        elif ctrl and e.key() == K.Key_C and self.asset and not self.in_trash and (self.local or self.asset.is_image):
            self.chosen.emit("copy", self.asset)
        elif e.key() == K.Key_F2 and self.asset and self.local and not self.editing:
            self.chosen.emit("rename", self.asset)
        elif e.key() == K.Key_E and not ctrl:
            self.toggle_editing()
        elif e.key() == K.Key_T and not ctrl:
            self.b_label.click()                # does nothing while it is disabled
        elif e.key() == K.Key_I and not ctrl:
            self.b_about.click()
        elif ctrl and e.key() == K.Key_Z:
            (self._redo_one if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else self._undo_one)()
        elif ctrl and e.key() == K.Key_Y:
            self._redo_one()
        elif e.key() == K.Key_Space and e.modifiers() & Qt.KeyboardModifier.ShiftModifier and self.b_star.isEnabled() and self.asset:
            self.star_wanted.emit(self.asset)
        elif e.key() == K.Key_Space and self.asset and not self.asset.is_image:
            if not e.isAutoRepeat():            # held down it would flicker between the two
                self._toggle_play()
        elif e.key() == K.Key_Space and self.asset:
            self.step(1)
        elif e.key() == K.Key_Delete and self.asset and not self.in_trash:
            self.trash_wanted.emit(self.asset)
        else:
            super().keyPressEvent(e)
