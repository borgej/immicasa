"""Pictures as Windows itself draws them. It knows every format Utforsker can show, keeps its own cache, and
lets the rest of the app run meanwhile. Files are only read."""

from __future__ import annotations

import ctypes
import errno
import os
import subprocess
import time
from ctypes import POINTER, Structure, c_int, c_void_p, c_wchar_p, wintypes
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice, QRect, Qt
from PySide6.QtGui import QImage

from core.language import tr
from core import config
from core.scanner import IN_CLOUD
from ui.film import first_picture, pictures_at
from ui.render import reduced

PICTURE_ONLY, LARGER_WILL_DO = 0x8, 0x1         # never the icon of the file type


class _Guid(Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class _Size(Structure):
    _fields_ = [("cx", c_int), ("cy", c_int)]


_FACTORY = _Guid(0xBCC18B79, 0xBA16, 0x442F, (ctypes.c_ubyte * 8)(0x80, 0xC4, 0x8A, 0x59, 0xC3, 0x0C, 0x46, 0x3B))
_shell, _ole, _gdi = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32"), ctypes.WinDLL("gdi32")
_create = _shell.SHCreateItemFromParsingName
_create.argtypes, _create.restype = [c_wchar_p, c_void_p, POINTER(_Guid), POINTER(c_void_p)], ctypes.c_long
_gdi.DeleteObject.argtypes = [c_void_p]
_get_image = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, _Size, c_int, POINTER(c_void_p))
_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)


def picture(path: str, side: int) -> QImage:
    """At least about `side` pixels along the longest side when the file has them. Null if Windows cannot draw it."""
    ready = _ole.CoInitializeEx(None, 0)        # each thread must say so once; undone below
    item, bitmap = c_void_p(), c_void_p()
    try:
        if _create(str(Path(path)), None, ctypes.byref(_FACTORY), ctypes.byref(item)) < 0:
            return QImage()
        table = ctypes.cast(ctypes.cast(item, POINTER(c_void_p))[0], POINTER(c_void_p))
        try:
            if _get_image(table[3])(item, _Size(side, side), PICTURE_ONLY | LARGER_WILL_DO, ctypes.byref(bitmap)) < 0:
                return QImage()
            image = QImage.fromHBITMAP(bitmap.value)
            return image.copy()
        finally:
            if bitmap:
                _gdi.DeleteObject(bitmap)
            _release(table[2])(item)
    finally:
        if ready >= 0:
            _ole.CoUninitialize()


def packed(image: QImage, kind: str, quality: int = -1) -> bytes:
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, kind, quality)
    return bytes(out)


def _small(path: str, side: int) -> QImage:
    """Qt does this several times faster than Windows does the first time.
    Read from the file itself, it lets the other threads run meanwhile (measured: eight are five times as fast as one)."""
    if Path(path).suffix.lower() in config.READABLE:
        about = os.stat(path)
        if about.st_size <= config.THUMB_READ_MAX and not about.st_file_attributes & IN_CLOUD:   # do not download it
            image = reduced(path, side)
            if not image.isNull():
                return image
    return _drawn(path, side)


def drawn(path: str, side: int) -> QImage:
    """The whole picture, about this large. Null when nobody can draw it."""
    image = reduced(path, side) if Path(path).suffix.lower() in config.READABLE else QImage()
    return _drawn(path, side) if image.isNull() else image


@lru_cache(config.FILM_FACES_KEPT)
def _face_in_film(path: str, _when: float, box: tuple, at: int) -> bytes:
    """Kept, for it takes a while to find the place. A failure is not."""
    found = pictures_at(path, lambda _length: [at])
    if not found or found[0][0] != at:
        raise OSError(path)
    return _cut_out(found[0][1], box)


def _face(path: str, box: tuple[float, float, float, float], at: int | None = None) -> bytes:
    """One face, with a little around it. box: left, top, right and bottom in fractions of the picture. at: where in a video."""
    if at is None:
        return _cut_out(drawn(path, config.FACE_SIDE), box)
    try:
        return _face_in_film(path, os.stat(path).st_mtime, box, at)
    except OSError:
        return b""


