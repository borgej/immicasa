"""Surfaces of glass: what lies behind them shows through, out of focus.

Bars and panels are `Glass` and lie above the pictures. Menus, lists and dialogs are windows of their own; they show a copy
of the window below them, made when they open. Without glass everything lies where it does, but nothing shows through.

What is behind is drawn very small and stretched again, which costs next to nothing and looks like a blur. The veil, the
edges and the shadow only depend on the size, so they are drawn once. Every number that decides how it looks is in `Look`.
"""

from __future__ import annotations

import ctypes
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap, QRegion, QTransform, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QWidget

from ui import theme as themes

SHADOW = 14                     # room around the glass for its shadow
EDGE = SHADOW                   # from a bar to what is around it
RADIUS = 18
BLUR = 24                       # one point behind the glass stands for this many pixels
TINY = 24                       # longest side of the small copies of the pictures
TINY_KEPT = 3000
FRAMES_KEPT = 24
FOLLOWED = {QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.ShowToParent, QEvent.Type.HideToParent, QEvent.Type.ZOrderChange, QEvent.Type.WinIdChange}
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


# the same surfaces for those who want nothing to show through
SOLID = {id(k): replace(k, veil=1.0, keep=0.0, sheen=(0, 0, 0)) for k in (DARK, LIGHT)}
_on = False


def look() -> Look:
    k = DARK if themes.dark() else LIGHT
    return k if _on else SOLID[id(k)]


def on() -> bool:
    return _on


def choose(mode: str) -> None:
    """"auto" follows Windows; otherwise "on" or "off"."""
    global _on
    _on = themes.glassy = wanted() if mode == "auto" else mode == "on"
    _frames.clear()


def wanted() -> bool:
    """Windows has a switch for this, under Accessibility: Transparency effects."""
    key = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    return int(QSettings(key, QSettings.Format.NativeFormat).value("EnableTransparency", 1)) != 0


def calm(c: QColor, k: Look | None = None) -> QColor:
    """A colour behind the glass, brought closer to the panel so that words over it can always be read."""
    k = k or look()
    strong = QColor.fromHsv(max(0, c.hue()), min(255, int(c.saturation() * k.vivid)), c.value())
    return QColor(*(int(k.towards + (v - k.towards) * k.keep) for v in (strong.red(), strong.green(), strong.blue())))


class Small:
    """Tiny copies of the pictures, calmed once and for all."""

    def __init__(self):
        self._made: OrderedDict[tuple, QPixmap] = OrderedDict()

    def get(self, pm: QPixmap) -> QPixmap:
        key = pm.cacheKey(), themes.dark()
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
    """calm() for every point. Only for small images."""
    source, k = image.convertToFormat(QImage.Format.Format_RGB32), look()
    data = bytearray(source.constBits())
    final = [int(k.towards + (v - k.towards) * k.keep) for v in range(256)]
    for at in range(0, len(data), 4):
        b, g, r = data[at], data[at + 1], data[at + 2]
        most = max(b, g, r)
        spread = most - min(b, g, r)
        if spread:
            more = min(k.vivid, most / spread)
            b, g, r = most - (most - b) * more, most - (most - g) * more, most - (most - r) * more
        data[at], data[at + 1], data[at + 2] = final[int(b)], final[int(g)], final[int(r)]
    return QImage(bytes(data), source.width(), source.height(), source.bytesPerLine(), QImage.Format.Format_RGB32).copy()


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


def glow(image: QImage, calm: bool = True) -> QPixmap:
    """Only the colours of a picture, for surfaces with nothing behind them. calm=False: they are calm already."""
    few = image.scaled(3, 5, STRETCH, SMOOTH)
    few = calmed(few) if calm else few
    return QPixmap.fromImage(few.scaled(12, 20, STRETCH, SMOOTH).scaled(60, 100, STRETCH, SMOOTH))


_frames: OrderedDict[tuple, QPixmap] = OrderedDict()


def _frame(size: QSize, radius: float, scale: float) -> QPixmap:
    """Shadow, veil, sheen and edges."""
    k, t = look(), themes.theme()
    key = size.width(), size.height(), radius, scale, themes.dark()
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


def pane(p: QPainter, size: QSize, back: QPixmap | None) -> None:
    """Glass that fills a whole window. Windows itself rounds the corners and draws the shadow."""
    k, t, area = look(), themes.theme(), QRectF(QPointF(0, 0), size.toSizeF())
    p.fillRect(area, calm(t.canvas) if back is None else t.panel)
    if back is not None:
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(area, back, QRectF(back.rect()))
    veil = QColor(t.panel)
    veil.setAlphaF(k.veil)
    p.fillRect(area, veil)
    sheen = QLinearGradient(0, 0, 0, area.height())
    for at, white in zip((0, min(.45, 24 / max(1, area.height())), 1), k.sheen):
        sheen.setColorAt(at, QColor(255, 255, 255, white))
    p.fillRect(area, sheen)


