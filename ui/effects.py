"""Picasa's effects. Each takes a picture and returns a new one of the same size.

Sizes are fractions of the picture, so the small preview looks like the full
picture that is saved.
"""

from __future__ import annotations

import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QColorSpace, QImage, QLinearGradient, QPainter, QPen, QRadialGradient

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


def blurred(image: QImage, part: float) -> QImage:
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
    return painted(image, blurred(image, 0.012), Mode.CompositionMode_Screen, strength)


def _middle(low: float, colour: float, high: float = 1.0):
    """From black through the colour to white."""
    return lambda x: low + (colour - low) * 2 * x if x < 0.5 else colour + (high - colour) * (2 * x - 1)


def _rgb(colour: str) -> tuple[float, float, float]:
    return QColor(colour).getRgbF()[:3]


HEAT = _curve(lambda x: 3 * x - 0.9, lambda x: 1 - abs(3 * x - 1.7) if x < 0.57 else 1.3 - 1.4 * abs(x - 0.57) * 2 if x < 0.95 else 1.0,
              lambda x: 1.6 * x + 0.25 if x < 0.3 else 1.75 - 3.4 * x if x < 0.9 else 9 * x - 8)
PUNCH = _curve(*[lambda x: 0.4 * x + 0.6 * x * x * (3 - 2 * x)] * 3)
DEVELOPED = _curve(lambda x: x * x * (3 - 2 * x), lambda x: 0.03 + 0.97 * (0.5 * x + 0.5 * x * x * (3 - 2 * x)), lambda x: 0.18 + 0.6 * x)
TOY = _curve(*[lambda x: x * x * (3 - 2 * x)] * 3)
LIGHTER = _curve(*[lambda x: 1 - (1 - x) ** 2] * 3)
CINEMA = _curve(lambda x: x ** 1.06 * 1.02, lambda x: x, lambda x: 0.04 + 0.92 * x)
LINES = _curve(*[lambda x: x ** 1.8] * 3)
DIM = _curve(*[lambda x: 0.38 * x] * 3)
OLD = _curve(lambda x: 0.10 + 0.88 * x ** 0.9, lambda x: 0.07 + 0.84 * x, lambda x: 0.10 + 0.66 * x)
OIL = (0.05, 0.022), (0.026, 0.012), (0.016, 0.0095)     # how long the strokes are and how far apart, as parts of the longest side
PAPER = _curve(*[lambda x: 0.12 + 0.88 * x] * 3)


def _seen(image: QImage, part: float) -> float:
    """At least two and a half pixels, or nothing is blurred in the small previews."""
    return max(part, 2.5 / max(image.width(), image.height()))


def _over(image: QImage, paint) -> QImage:
    out = image.convertToFormat(pixel_format(image))
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
    paint(p, out.width(), out.height())
    p.end()
    return out


def _tint(image: QImage, tint: str) -> QImage:
    return mapped(_grey(image), _curve(*[_middle(0.0, 0.25 + 0.5 * c) for c in _rgb(tint)]))


def _filtered(image: QImage, tint: str) -> QImage:
    """As black and white film behind a coloured glass: what has that colour becomes light."""
    r, g, b = (0.1 + 0.9 * c for c in _rgb(tint))
    behind = _over(image, lambda p, w, h: (p.setCompositionMode(Mode.CompositionMode_Multiply), p.fillRect(0, 0, w, h, QColor.fromRgbF(r, g, b))))
    gain = 1 / (0.3 * r + 0.59 * g + 0.11 * b)
    return mapped(_grey(behind), _curve(*[lambda x: x * gain] * 3))


def _graduated(image: QImage, tint: str) -> QImage:
    def paint(p, w, h):
        light = QLinearGradient(0, 0, 0, h)
        light.setColorAt(0, QColor(tint))
        light.setColorAt(0.65, QColor("white"))
        p.setCompositionMode(Mode.CompositionMode_Multiply)
        p.fillRect(0, 0, w, h, light)
    return _over(image, paint)


def _around(sharp: QImage, rest: QImage, spot: tuple[float, float], inner: float, outer: float) -> QImage:
    """`sharp` around the spot, and `rest` further out. The distances are parts of the shortest side."""
    w, h = sharp.width(), sharp.height()
    part = sharp.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    far = outer * min(w, h)
    hole = QRadialGradient(QPointF(spot[0] * w, spot[1] * h), far)
    hole.setColorAt(inner / outer, QColor(0, 0, 0, 255))
    hole.setColorAt(1, QColor(0, 0, 0, 0))
    p = QPainter(part)
    p.setCompositionMode(Mode.CompositionMode_DestinationIn)
    p.fillRect(0, 0, w, h, hole)
    p.end()
    return painted(rest, part)