def _cut_out(image: QImage, box: tuple[float, float, float, float]) -> bytes:
    if image.isNull():
        return b""
    w, h = image.width(), image.height()
    side = max(1.0, config.FACE_ROOM * max((box[2] - box[0]) * w, (box[3] - box[1]) * h))
    area = QRect(round((box[0] + box[2]) / 2 * w - side / 2), round((box[1] + box[3]) / 2 * h - side / 2), round(side), round(side))
    cut = image.copy(area.intersected(image.rect()))
    if max(cut.width(), cut.height()) > config.THUMB_SIDE:
        cut = cut.scaled(config.THUMB_SIDE, config.THUMB_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return packed(cut, "JPG", config.THUMB_QUALITY)


def _drawn(path: str, side: int) -> QImage:
    image = picture(path, side)
    return first_picture(path) if image.isNull() and Path(path).suffix.lower() in config.VIDEOS else image


def draw(path: str, size: str | tuple) -> bytes:
    """What the library on this PC shows: small ones as JPEG, large ones as the file itself when Qt can read it."""
    if isinstance(size, tuple):
        return _face(path, size[:4], *size[4:])
    if size == "thumbnail":
        image = _small(path, config.THUMB_SIDE)
        if image.isNull():
            return b""                          # an empty tile
        side = config.THUMB_SIDE
        if max(image.width(), image.height()) > side * 1.5:
            image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        see_through = image.hasAlphaChannel()
        return packed(image, "PNG" if see_through else "JPG", -1 if see_through else config.THUMB_QUALITY)
    if Path(path).suffix.lower() in config.READABLE:
        with open(path, "rb") as fh:
            return fh.read()
    image = _drawn(path, config.PREVIEW_SIDE if size == "preview" else config.FULL_SIDE)
    if image.isNull():
        raise ValueError(tr("Windows kan ikke vise {kind}-filer. Støtte for flere formater kan hentes i Microsoft Store.", kind=Path(path).suffix.upper().lstrip('.')))
    return packed(image, "BMP")                 # quick to make and to read


def show_file(path: str) -> None:
    """Its folder in Explorer, with the file chosen."""
    if not os.path.exists(path):                # Explorer would open another folder without a word
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
    subprocess.Popen(f'explorer /select,"{path}"')


def _there(path: str) -> str:
    if not os.path.exists(path):
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
    return path


def open_with(path: str) -> None:
    """Windows asks which program."""
    os.startfile(_there(path), "openas")


class _Ask(Structure):
    _fields_ = [("size", wintypes.DWORD), ("mask", wintypes.ULONG), ("window", wintypes.HWND), ("verb", c_wchar_p), ("file", c_wchar_p),
                ("parameters", c_wchar_p), ("folder", c_wchar_p), ("show", c_int), ("instance", wintypes.HINSTANCE), ("ids", c_void_p),
                ("kind", c_wchar_p), ("key", wintypes.HKEY), ("hotkey", wintypes.DWORD), ("icon", wintypes.HANDLE), ("process", wintypes.HANDLE)]


BY_THE_LIST = 0xC                               # "properties" is not a verb of the file type, but one Windows has for all files


def properties(path: str, window: int = 0) -> None:
    """Windows' own window about the file. From the thread the windows are on: it lives there."""
    ask = _Ask(mask=BY_THE_LIST, window=window, verb="properties", file=_there(path), show=1)
    ask.size = ctypes.sizeof(ask)
    if not _shell.ShellExecuteExW(ctypes.byref(ask)):
        raise OSError(tr("Windows kunne ikke vise egenskapene."))


def recycle(path: str) -> bool:
    """To the Windows recycle bin. False, and nothing done, where there is none."""
    def moved() -> bool:
        result = QFile.moveToTrash(path)
        return bool(result[0] if isinstance(result, tuple) else result)
    for wait in (0.1, 0.2, 0.4, 0.8):           # the player, or a small picture being drawn, may need a moment to let go of it
        if moved():
            return True
        if not _in_use(path):
            break
        time.sleep(wait)
    return moved()


def _in_use(path: str) -> bool:
    try:
        os.rename(path, path)                   # changes nothing, but Windows only allows it when nobody has the file open
    except OSError as exc:
        return exc.winerror == 32
    return False