class Below:
    """A window as it was when something opened above it, small and out of focus."""

    def __init__(self, window: QWidget | None):
        self.area, self.small = QRect(), None
        self._made: OrderedDict[QRect, QPixmap] = OrderedDict()   # what is behind does not change while it is open
        if window is None or not _on or window.size().isEmpty():
            return
        self.area = QRect(window.mapToGlobal(QPoint(0, 0)), window.size())
        w, h = self.area.width(), self.area.height()
        image = QImage(max(2, w // BLUR), max(2, h // BLUR), QImage.Format.Format_RGB32)
        image.fill(themes.theme().canvas)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.scale(image.width() / w, image.height() / h)
        window.render(p, QPoint(0, 0))
        p.end()
        self.small = QPixmap.fromImage(calmed(image))

    def behind(self, area: QRect) -> QPixmap | None:
        if self.small is None:
            return None
        made = self._made.get(area)
        if made is None:

            def draw(p: QPainter) -> None:
                p.translate(-area.topLeft())
                p.drawPixmap(QRectF(self.area), self.small, QRectF(self.small.rect()))
            made = self._made[area] = out_of_focus(area.size(), draw)
            while len(self._made) > 4:
                self._made.popitem(last=False)
        else:
            self._made.move_to_end(area)
        return made


class Backdrop(QObject):
    """Turns a menu, a list or a dialog into glass."""

    def __init__(self, window: QWidget, below: Callable[[], QWidget | None]):
        super().__init__(window)
        self._window, self._which, self._below = window, below, None
        self._anew = QTimer(self, singleShot=True, interval=0)      # the style changes several times on end
        self._anew.timeout.connect(self._look)
        window.setProperty("glass", True)
        window.installEventFilter(self)

    def _look(self) -> None:
        if self._window.isVisible():
            self._below = Below(self._which())
            self._window.update()

    def eventFilter(self, w, e) -> bool:
        kind = e.type()
        if kind == QEvent.Type.Show and not e.spontaneous():
            self._below = Below(self._which())
            round_corners(w)
        elif kind == QEvent.Type.Hide:
            self._below = None
        elif kind == QEvent.Type.StyleChange:
            self._anew.start()
        elif kind == QEvent.Type.Move:
            w.update()
        elif kind == QEvent.Type.Paint:
            p = QPainter(w)
            back = self._below.behind(QRect(w.mapToGlobal(QPoint(0, 0)), w.size())) if self._below else None
            pane(p, w.size(), back)
            p.end()
        return False


def round_corners(window: QWidget) -> None:
    """Windows 11 also gives a window with round corners a shadow. Windows 10 leaves it as it is."""
    try:
        t, dwm, hwnd = themes.theme(), ctypes.windll.dwmapi, ctypes.c_void_p(int(window.winId()))
        for attribute, value in ((33, 2), (34, t.line.red() | t.line.green() << 8 | t.line.blue() << 16)):
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(ctypes.c_int(value)), 4)
    except (AttributeError, OSError):
        pass


class Menu(QMenu):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        Backdrop(self, lambda: parent.window() if parent else None)

    def addMenu(self, title: str) -> "Menu":
        """Qt would have made an ordinary one."""
        menu = Menu(self.parentWidget())
        menu.setTitle(title)
        super().addMenu(menu)
        return menu


class Dialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        Backdrop(self, lambda: parent.window() if parent else None)


class Message(QMessageBox):
    def __init__(self, sign: QMessageBox.Icon, title: str, text: str,
                 buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.NoButton, parent: QWidget | None = None):
        super().__init__(sign, title, text, buttons, parent)
        Backdrop(self, lambda: parent.window() if parent else None)

    def showEvent(self, e) -> None:
        self.layout().setContentsMargins(24, 22, 24, 20)        # Qt makes the layout anew each time the words change
        if ok := self.button(QMessageBox.StandardButton.Ok):
            themes.signed(ok, "check")
        super().showEvent(e)

    @classmethod
    def warning(cls, parent: QWidget, title: str, text: str) -> None:
        box = cls(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.Ok, parent)
        box.exec()
        box.deleteLater()


class Glass(QWidget):
    """Lies above another widget. `behind(area)` gives what is there, for an area in the pixels of the whole screen."""

    def __init__(self, parent: QWidget | None, behind: Callable[[QRect], QPixmap | None], radius: float = RADIUS):
        super().__init__(parent)
        self._behind, self.radius = behind, radius
        self._wall: Callable[[], QWidget] | None = None
        self._back: QPixmap | None = None               # what was behind at the last painting, for the ones that come after
        self._back_key: tuple | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._back_key = None                          # what is behind may have changed while it was hidden

    def refresh(self) -> None:
        """What is behind has changed, so the glass has to be drawn again from the new one."""
        self._back_key = None
        self.update()

    def float_over(self, wall: Callable[[], QWidget]) -> None:
        """For a bar that lies on something that scrolls: the mouse goes through its shadow, and the wheel through all of it."""
        self._wall = wall
        Shade(self)
        self.setMask(QRegion(self.inside()))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._wall:
            self.setMask(QRegion(self.inside()))

    def wheelEvent(self, e) -> None:
        if not self._wall:
            return super().wheelEvent(e)
        to = self._wall().viewport()
        QApplication.sendEvent(to, QWheelEvent(to.mapFromGlobal(e.globalPosition()), e.globalPosition(), e.pixelDelta(), e.angleDelta(),
                                               e.buttons(), e.modifiers(), e.phase(), e.inverted()))
        e.accept()

    def inside(self) -> QRect:
        return self.rect().adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def high(self, wide: int) -> int:
        """The height of the glass, without the shadow."""
        lay = self.layout()
        return (lay.heightForWidth(wide + 2 * SHADOW) if lay.hasHeightForWidth() else lay.sizeHint().height()) - 2 * SHADOW

    def place(self, area: QRect) -> None:
        """Where the glass itself should be; the shadow comes in addition."""
        self.setGeometry(area.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))

    def paintEvent(self, _e) -> None:
        r = self.inside()
        if _on and r.isValid():
            area = QRect(self.mapToGlobal(r.topLeft()), r.size())
            key = area, _on, themes.dark()
            if self._back_key != key or self._back is None:
                self._back, self._back_key = self._behind(area), key
            back = self._back
        else:
            back, self._back, self._back_key = None, None, None
        p = QPainter(self)
        paint(p, self.size(), back, self.radius)