def _zoomed(image: QImage, spot: tuple[float, float]) -> QImage:
    """As when the lens is turned while the picture is taken."""
    def paint(p, w, h):
        at = QPointF(spot[0] * w, spot[1] * h)
        for n in range(1, 12):
            p.resetTransform()
            p.translate(at)
            p.scale(1 + 0.014 * n, 1 + 0.014 * n)
            p.translate(-at)
            p.setOpacity(1 / (n + 1))
            p.drawImage(0, 0, image)
    return _around(image, _over(image, paint), spot, 0.12, 0.42)


def _cinemascope(image: QImage) -> QImage:
    def paint(p, w, h):
        bar = round(min(0.16 * h, max(0.03 * h, (h - w / 2.35) / 2)))
        for y in (0, h - bar):
            p.fillRect(0, y, w, bar, Qt.GlobalColor.black)
    return _over(mapped(image, CINEMA), paint)


def _orton(image: QImage) -> QImage:
    light = mapped(image, LIGHTER)
    return painted(light, blurred(light, 0.012), Mode.CompositionMode_Multiply)


def _squares(image: QImage, much: float) -> QImage:
    side = max(2.0, (0.003 + 0.022 * much) * max(image.width(), image.height()))
    w, h = max(1, round(image.width() / side)), max(1, round(image.height() / side))
    small = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return small.scaled(image.width(), image.height(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)


def _pencil(image: QImage) -> QImage:
    grey = mapped(_grey(image), PAPER)          # what is quite black would stay black, and not become paper
    return mapped(painted(grey, mapped(blurred(grey, _seen(image, 0.006)), INVERT), Mode.CompositionMode_ColorDodge), LINES)


def _edges(image: QImage, gain: float) -> QImage:
    """Light where the picture changes, and black where it is even."""
    return mapped(_grey(painted(image, blurred(image, _seen(image, 0.003)), Mode.CompositionMode_Difference)), _curve(*[lambda x: (x - 0.012) * gain] * 3))


def _neon(image: QImage, tint: str) -> QImage:
    return mapped(_edges(image, 7), _curve(*[_middle(0.0, c) for c in _rgb(tint)]))


def _comic(image: QImage) -> QImage:
    even = blurred(image, _seen(image, 0.002))
    flat = mapped(_more(even, _grey(even)), STEPS)
    return painted(flat, mapped(_edges(image, 6), INVERT), Mode.CompositionMode_Multiply)


def _framed(image: QImage, back: str, left: float, top: float, right: float, bottom: float, behind=None) -> QImage:
    """The picture a little smaller, so the frame has room. The distances are parts of the longest side. It fills the opening:
    where the shape is another, a little is lost at two of the edges."""
    unit = max(image.width(), image.height())

    def paint(p, w, h):
        p.fillRect(0, 0, w, h, QColor(back))
        room = QRectF(left * unit, top * unit, w - (left + right) * unit, h - (top + bottom) * unit)
        if behind:
            behind(p, room, unit)
        size = room.size().scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio)
        p.drawImage(room, image, QRectF((w - size.width()) / 2, (h - size.height()) / 2, size.width(), size.height()))
    return _over(image, paint)


def _border(image: QImage, much: float, tint: str) -> QImage:
    return _framed(image, tint, *[0.05 * much] * 4)


def _shadow(image: QImage, much: float, tint: str) -> QImage:
    def behind(p, room, unit):
        steps = 14
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 16))
        for n in range(steps):
            grow = 0.028 * much * unit * (n / steps - 0.35)
            p.drawRoundedRect(room.translated(0.012 * much * unit, 0.014 * much * unit).adjusted(-grow, -grow, grow, grow), max(0, grow), max(0, grow))
    return _framed(image, tint, 0.03 * much, 0.03 * much, 0.05 * much, 0.05 * much, behind)


def _museum(image: QImage, much: float, tint: str) -> QImage:
    def behind(p, room, unit):
        wood, line = 0.022 * much * unit, 0.004 * much * unit
        whole = QRectF(p.viewport())
        p.setPen(QPen(QColor("#2b211b"), 2 * wood))
        p.drawRect(whole)
        p.setPen(QPen(QBrush(QColor(0, 0, 0, 60)), line))
        p.drawRect(whole.adjusted(wood, wood, -wood, -wood))
        p.setPen(Qt.PenStyle.NoPen)
        p.fillRect(room.adjusted(-line, -line, line, line), QColor(0, 0, 0, 70))
        p.fillRect(room.adjusted(-line / 2, -line / 2, line, line), QColor("white"))
    return _framed(image, tint, *[0.1 * much] * 4, behind)


