"""The list of colours above the pictures, and the work behind it: which colours each picture on the PC has."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap

from core.language import tr, number
from core import colours
from core.catalog import cut_off
from core.config import COLOUR_BATCH, COLOUR_DOTS, COLOUR_LIST, COLOUR_POINTS, COLOUR_SOLID, COLOUR_TELL_S, COLOUR_WORKERS
from core.library import Asset, pictures
from core.scanner import IN_CLOUD
from ui.theme import CAPTION, Choice, Rows, font, icon, paint_icon, theme

BESIDE = Qt.ItemDataRole.UserRole + 1             # what stands at the right in a row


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


def paint_dot(p: QPainter, name: str, place: QRectF) -> None:
    dot = place.adjusted(1, 1, -1, -1)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(theme().edge, 1))
    p.setBrush(QColor(COLOUR_DOTS[name]))
    p.drawEllipse(dot)
    if name == "mono":                          # half black, half white
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(COLOUR_DOTS["black"]))
        p.drawPie(dot.adjusted(.5, .5, -.5, -.5), 90 * 16, 180 * 16)


def dot_icon(name: str) -> QIcon:
    pm = QPixmap(40, 32)                        # with air before the word, like the other icons in lists
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_dot(p, name, QRectF(0, 0, 16, 16))
    p.end()
    return QIcon(pm)


class Counted(Rows):
    """Rows with a number at the right."""

    def paint(self, p, option, index) -> None:
        super().paint(p, option, index)
        words = index.data(BESIDE)
        if words:
            p.save()
            p.setFont(font(CAPTION))
            p.setPen(theme().muted)
            p.drawText(option.rect.adjusted(0, 0, -12, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, words)
            p.restore()


class ColourChoice(Choice):
    """Which colour the pictures must have. The list tells how many pictures there are of each."""
    chosen = Signal(str)                        # a name in colours.NAMES, or "" for all
    opened = Signal()
    left = Signal()                             # done with it: back to the pictures

    def __init__(self):
        super().__init__()
        self.counts: dict[str, int | None] = dict.fromkeys(colours.NAMES)
        self._last = ""
        self.setItemDelegate(Counted(self))
        self.addItem(tr("Alle farger"), "")
        for name, word in colours.NAMES.items():
            self.addItem(word.capitalize(), name)
        self.setIconSize(QSize(20, 16))
        self.restyle()
        self.setAccessibleName(tr("Farge"))
        self.setToolTip(tr("Vis bare bilder med en farge (Ctrl+Shift+F)"))
        self.activated.connect(self._activated)
        self._from_list = False

    @property
    def colour(self) -> str:
        return self.currentData() or ""

    @property
    def in_use(self) -> bool:
        """Whether someone sees the numbers, or what is shown depends on the colours."""
        return bool(self.colour) or self.view().isVisible()

    def restyle(self) -> None:
        self.setItemIcon(0, icon("colour", gap=4))
        for i in range(1, self.count()):
            self.setItemIcon(i, dot_icon(self.itemData(i)))

    def paint_sign(self, p: QPainter, place: QRectF) -> None:
        if self.colour:
            paint_dot(p, self.colour, place)
        else:
            paint_icon(p, "colour", place, theme().text)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def showPopup(self) -> None:
        self.opened.emit()                      # before the list is there, so that it opens with what is known
        super().showPopup()
        self.view().setMinimumWidth(COLOUR_LIST)
        box = self.view().window()
        box.resize(max(box.width(), COLOUR_LIST), box.height())

    def hidePopup(self) -> None:
        self._from_list = self.view().isVisible()               # Qt closes the list before it tells what was chosen
        super().hidePopup()

    def _activated(self, _i: int) -> None:
        self._tell()
        if self._from_list:
            self._from_list = False
            self.left.emit()

    def keyPressEvent(self, e) -> None:
        self._from_list = False
        if e.key() == Qt.Key.Key_Escape:
            self.left.emit()
        else:
            super().keyPressEvent(e)

    def choose(self, colour: str) -> None:
        self.setCurrentIndex(self.findData(colour))
        self._tell()

    def _tell(self) -> None:
        if self.colour != self._last:
            self._last = self.colour
            self.chosen.emit(self.colour)

    def set_counts(self, counts: dict[str, int] | None) -> None:
        for i, name in enumerate(self.counts, 1):
            n = self.counts[name] = counts[name] if counts else None
            self.setItemData(i, "" if n is None else number(n), BESIDE)
            self.setItemData(i, self.itemText(i) + ("" if n is None else f": {pictures(n)}"), Qt.ItemDataRole.AccessibleTextRole)

    def tell_left(self, left: int) -> None:
        self.setItemData(0, tr("{left} igjen", left=number(left)) if left else "", BESIDE)
        self.setItemData(0, tr("Ser etter farger i bildene. Dette gjøres bare én gang.") if left else None, Qt.ItemDataRole.ToolTipRole)
