"""The row of colours above the pictures, and the work behind it: which colours each picture on the PC has."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QSizePolicy, QWidget

from core import colours
from core.catalog import cut_off
from core.config import COLOUR_BATCH, COLOUR_DOTS, COLOUR_POINTS, COLOUR_ROOMY, COLOUR_SOLID, COLOUR_TELL_S, COLOUR_WORKERS
from core.library import Asset, number, pictures
from core.scanner import IN_CLOUD
from ui.theme import CAPTION, Button, ShortLabel, font, theme


def points(image: QImage) -> bytes:
    wide, high = COLOUR_POINTS
    small = image.scaled(wide, high, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if small.hasAlphaChannel():
        small = small.convertToFormat(QImage.Format.Format_RGBA8888)
        data = bytes(small.constBits())
        return b"".join(data[n:n + 3] for n in range(0, wide * high * 4, 4) if data[n + 3] >= COLOUR_SOLID)
    small = small.convertToFormat(QImage.Format.Format_RGB888)
    data, line = bytes(small.constBits()), small.bytesPerLine()
    return b"".join(data[y * line:y * line + wide * 3] for y in range(high))


class AtHand:
    """The library, but a file that would have to be downloaded first is left alone."""

    def __init__(self, catalog):
        self._catalog = catalog

    def thumbnail(self, asset_id: str) -> bytes:
        if os.stat(self._catalog.path(asset_id)).st_file_attributes & IN_CLOUD:
            raise OSError("in the cloud")
        return self._catalog.thumbnail(asset_id)


class Counting(QObject):
    """Looks at every picture on the PC once, on threads of its own that give way to everything else."""
    left = Signal(int)                          # now and then; 0 when all of them have been looked at
    failed = Signal(object)                     # why it stopped before that
    _said = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._said.connect(self._pass_on)

    def _pass_on(self, cancel, what) -> None:
        if cancel is self._cancel and not cancel.is_set():
            self.failed.emit(what) if isinstance(what, Exception) else self.left.emit(what)

    def start(self, catalog, thumbs) -> None:
        if self.running:
            return
        cancel = self._cancel = threading.Event()
        passed: set[str] = set()                # pictures that could not be opened now
        away: set[str] = set()                  # and folders that are not there, so that the rest of the disk is skipped

        at_hand = AtHand(catalog)

        def look(row: tuple[str, str]) -> tuple[int | None, str, str]:
            """None when it could not be looked at now: it is tried again the next time."""
            path, bits = "", None
            try:
                if not cancel.is_set():
                    path = catalog.path(row[0])
                    image = thumbs.fetch(at_hand, Asset(row[0], "", thumbhash=row[1]).cache_key, "asset", row[0])
                    if image.isNull():
                        with open(path, "rb") as fh:                # it is there, but nobody can draw it
                            bits = colours.UNSEEN if fh.read(1) else None
                    else:
                        bits = colours.found(points(image))
            except Exception:                   # not only OSError: it may have left the library
                if path and (folder := cut_off(path)):
                    away.add(folder)
            return bits, *row

        def say(what: int | Exception) -> None:
            try:
                self._said.emit(cancel, what)
            except RuntimeError:                # the window closed meanwhile
                pass

        def work() -> None:
            told = 0.0
            try:
                with ThreadPoolExecutor(COLOUR_WORKERS, thread_name_prefix="colours", initializer=_give_way) as pool:
                    while not cancel.is_set():
                        rows, n = catalog.without_colours(COLOUR_BATCH, passed, away)
                        if not rows:
                            return say(0)
                        if time.monotonic() - told > COLOUR_TELL_S:
                            told = time.monotonic()
                            say(n)
                        found = list(pool.map(look, rows))
                        passed.update(i for bits, i, _v in found if bits is None)
                        if not cancel.is_set():
                            catalog.set_colours([x for x in found if x[0] is not None])
            except Exception as exc:            # shown to the user; the rest is done next time
                say(exc)
            finally:
                catalog.leave()
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._cancel.is_set())

    def stop(self, wait: float = 0) -> None:
        self._cancel.set()
        if wait and self._thread:
            self._thread.join(wait)


def _give_way() -> None:
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentThread.restype = ctypes.c_void_p
    kernel.SetThreadPriority(ctypes.c_void_p(kernel.GetCurrentThread()), -1)       # below normal


class Dot(QAbstractButton):
    """One colour, and how many pictures have it."""
    SIZE, WIDTH, LEAST = 22, 48, 42
    LESS = 5                                    # taken off each side when no picture has the colour

    def __init__(self, name: str):
        super().__init__(checkable=True)
        self.name, self.count = name, None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._by_keys = False
        self.set_count(None)

    def sizeHint(self) -> QSize:
        return QSize(self.WIDTH, self.SIZE + 28)

    def minimumSizeHint(self) -> QSize:
        return QSize(self.LEAST, self.SIZE + 28)

    def set_count(self, count: int | None) -> None:
        self.count = count
        words = colours.NAMES[self.name].capitalize()
        if count is not None:
            words += f": {pictures(count)}"
        self.setToolTip(words)
        self.setAccessibleName(words)
        self.update()

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self.update()

    def focusInEvent(self, e) -> None:
        if e.reason() != Qt.FocusReason.ActiveWindowFocusReason:
            self._by_keys = e.reason() != Qt.FocusReason.MouseFocusReason
        super().focusInEvent(e)

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dot = around = QRectF((self.width() - self.SIZE) / 2, 5, self.SIZE, self.SIZE)
        if self.count == 0 and not self.isChecked():        # smaller, not paler: a pale black would be grey
            dot = dot.adjusted(*(self.LESS * side for side in (1, 1, -1, -1)))
        p.setPen(QPen(t.edge, 1))
        p.setBrush(QColor(COLOUR_DOTS[self.name]))
        p.drawEllipse(dot)
        if self.name == "mono":                 # half black, half white
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(COLOUR_DOTS["black"]))
            p.drawPie(dot.adjusted(.5, .5, -.5, -.5), 90 * 16, 180 * 16)
        p.setBrush(Qt.BrushStyle.NoBrush)
        dot = around
        if self.isChecked() or self.underMouse():
            p.setPen(QPen(t.accent if self.isChecked() else t.muted, 2))
            p.drawEllipse(dot.adjusted(-3.5, -3.5, 3.5, 3.5))
        if self.hasFocus() and self._by_keys:   # a frame around it all, so that it is not taken for the chosen one
            p.setPen(QPen(t.text, 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, .75, -1, -.75), 6, 6)
        if self.count is not None:
            p.setFont(font(CAPTION, strong=self.isChecked()))
            p.setPen(t.text if self.isChecked() else t.muted)
            p.drawText(QRectF(0, dot.bottom() + 5, self.width(), 16), Qt.AlignmentFlag.AlignCenter, number(self.count))


class ColourBar(QWidget):
    chosen = Signal(str)                        # a name in colours.NAMES, or "" for all

    def __init__(self):
        super().__init__()
        self.colour = ""
        self.dots = {name: Dot(name) for name in colours.NAMES}
        self._group = QButtonGroup(self, exclusive=False)
        row = QHBoxLayout(self)
        row.setContentsMargins(20 - (Dot.WIDTH - Dot.SIZE) // 2, 0, 16, 4)       # the first one below the title
        row.setSpacing(0)
        for dot in self.dots.values():
            self._group.addButton(dot)
            row.addWidget(dot)
        self._group.buttonClicked.connect(self._clicked)
        self.b_all = Button("close", "Alle &farger", "Vis bilder med alle farger igjen", lambda: self.choose(""))
        self.b_all.hide()
        self.note = ShortLabel()
        row.addSpacing(8)
        row.addWidget(self.b_all)
        row.addStretch(1)
        row.addWidget(self.note)
        self.hide()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        roomy = self.width() >= COLOUR_ROOMY
        if roomy != bool(self.b_all.text()):
            self.b_all.shorten("Alle &farger" if roomy else "")

    def _clicked(self, dot: Dot) -> None:
        self.choose(dot.name if dot.isChecked() else "")

    def choose(self, colour: str) -> None:
        changed, self.colour = colour != self.colour, colour
        for name, dot in self.dots.items():
            dot.setChecked(name == colour)
        if self.b_all.hasFocus() and not colour:
            self.dots["red"].setFocus()
        self.b_all.setVisible(bool(colour))
        if changed:
            self.chosen.emit(colour)

    def set_counts(self, counts: dict[str, int] | None) -> None:
        for name, dot in self.dots.items():
            dot.set_count(counts[name] if counts else None)

    def tell_left(self, left: int) -> None:
        self.note.setText(f"{number(left)} igjen" if left else "")
        self.note.setMinimumWidth(self.note.sizeHint().width() if left else 0)          # the dots give way first
        self.note.setToolTip("Ser etter farger i bildene. Dette gjøres bare én gang." if left else "")