def _polaroid(image: QImage, much: float) -> QImage:
    return _framed(mapped(image, FADED), "#f7f5ef", 0.045 * much, 0.045 * much, 0.045 * much, 0.15 * much,
                   lambda p, room, unit: p.fillRect(room.adjusted(-0.002 * unit, -0.002 * unit, 0, 0), QColor(0, 0, 0, 60)))


def _calm(image: QImage) -> QImage:
    """Even places are smoothed. What has edges is kept as it is."""
    even = blurred(image, _seen(image, 0.0022))
    edges = mapped(_grey(painted(even, blurred(even, _seen(image, 0.004)), Mode.CompositionMode_Difference)), _curve(*[lambda x: (x - 0.008) * 22] * 3))
    sharp = image.convertToFormat(QImage.Format.Format_RGBA8888)
    sharp.setAlphaChannel(blurred(edges, _seen(image, 0.0015)).convertToFormat(QImage.Format.Format_Grayscale8))
    return painted(even, sharp)


def _retro(image: QImage) -> QImage:
    return _vignette(_grain(mapped(painted(image, _grey(image), opacity=0.35), OLD)), 150)


def _mosaic(image: QImage, much: float) -> QImage:
    """Small tiles with a joint between them."""
    side = max(4.0, (0.008 + 0.03 * much) * max(image.width(), image.height()))
    across, down = max(1, round(image.width() / side)), max(1, round(image.height() / side))
    small = image.scaled(across, down, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

    def paint(p, w, h):
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)       # each tile has one colour
        p.drawImage(QRectF(0, 0, w, h), small)
        for colour, shift in ((QColor(255, 255, 255, 60), side * 0.1), (QColor(20, 20, 20, 170), 0)):      # light on the edge, and the joint
            p.setPen(QPen(colour, max(1.0, side * 0.1)))
            for n in range(across + 1):
                p.drawLine(QPointF(n * w / across + shift, 0), QPointF(n * w / across + shift, h))
            for n in range(down + 1):
                p.drawLine(QPointF(0, n * h / down + shift), QPointF(w, n * h / down + shift))
    return _over(image, paint)


