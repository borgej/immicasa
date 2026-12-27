"""Pictures dragged out of the window, to a folder or another program. Always as copies."""

from __future__ import annotations

import ctypes
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap

from core.config import DRAG_BADGE, DRAG_KEPT_S, DRAG_SIDE
from core.language import number
from ui.theme import font, theme

URLS = "text/uri-list"


def _holds() -> bool:
    """A mouse button is down, whichever is the first one. Qt does not know while Windows drags."""
    return any(ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000 for key in (1, 2))


class Files(QMimeData):
    """Files that are fetched when they are let go. Until then whoever they are above only gets to know that there are some:
    Windows asks at once when the mouse comes over a folder, and once more when they are dropped there."""

    def __init__(self, likely: str, fetch: Callable[[], list[Path]]):
        super().__init__()
        # In a folder that is never made: a program that does not ask again must not get another file with this name
        self._likely, self._fetch, self._there = _all() / "0" / likely, fetch, None

    def formats(self) -> list[str]:
        return [URLS]

    def hasFormat(self, kind: str) -> bool:
        return kind == URLS

    def retrieveData(self, kind: str, _type):
        if kind != URLS:
            return None
        if self._there is None and not _holds():
            self._there = []                    # asked again while they are fetched: nothing yet
            self._there = self._fetch()
        return [QUrl.fromLocalFile(str(p)) for p in ([self._likely] if self._there is None else self._there)]


def at_hand(paths: list[str]) -> QMimeData:
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(p) for p in paths])
    return data


def _all() -> Path:
    return Path(tempfile.gettempdir()) / "ImmiCasa-drag"


def new_folder() -> Path:
    """Where files from Immich wait. Windows goes on copying from here after they are dropped, so they are taken away much later."""
    tidy()
    _all().mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(dir=_all()))


def tidy() -> None:
    for folder in _all().glob("*"):
        try:
            if time.time() - folder.stat().st_mtime > DRAG_KEPT_S:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:                         # another window was first
            continue


def picture(shown: QPixmap, count: int) -> QPixmap:
    """What follows the mouse: the picture that was taken hold of, and how many there are."""
    scale, room = shown.devicePixelRatio(), DRAG_BADGE // 2
    small = shown.scaled(round(DRAG_SIDE * scale), round(DRAG_SIDE * scale), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small.setDevicePixelRatio(scale)
    size = small.deviceIndependentSize().toSize()
    out = QPixmap(round((size.width() + room) * scale), round((size.height() + room) * scale))
    out.setDevicePixelRatio(scale)
    out.fill(Qt.GlobalColor.transparent)
    p, t = QPainter(out), theme()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setOpacity(.85)
    p.drawPixmap(0, room, small)
    p.setOpacity(1)
    if count > 1:
        p.setFont(font(12, True))
        said = number(count)
        wide = max(DRAG_BADGE, p.fontMetrics().horizontalAdvance(said) + 12)
        badge = QRect(size.width() + room - wide, 0, wide, DRAG_BADGE)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent))
        p.drawRoundedRect(badge, DRAG_BADGE / 2, DRAG_BADGE / 2)
        p.setPen(QColor(t.on_accent))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, said)
    p.end()
    return out


def run(source, data: QMimeData, shown: QPixmap) -> None:
    """Returns when they are dropped, or the user has thought better of it."""
    drag = QDrag(source)
    drag.setMimeData(data)
    drag.setPixmap(shown)
    drag.setHotSpot(QPoint(-12, -8))            # the picture is beside the pointer: the folder below must be seen
    drag.exec(Qt.DropAction.CopyAction)         # never "move": the originals stay where they are
