"""Picasa's effects. Each takes a picture and returns a new one of the same size.

Sizes are fractions of the picture, so the small preview looks like the full
picture that is saved.
"""

from __future__ import annotations

import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QColorSpace, QImage, QPainter, QRadialGradient

from core.language import tr
from core import config, tone

Mode = QPainter.CompositionMode
UNCHANGED = bytes(range(256))


def pixel_format(image: QImage) -> QImage.Format:
    return QImage.Format.Format_RGBA8888 if image.hasAlphaChannel() else QImage.Format.Format_RGBX8888


def pixels(image: QImage) -> bytes:
    image = image.convertToFormat(pixel_format(image))      # must have a name: the bits die with the picture
    return bytes(image.constBits())


def _image(data: bytes, like: QImage) -> QImage:
    return QImage(data, like.width(), like.height(), 4 * like.width(), pixel_format(like)).copy()


def mapped(image: QImage, tables) -> QImage:
    """In strips, for Python's lock is held for as long as each of them takes."""
    out = image.convertToFormat(pixel_format(image))
    if any(table != UNCHANGED for table in tables):
        data, strip = out.bits(), out.bytesPerLine() * max(1, config.PIXELS_AT_ONCE // max(1, out.width()))
        for start in range(0, len(data), strip):
            data[start:start + strip] = tone.apply(bytes(data[start:start + strip]), tables)
    return out


def painted(image: QImage, over: QImage, mode=Mode.CompositionMode_SourceOver, opacity: float = 1.0) -> QImage:
    out = image.convertToFormat(pixel_format(image))
    p = QPainter(out)
    p.setCompositionMode(mode)
    p.setOpacity(opacity)
    p.drawImage(0, 0, over)
    p.end()
    return out


def _grey(image: QImage, weights=(0.3, 0.59, 0.11)) -> QImage:
    if weights == (0.3, 0.59, 0.11):
        return image.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(pixel_format(image))
    data = bytearray(pixels(image))
    data[0::4] = data[2::4] = data[1::4]        # the green channel alone
    return _image(bytes(data), image)


def _blur(image: QImage, part: float) -> QImage:
    radius = max(1.0, part * max(image.width(), image.height()))
    smooth = (Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    w, h = max(1, round(image.width() / radius)), max(1, round(image.height() / radius))
    small = image.scaled(w, h, *smooth)
    if radius > 4:                              # in two steps, or the squares show
        small = small.scaled(2 * w, 2 * h, *smooth)
    return small.scaled(image.width(), image.height(), *smooth)


def _curve(*functions) -> tuple[bytes, bytes, bytes]:
    return tuple(bytes(round(255 * min(1.0, max(0.0, f(v / 255)))) for v in range(256)) for f in functions)


INVERT = _curve(*[lambda x: 1 - x] * 3)
SEPIA = _curve(lambda x: x ** 0.8, lambda x: x, lambda x: x ** 1.35)
WARM = _curve(lambda x: x * 1.1, lambda x: x * 1.02, lambda x: x * 0.86)
CROSS = _curve(lambda x: x * x * (3 - 2 * x), lambda x: 0.35 * x + 0.65 * x * x * (3 - 2 * x), lambda x: 0.12 + 0.72 * x)
FADED = _curve(lambda x: 0.10 + 0.90 * x ** 0.85, lambda x: 0.06 + 0.86 * x, lambda x: 0.14 + 0.62 * x)
DUO = _curve(lambda x: 0.08 + 0.92 * x, lambda x: 0.10 + 0.75 * x, lambda x: 0.35 + 0.15 * x)
STEPS = _curve(*[lambda x: round(x * 4) / 4] * 3)
FILM = _curve(*[lambda x: x ** 0.8] * 3)


def _more(image: QImage, less: QImage) -> QImage:
    """Push the picture away from `less`: from a blurred one that sharpens, from a grey one it adds colour."""
    difference = painted(image, mapped(less, INVERT), opacity=0.5)
    return painted(image, difference, Mode.CompositionMode_HardLight)


def _grain(image: QImage) -> QImage:
    side = 256
    noise = random.Random(1).randbytes(side * side)     # the same grain in the preview and the copy
    tile = QImage(noise, side, side, side, QImage.Format.Format_Grayscale8).copy()
    out = image.convertToFormat(pixel_format(image))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setCompositionMode(Mode.CompositionMode_Overlay)
    p.setOpacity(0.4)
    scale = max(image.width(), image.height()) / config.GRAIN_ACROSS
    p.scale(scale, scale)
    for x in range(0, int(image.width() / scale) + 1, side):
        for y in range(0, int(image.height() / scale) + 1, side):
            p.drawImage(x, y, tile)
    p.end()
    return out


def _vignette(image: QImage, dark: int = 190) -> QImage:
    out = image.convertToFormat(pixel_format(image))
    w, h = out.width(), out.height()
    gradient = QRadialGradient(QPointF(0, 0), 1.0)
    gradient.setColorAt(0.45, QColor(0, 0, 0, 0))
    gradient.setColorAt(1.0, QColor(0, 0, 0, dark))
    p = QPainter(out)
    p.setCompositionMode(Mode.CompositionMode_SourceAtop)
    p.translate(w / 2, h / 2)
    p.scale(0.72 * w, 0.72 * h)
    p.fillRect(QRectF(-1, -1, 2, 2), gradient)
    p.end()
    return out


def _glow(image: QImage, strength: float = 0.45) -> QImage:
    return painted(image, _blur(image, 0.012), Mode.CompositionMode_Screen, strength)


EFFECTS = {
    "sharpen": (tr("Skarpere"), lambda i: _more(i, _blur(i, 0.0012))),
    "sepia": (tr("Sepia"), lambda i: mapped(_grey(i), SEPIA)),
    "bw": (tr("Svart-hvitt"), _grey),
    "warm": (tr("Varmere"), lambda i: mapped(i, WARM)),
    "grain": (tr("Filmkorn"), _grain),
    "saturate": (tr("Metning"), lambda i: _more(i, _grey(i))),
    "soft": (tr("Mykt fokus"), lambda i: painted(i, _blur(i, 0.01), opacity=0.6)),
    "glow": (tr("Glød"), _glow),
    "vignette": (tr("Vignett"), _vignette),
    "lomo": (tr("Lomo"), lambda i: _vignette(mapped(i, CROSS), 220)),
    "sixties": (tr("1960-tallet"), lambda i: mapped(i, FADED)),
    "infrared": (tr("Infrarød"), lambda i: _glow(mapped(_grey(i, None), FILM), 0.35)),
    "duotone": (tr("Tofarget"), lambda i: mapped(_grey(i), DUO)),
    "posterize": (tr("Plakat"), lambda i: mapped(i, STEPS)),
    "invert": (tr("Negativ"), lambda i: mapped(i, INVERT)),
}


def with_effect(image: QImage, name: str, strength: int) -> QImage:
    see_through = image.hasAlphaChannel()
    solid = image.convertToFormat(QImage.Format.Format_RGBX8888)
    solid.setColorSpace(QColorSpace())          # with one, Qt makes other greys, and the copy would differ
    out = EFFECTS[name][1](solid)
    if strength < 100:
        out = painted(solid, out, opacity=strength / 100)
    if see_through:                             # exactly as see-through as before
        out = out.convertToFormat(QImage.Format.Format_RGBA8888)
        out.setAlphaChannel(image.convertToFormat(QImage.Format.Format_Alpha8))
    return out
