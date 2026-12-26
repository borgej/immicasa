"""Spots that are taken away, and red eyes. Drawn on the unedited picture, before it is cropped and turned, so they stay where
they are whatever is done afterwards. The same is done with the small picture on the screen and the full one that is saved."""

from __future__ import annotations

import math
from collections.abc import Iterable

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient

from core import config
from core.edits import Edits, Mend
from ui.effects import mapped, pixel_format, pixels

SMOOTH = Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
SIDE = 24                                       # the pieces are compared in this size


def _square(image: QImage, x: float, y: float, r: float) -> QRect:
    unit = max(image.width(), image.height())
    far = max(2, round(r * unit))
    return QRect(round(x * image.width()) - far, round(y * image.height()) - far, 2 * far, 2 * far)


def _edge(image: QImage, at: QRect) -> list[tuple[int, int, int] | None]:
    """What lies around the spot, but not the spot itself. None is outside the picture."""
    data = pixels(image.copy(at).scaled(SIDE, SIDE, *SMOOTH))
    middle = (SIDE - 1) / 2
    step, whole = at.width() / SIDE, image.rect().adjusted(1, 1, -1, -1)
    return [tuple(data[i:i + 3]) if whole.contains(int(at.x() + (col + 0.5) * step), int(at.y() + (row + 0.5) * step)) else None for row in range(SIDE) for col in range(SIDE)
            if math.hypot(row - middle, col - middle) > 0.8 * SIDE / 2 for i in [4 * (row * SIDE + col)]]


def spot(image: QImage, x: float, y: float, r: float) -> Mend:
    """With the place nearby that looks most like what is around the spot."""
    wanted, whole = _edge(image, _square(image, x, y, r)), image.rect()
    unit, best = max(image.width(), image.height()), None
    for far in config.MEND_AWAY:
        for n in range(config.MEND_WAYS):
            turn = 2 * math.pi * n / config.MEND_WAYS
            a, b = x + math.cos(turn) * far * r * unit / image.width(), y + math.sin(turn) * far * r * unit / image.height()
            at = _square(image, a, b, r)
            if whole.contains(at):
                unlike = sum(abs(p - q) for one, other in zip(wanted, _edge(image, at)) if one and other for p, q in zip(one, other)) * (1 + far / 40)
                if best is None or unlike < best[0]:
                    best = unlike, a, b
    return Mend("spot", x, y, r, best[1] if best else x, best[2] if best else y)


def _soft(piece: QImage, inner: float) -> QImage:
    """Round, and fading towards the edge."""
    out = piece.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    fade = QRadialGradient(QPointF(out.width() / 2, out.height() / 2), out.width() / 2)
    fade.setColorAt(inner, QColor(0, 0, 0, 255))
    fade.setColorAt(1, QColor(0, 0, 0, 0))
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.fillRect(out.rect(), fade)
    p.end()
    return out


def _patch(image: QImage, m: Mend) -> QImage:
    here, there = _square(image, m.x, m.y, m.r), _square(image, m.from_x, m.from_y, m.r)
    both = [(a, b) for a, b in zip(_edge(image, here), _edge(image, there)) if a and b]
    shift = [round(sum(a[c] - b[c] for a, b in both) / max(1, len(both))) for c in range(3)]
    return _soft(mapped(image.copy(there), [bytes(min(255, max(0, v + s)) for v in range(256)) for s in shift]), 0.7)


def _dark_eye(image: QImage, m: Mend) -> QImage:
    """Only what is much more red than anything else, so skin and lashes are left alone."""
    piece = image.copy(_square(image, m.x, m.y, m.r)).convertToFormat(pixel_format(image))
    data = bytearray(pixels(piece))
    for i in range(0, len(data), 4):
        red, green, blue = data[i], data[i + 1], data[i + 2]
        other = max(green, blue)
        much = min(1.0, max(0.0, (red - 1.4 * other - 12) / 40))
        if much:
            data[i] = round(red + ((green + blue) / 2 * 0.8 - red) * much)
    return _soft(QImage(bytes(data), piece.width(), piece.height(), 4 * piece.width(), piece.format()).copy(), 0.85)


def mended(image: QImage, mends: Iterable[Mend]) -> QImage:
    if not mends:
        return image
    space, out = image.colorSpace(), image.convertToFormat(pixel_format(image))
    for m in mends:
        piece = (_dark_eye if m.kind == "eye" else _patch)(out, m)
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)      # what is see-through stays so
        p.drawImage(_square(out, m.x, m.y, m.r).topLeft(), piece)
        p.end()
    out.setColorSpace(space)
    return out


def place(at: QPointF, shown: tuple[int, int], degrees: float, shrink: float, edits: Edits) -> tuple[float, float]:
    """From a place on the screen to the same one in the unedited picture, both in fractions. shown: the size on the screen,
    degrees and shrink: how it was levelled."""
    w, h = shown
    a = math.radians(-degrees)
    dx, dy = (at.x() - 0.5) * w, (at.y() - 0.5) * h
    x = (dx * math.cos(a) - dy * math.sin(a)) / (w / shrink) + 0.5
    y = (dx * math.sin(a) + dy * math.cos(a)) / (h / shrink) + 0.5
    return edits.behind(x, y)
