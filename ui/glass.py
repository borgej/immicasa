"""Surfaces of glass: what lies behind them shows through, out of focus.

What is behind is drawn very small and stretched again, which costs next to nothing and looks like a blur. The veil, the
edges and the shadow only depend on the size, so they are drawn once. Every number that decides how it looks is in `Look`.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QWidget

from ui import theme as themes

SHADOW = 14                     # room around the glass for its shadow
RADIUS = 18
BLUR = 24                       # one point behind the glass stands for this many pixels
TINY = 24                       # longest side of the small copies of the pictures
TINY_KEPT = 3000
FRAMES_KEPT = 24
SMOOTH, STRETCH = Qt.TransformationMode.SmoothTransformation, Qt.AspectRatioMode.IgnoreAspectRatio


@dataclass(frozen=True, slots=True)
class Look:
    veil: float                 # how much of the panel's own colour lies over what is behind
    keep: float                 # how much of the light behind is let through; without this, white pictures drown the words
    towards: int                # what the rest becomes: 0 black, 255 white
    vivid: float                # colours behind are made this much stronger
    shadow: int                 # each of the layers in the shadow, 0–255
    sheen: tuple[int, int, int]             # white from the top, just below it, and at the bottom
    rim: tuple[tuple[float, int, int], ...]     # along the edge: place, grey, strength
    muted: str                  # weak words, links and marks need colours of their own to be read here
    accent: str


DARK = Look(.70, .5, 0, 1.6, 9, (20, 3, 8), ((0, 255, 170), (.35, 255, 70), (1, 255, 38)), "#c6c6c6", "#8fc3ff")
LIGHT = Look(.72, .5, 255, 1.6, 4, (120, 20, 50), ((0, 255, 255), (.4, 255, 190), (1, 0, 46)), "#4c4c4c", "#0b4fae")


def look() -> Look:
    return DARK if themes.theme() is themes.DARK else LIGHT


def wanted() -> bool:
    """Windows has a switch for this, under Accessibility: Transparency effects."""
    key = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    return int(QSettings(key, QSettings.Format.NativeFormat).value("EnableTransparency", 1)) != 0


def calm(c: QColor) -> QColor:
    """A colour behind the glass, brought closer to the panel so that words over it can always be read."""
    k = look()
    strong = QColor.fromHsv(max(0, c.hue()), min(255, int(c.saturation() * k.vivid)), c.value())
    return QColor(*(int(k.towards + (v - k.towards) * k.keep) for v in (strong.red(), strong.green(), strong.blue())))


class Small:
    """Tiny copies of the pictures, calmed once and for all."""

    def __init__(self):
        self._made: OrderedDict[tuple, QPixmap] = OrderedDict()

    def get(self, pm: QPixmap) -> QPixmap:
        key = pm.cacheKey(), look() is DARK
        tiny = self._made.get(key)
        if tiny is None:
            image = pm.toImage().scaled(TINY, TINY, Qt.AspectRatioMode.KeepAspectRatio, SMOOTH)
            tiny = self._made[key] = QPixmap.fromImage(calmed(image))
            while len(self._made) > TINY_KEPT:
                self._made.popitem(last=False)
        else:
            self._made.move_to_end(key)
        return tiny


def calmed(image: QImage) -> QImage:
    """Only for small images: every point is worked out here."""
    out = image.convertToFormat(QImage.Format.Format_RGB32)
    for y in range(out.height()):
        for x in range(out.width()):
            out.setPixelColor(x, y, calm(out.pixelColor(x, y)))
    return out


def out_of_focus(size: QSize, draw: Callable[[QPainter], None], blur: int = BLUR) -> QPixmap:
    """draw(painter) paints what is behind an area of this size, in its own pixels. The colours should be calm already."""
    pm = QPixmap(max(2, size.width() * 2 // blur), max(2, size.height() * 2 // blur))
    pm.fill(calm(themes.theme().canvas))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.scale(pm.width() / max(1, size.width()), pm.height() / max(1, size.height()))
    draw(p)
    p.end()
    # half the size and up again: twice through a soft filter hides the squares
    half = pm.scaled(max(2, pm.width() // 2), max(2, pm.height() // 2), STRETCH, SMOOTH)
    return half.scaled(max(2, size.width() // 4), max(2, size.height() // 4), STRETCH, SMOOTH)


def glow(image: QImage) -> QPixmap:
    """Only the colours of a picture, for surfaces with nothing behind them."""
    few = calmed(image.scaled(3, 5, STRETCH, SMOOTH))
    return QPixmap.fromImage(few.scaled(12, 20, STRETCH, SMOOTH).scaled(60, 100, STRETCH, SMOOTH))


_frames: OrderedDict[tuple, QPixmap] = OrderedDict()


def _frame(size: QSize, radius: float, scale: float) -> QPixmap:
    """Shadow, veil, sheen and edges."""
    k, t = look(), themes.theme()
    key = size.width(), size.height(), radius, scale, k is DARK
    if key in _frames:
        _frames.move_to_end(key)
        return _frames[key]
    pm = QPixmap(size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    r = QRectF(QPointF(0, 0), size.toSizeF()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, k.shadow))
    for n in range(SHADOW, 0, -2):
        p.drawRoundedRect(r.adjusted(-n, 4 - n, n, min(n + 2, SHADOW)), radius + n, radius + n)
    veil = QColor(t.panel)
    veil.setAlphaF(k.veil)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)       # no shadow under the glass itself
    p.setBrush(veil)
    p.drawRoundedRect(r, radius, radius)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    sheen = QLinearGradient(r.topLeft(), r.bottomLeft())
    for at, white in zip((0, min(.45, 24 / max(1, r.height())), 1), k.sheen):
        sheen.setColorAt(at, QColor(255, 255, 255, white))
    p.setBrush(sheen)
    p.drawRoundedRect(r, radius, radius)
    rim = QLinearGradient(r.topLeft(), QPointF(r.x() + min(r.width(), r.height() * 3), r.bottom()))
    for at, grey, strength in k.rim:
        rim.setColorAt(at, QColor(grey, grey, grey, strength))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QBrush(rim), 1.2))
    p.drawRoundedRect(r.adjusted(.6, .6, -.6, -.6), radius, radius)
    p.end()
    _frames[key] = pm
    while len(_frames) > FRAMES_KEPT:           # one for each step while the window is being resized
        _frames.popitem(last=False)
    return pm


def paint(p: QPainter, size: QSize, back: QPixmap | None, radius: float = RADIUS) -> None:
    """Glass that fills `size`, apart from the room for the shadow."""
    r = QRectF(QPointF(0, 0), size.toSizeF()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
    if r.width() < 2 or r.height() < 2:
        return
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.setPen(Qt.PenStyle.NoPen)
    if back is None or back.isNull():
        p.setBrush(calm(themes.theme().canvas))
    else:
        brush = QBrush(back)
        brush.setTransform(QTransform.fromTranslate(r.x(), r.y()).scale(r.width() / back.width(), r.height() / back.height()))
        p.setBrush(brush)
    p.drawRoundedRect(r, radius, radius)
    p.drawPixmap(QPoint(0, 0), _frame(size, radius, p.device().devicePixelRatio()))


class Glass(QWidget):
    """Lies above another widget. `behind(area)` gives what is there, for an area in the pixels of the whole screen."""

    def __init__(self, parent: QWidget | None, behind: Callable[[QRect], QPixmap | None], radius: float = RADIUS):
        super().__init__(parent)
        self._behind, self.radius = behind, radius
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def inside(self) -> QRect:
        return self.rect().adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def place(self, area: QRect) -> None:
        """Where the glass itself should be; the shadow comes in addition."""
        self.setGeometry(area.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))

    def paintEvent(self, _e) -> None:
        r = self.inside()
        back = self._behind(QRect(self.mapToGlobal(r.topLeft()), r.size())) if r.isValid() else None
        p = QPainter(self)
        paint(p, self.size(), back, self.radius)