def _oil(image: QImage) -> QImage:
    """Strokes of a brush, first broad ones and then finer, each in the colour of the picture there."""
    unit = max(image.width(), image.height())
    wide, high = round(image.width() / unit, 2), round(image.height() / unit, 2)       # the same for the small picture and the full one

    def paint(p, w, h):
        pen = QPen()
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        ground = image.scaled(max(1, round(wide / OIL[0][1])), max(1, round(high / OIL[0][1])), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(0, 0, w, h), ground)         # under the strokes, where they leave a gap
        for size, space in OIL:
            if space * unit < 2:              # finer than can be seen in a small preview
                continue
            chance, long = random.Random(7), size * unit        # the same strokes every time, so that what is saved is what was seen
            across, down = max(1, round(wide / space)), max(1, round(high / space))
            colours = pixels(image.scaled(across, down, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
            order = list(range(across * down))
            chance.shuffle(order)
            pen.setWidthF(long / 3)
            for n in order:
                x, y, lean = (n % across + chance.random()) * w / across, (n // across + chance.random()) * h / down, chance.uniform(0.34, 0.94)
                dx, dy = lean * long / 3, (1 - lean * lean) ** 0.5 * long / 3
                pen.setColor(QColor(colours[4 * n], colours[4 * n + 1], colours[4 * n + 2], 215))
                p.setPen(pen)
                p.drawLine(QPointF(x - dx, y - dy), QPointF(x + dx, y + dy))
    return _over(image, paint)


# The first ones can also be drawn while a video plays (ui.screen.LIVE)
EFFECTS = {
    "sharpen": (tr("Skarpere"), lambda i: _more(i, blurred(i, 0.0012))),
    "sepia": (tr("Sepia"), lambda i: mapped(_grey(i), SEPIA)),
    "bw": (tr("Svart-hvitt"), _grey),
    "warm": (tr("Varmere"), lambda i: mapped(i, WARM)),
    "grain": (tr("Filmkorn"), _grain),
    "saturate": (tr("Metning"), lambda i: _more(i, _grey(i))),
    "soft": (tr("Mykt fokus"), lambda i: painted(i, blurred(i, 0.01), opacity=0.6)),
    "glow": (tr("Glød"), _glow),
    "vignette": (tr("Vignett"), _vignette),
    "lomo": (tr("Lomo"), lambda i: _vignette(mapped(i, CROSS), 220)),
    "sixties": (tr("1960-tallet"), lambda i: mapped(i, FADED)),
    "infrared": (tr("Infrarød"), lambda i: _glow(mapped(_grey(i, None), FILM), 0.35)),
    "duotone": (tr("Tofarget"), lambda i: mapped(_grey(i), DUO)),
    "posterize": (tr("Plakat"), lambda i: mapped(i, STEPS)),
    "invert": (tr("Negativ"), lambda i: mapped(i, INVERT)),
    "hdr": (tr("HDR"), lambda i: _more(i, blurred(i, 0.02))),
    "boost": (tr("Forsterk"), lambda i: _more(mapped(i, PUNCH), _grey(mapped(i, PUNCH)))),
    "cross": (tr("Krysset"), lambda i: mapped(i, DEVELOPED)),
    "heat": (tr("Varmekart"), lambda i: mapped(_grey(i), HEAT)),
    "soften": (tr("Mykne"), lambda i: blurred(i, 0.003)),
    "holga": (tr("Holga"), lambda i: _grain(_vignette(mapped(_grey(i), TOY), 235))),
    "tint": (tr("Fargetone"), _tint),
    "filtered": (tr("Fargefilter"), _filtered),
    "graduated": (tr("Himmel"), _graduated),
    "focal_bw": (tr("Fargepunkt"), lambda i, spot: _around(i, _grey(i), spot, 0.2, 0.4)),
    "zoom": (tr("Fokuszoom"), _zoomed),
    "orton": (tr("Orton"), _orton),
    "cinema": (tr("Cinemascope"), _cinemascope),
    "pixels": (tr("Piksler"), _squares),
    "calm": (tr("Mindre støy"), _calm),
    "point": (tr("Framhev"), lambda i, spot: _around(i, mapped(i, DIM), spot, 0.16, 0.3)),
    "mosaic": (tr("Mosaikk"), _mosaic),
    "retro": (tr("Retro"), _retro),
    "oil": (tr("Oljemaleri"), _oil),
    "pencil": (tr("Blyant"), _pencil),
    "neon": (tr("Neon"), _neon),
    "comic": (tr("Tegneserie"), _comic),
    "border": (tr("Ramme"), _border),
    "shadow": (tr("Skygge"), _shadow),
    "museum": (tr("Museum"), _museum),
    "polaroid": (tr("Polaroid"), _polaroid),
}
# Those that have a colour, and the one they start with
TINTED = {"tint": "#3b7dc4", "filtered": "#c0392b", "graduated": "#3b7dc4", "neon": "#4f9a5b", "border": "#ffffff", "shadow": "#ffffff",
          "museum": "#ffffff"}
SPOTTED = {"focal_bw", "zoom", "point"}                  # the user points at what they are about
SIZED = {"pixels", "mosaic", "border", "shadow", "museum", "polaroid"}        # the strength is how large, and not how much shows through


FRAMED = "border", "shadow", "museum", "polaroid"


def with_effect(image: QImage, name: str, strength: int, tint: str = "", spot: tuple[float, float] = (0.5, 0.5)) -> QImage:
    if not strength:
        return image
    see_through = image.hasAlphaChannel()
    if see_through and name in FRAMED:          # there is something behind it now
        whole = QImage(image.size(), QImage.Format.Format_RGB32)
        whole.fill(QColor("white"))
        image, see_through = painted(whole, image), False
    solid = image.convertToFormat(QImage.Format.Format_RGBX8888)
    solid.setColorSpace(QColorSpace())          # with one, Qt makes other greys, and the copy would differ
    given = ([strength / 100] if name in SIZED else []) + ([tint or TINTED[name]] if name in TINTED else []) + ([spot] if name in SPOTTED else [])
    out = EFFECTS[name][1](solid, *given)
    if strength < 100 and name not in SIZED:
        out = painted(solid, out, opacity=strength / 100)
    if see_through:                             # exactly as see-through as before
        out = out.convertToFormat(QImage.Format.Format_RGBA8888)
        out.setAlphaChannel(image.convertToFormat(QImage.Format.Format_Alpha8))
    return out