class Under(Glass):
    """The glass below a bar that something else puts in its place. It follows the bar."""

    def __init__(self, bar: QWidget, behind: Callable[[QRect], QPixmap | None], radius: float = RADIUS):
        super().__init__(bar.parentWidget(), behind, radius)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._bar = bar
        bar.installEventFilter(self)
        self._follow()

    def _follow(self) -> None:
        bar = self._bar
        self.place(bar.geometry())
        self.setVisible(not bar.isHidden())
        self.stackUnder(bar)

    def eventFilter(self, w, e) -> bool:
        if w is self._bar and e.type() in FOLLOWED and self._bar.parentWidget() is self.parentWidget():
            self._follow()
        return False


class Shade(QWidget):
    """The shadow around a bar whose own mouse area ends where the glass does. It follows the bar."""

    def __init__(self, bar: Glass):
        super().__init__(bar.parentWidget())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self._bar = bar
        bar.installEventFilter(self)
        self._follow()

    def _follow(self) -> None:
        self.setGeometry(self._bar.geometry())
        self.setVisible(not self._bar.isHidden())
        self.stackUnder(self._bar)

    def eventFilter(self, w, e) -> bool:
        if w is self._bar and e.type() in FOLLOWED and self._bar.parentWidget() is self.parentWidget():
            self._follow()
        return False

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setClipRegion(QRegion(self.rect()) - QRegion(self._bar.inside()))
        p.drawPixmap(QPoint(0, 0), _frame(self.size(), self._bar.radius, self.devicePixelRatio()))


class Over(QObject):
    """Bars of glass that float over something that scrolls."""

    def __init__(self, page: QWidget, wall: QWidget, top: "Glass", bottom: "Glass | None" = None):
        """page holds the wall and the bars. The wall has set_pads(top, bottom)."""
        super().__init__(page)
        self._page, self._wall, self._top, self._bottom = page, wall, top, bottom
        self.rest = 0                           # taken at the bottom by something else
        for w in (page, wall, wall.viewport(), top, bottom):
            if w is not None:
                w.installEventFilter(self)
        for bar in (top, bottom):
            if bar is not None:
                bar.float_over(lambda: wall)

    def eventFilter(self, w, e) -> bool:
        kind = e.type()
        if (kind == QEvent.Type.LayoutRequest and w in (self._top, self._bottom) or kind == QEvent.Type.Resize and w in (self._page, self._wall, self._wall.viewport())
                or kind in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent) and w is self._bottom):
            self.arrange()
        return False

    def arrange(self) -> None:
        wall = self._wall.geometry()
        wide = self._wall.viewport().width() - 2 * EDGE
        high = self._top.high(wide)
        self._top.place(QRect(wall.x() + EDGE, wall.y() + EDGE, wide, high))
        below = 0
        if self._bottom is not None and not self._bottom.isHidden():
            below = self._bottom.high(wide) + EDGE
            self._bottom.place(QRect(wall.x() + EDGE, wall.bottom() + 1 - self.rest - below, wide, below - EDGE))
        self._wall.set_pads(EDGE + high, (self.rest or EDGE) + below)
        for bar in (self._top, self._bottom):
            if bar is not None:
                bar.raise_()
