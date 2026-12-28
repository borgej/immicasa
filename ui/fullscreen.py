"""Nothing but the picture. The film strip, the facts and the buttons slide in when the mouse goes to their edge."""

from __future__ import annotations

import time

from PySide6.QtCore import QByteArray, QEasingCurve, QObject, QPoint, QPropertyAnimation, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QBoxLayout, QLineEdit, QPlainTextEdit, QWidget

from core.config import FULL_EDGE, FULL_LOOK_MS, FULL_REST_S, FULL_SLIDE_MS
from ui import prefs
from ui.activity import still
from ui.glass import EDGE


class FullScreen(QObject):
    came = Signal()                             # something has slid in, as wide as the screen

    def __init__(self, viewer: QWidget, *homes: tuple[QWidget, QBoxLayout, int]):
        """homes: what lies at the top, at the bottom and to the right, and where in which layout it belongs."""
        super().__init__(viewer)
        self.on = False
        self.pinned = False                     # the facts stay (I)
        self._viewer, self._homes = viewer, homes
        self._top, self._bottom, self._about = (home[0] for home in homes)
        self._out: set[QWidget] = set()         # those that have slid in
        self._slides: dict[QWidget, QPropertyAnimation] = {}
        self._last: QPoint | None = None
        self._moved = 0.0
        self._was = (Qt.WindowState.WindowNoState, QRect())
        self.before = QByteArray()              # where the window was, to be remembered if the app is closed from here
        # Asked now and then rather than told: a video covers its area with a window of its own, which keeps the mouse.
        self._look = QTimer(self, interval=FULL_LOOK_MS)
        self._look.timeout.connect(lambda: self.look(viewer.mapFromGlobal(QCursor.pos())))

    def enter(self) -> None:
        if self.on:
            return
        self.on, w = True, self._viewer.window()
        self.before = w.saveGeometry()
        large = w.windowState() & Qt.WindowState.WindowMaximized
        self._was = w.windowState(), w.normalGeometry() if large else w.geometry()
        for bar, layout, _place in self._homes:
            layout.removeWidget(bar)
            bar.hide()
        others = [s for s in w.screen().virtualSiblings() if s is not w.screen()]
        if prefs.second_screen and others:
            w.setGeometry(others[0].geometry())
        w.showFullScreen()
        self._last, self.pinned = None, False
        self._look.start()

    def leave(self) -> None:
        if not self.on:
            return
        self.on, w = False, self._viewer.window()
        self._look.stop()
        for slide in self._slides.values():
            slide.stop()
            slide.deleteLater()
        self._slides.clear()
        self._out.clear()
        for bar, layout, place in self._homes:
            layout.insertWidget(place, bar)
        self._top.show()
        self._bottom.show()
        self._pointer(True)
        state, place = self._was
        if not w.isVisible():                   # the app is closing
            return
        w.showNormal()
        w.setGeometry(place)
        if state & Qt.WindowState.WindowMaximized:
            w.showMaximized()

    def pin(self, on: bool) -> None:
        self.pinned = on
        self._slide(self._about, on)

    def place(self) -> None:
        """After a change of size: everything goes back to its edge."""
        for bar in (self._top, self._bottom, self._about):
            if bar in self._out:
                bar.setGeometry(self._room(bar))

    def over_video(self) -> None:
        """Those that are out already must lie on top of the video too."""
        if not self._viewer.video_on_top:
            return
        for bar in self._out:
            _own_window(bar)
            _to_front(bar)

    # ---- where the mouse is
    def look(self, pos: QPoint) -> None:
        if pos == self._last or self._last is None:
            if self._last is None:
                self._last, self._moved = pos, time.monotonic()
            if time.monotonic() - self._moved > FULL_REST_S and not self._in_use(pos):
                for bar in list(self._out):
                    if not (bar is self._about and self.pinned):
                        self._slide(bar, False)
                self._pointer(False)
                self._viewer.canvas.over.emit(None)     # the name of a face goes with the pointer
            return
        self._last, self._moved = pos, time.monotonic()
        self._pointer(True)
        size, inside = self._viewer.size(), self._viewer.rect().contains(pos)       # it may be on another screen
        near = {self._top: pos.y() < FULL_EDGE, self._bottom: pos.y() > size.height() - FULL_EDGE,
                self._about: pos.x() > size.width() - FULL_EDGE}
        for bar, close in near.items():
            self._slide(bar, (inside and close) or (bar is self._about and self.pinned) or self._typing(bar)
                        or (bar in self._out and self._room(bar).contains(pos)))

    def by_keys(self) -> None:
        """The buttons come for the one who has no mouse, and stay as long as one of them has the focus."""
        self._moved = time.monotonic()
        self._slide(self._bottom, True)

    def _typing(self, bar: QWidget) -> bool:
        focus = self._viewer.window().focusWidget()
        return isinstance(focus, (QLineEdit, QPlainTextEdit)) and not focus.isReadOnly() and bar.isAncestorOf(focus)

    def _in_use(self, pos: QPoint) -> bool:
        focus = self._viewer.window().focusWidget()
        return any(self._room(bar).contains(pos) or (focus is not None and bar.isAncestorOf(focus)) for bar in self._out)

    def _pointer(self, shown: bool) -> None:
        for w in (self._viewer.canvas, self._viewer.video):
            if shown and w.cursor().shape() == Qt.CursorShape.BlankCursor:
                w.unsetCursor()
            elif not shown:
                w.setCursor(Qt.CursorShape.BlankCursor)

    # ---- the edges
    def _room(self, bar: QWidget) -> QRect:
        gap = 0 if self._viewer.video_on_top else EDGE          # over a video there is nothing to see around them
        w, h = self._viewer.width() - 2 * gap, self._viewer.height() - 2 * gap
        top, bottom = self._top.sizeHint().height(), self._bottom.sizeHint().height()
        if bar is self._top:
            return QRect(gap, gap, w, top)
        if bar is self._bottom:
            return QRect(gap, gap + h - bottom, w, bottom)
        wide = max(self._about.minimumWidth(), self._about.sizeHint().width())
        return QRect(gap + w - wide, 2 * gap + top, wide, h - top - bottom - 2 * gap)

    def _slide(self, bar: QWidget, out: bool) -> None:
        if out == (bar in self._out):
            return
        room = self._room(bar)
        away = room.topLeft() + (QPoint(0, -room.height() - 2 * EDGE) if bar is self._top else QPoint(0, room.height() + 2 * EDGE)
                                 if bar is self._bottom else QPoint(room.width() + 2 * EDGE, 0))
        if out:
            self._out.add(bar)
            if bar.isHidden():
                if self._viewer.video_on_top:       # only a window of its own can lie on top of the video's
                    _own_window(bar)
                bar.setGeometry(QRect(away, room.size()))
                bar.show()
                self.came.emit()
            _to_front(bar)
        else:
            self._out.discard(bar)
            focus = self._viewer.window().focusWidget()
            if focus is not None and bar.isAncestorOf(focus):
                self._viewer.setFocus()         # or the keys would go to whatever comes next
        old = self._slides.pop(bar, None)
        if old:
            old.stop()
            old.deleteLater()
        if still():
            bar.move(room.topLeft())
            bar.setVisible(out)
            return
        slide = QPropertyAnimation(bar, b"pos", self, duration=FULL_SLIDE_MS, endValue=room.topLeft() if out else away)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        if not out:
            slide.finished.connect(bar.hide)
        self._slides[bar] = slide
        slide.start()


def _to_front(bar: QWidget) -> None:
    bar.raise_()                                # does nothing when Qt has it on top already,
    if bar.windowHandle():                      # but a video that is shown again has put its own window there
        bar.windowHandle().raise_()


def _own_window(bar: QWidget) -> None:
    bar.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
    bar.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
