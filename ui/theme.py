"""Design tokens, icons and the style sheet.

Surfaces are plain greys so that the photographs are the only colour on screen.
Five colours have one job: telling the kinds of sources apart.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, fields, replace

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QPen, QColor, QFont, QGuiApplication, QIcon, QMouseEvent, QPainter, QPainterPath, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QLabel, QPushButton, QSizePolicy, QSlider, QStyle, QStyledItemDelegate, QStyleOptionComboBox, QStyleOptionSlider, QStylePainter

from core import config


@dataclass(frozen=True)
class Theme:
    canvas: QColor
    panel: QColor
    raised: QColor
    line: QColor
    text: QColor
    muted: QColor
    placeholder: QColor
    hover: QColor
    edge: QColor        # borders that show where a field is
    accent: QColor
    on_accent: QColor
    star: QColor
    red: QColor         # starred, albums, tags, years, people
    yellow: QColor
    green: QColor
    blue: QColor
    pink: QColor
    link: QColor        # words to click on
    track: QColor       # what a slider or a scroll bar moves along
    faint: QColor       # words on a button that cannot be used now
    water: QColor       # the sea under the map tiles


def _t(*c: str) -> Theme:
    return Theme(*(QColor(x) for x in c))


LIGHT = _t("#ffffff", "#f4f4f4", "#ffffff", "#dcdcdc", "#1f1f1f", "#616161", "#e8e8e8", "#e7e7e7", "#858585", "#1565d8",
           "#ffffff", "#ffc83d", "#d3201a", "#9a6a00", "#128036", "#1565d8", "#c03080", "#1565d8", "#8a8a8a", "#878787", "#aad3df")
DARK = _t("#1c1c1c", "#262626", "#333333", "#404040", "#f3f3f3", "#ababab", "#303030", "#363636", "#7c7c7c", "#5aa5ff",
          "#0b1b2e", "#ffc83d", "#ff6a63", "#ffc13b", "#4fd173", "#5aa5ff", "#f394c6", "#5aa5ff", "#747474", "#737373", "#5d7379")
# On glass the colours behind the words change, so weak words and links must be stronger, and marks let the glass through.
LIGHT_GLASS = replace(LIGHT, edge=QColor("#6a6a6a"), track=QColor("#757575"), faint=QColor("#8c8c8c"), muted=QColor("#4c4c4c"), link=QColor("#0b4fae"), line=QColor(0, 0, 0, 38), hover=QColor(0, 0, 0, 20))
DARK_GLASS = replace(DARK, edge=QColor("#a6a6a6"), track=QColor("#989898"), faint=QColor("#828282"), muted=QColor("#c6c6c6"), link=QColor("#8fc3ff"), line=QColor(255, 255, 255, 46), hover=QColor(255, 255, 255, 26))


BODY, CAPTION, TITLE = 14, 12, 22           # pixels at 100 % text size; the Windows text size grows them from here

_scale = 1.0                                # the Windows text size, read from the registry, 1.0 to 2.25


def scale() -> float:
    """How much the words grow with the Windows text size setting."""
    return _scale


def _read() -> float:
    """The text size the user chose in Windows (Settings, Accessibility), as a factor."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Accessibility") as key:
        return min(2.25, max(1.0, winreg.QueryValueEx(key, "TextScaleFactor")[0] / 100))


def refresh_scale() -> bool:
    """Read it again; True when it changed, so the window can paint the words anew."""
    global _scale
    try:
        now = _read()
    except OSError:
        now = 1.0
    changed = now != _scale
    _scale = now
    return changed


def px(n: int) -> int:
    """A size in pixels that grows with the Windows text size."""
    return max(1, round(n * _scale))
MODES = {"system": Qt.ColorScheme.Unknown, "light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}


glassy = False                              # set by ui/glass.py


def dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def theme() -> Theme:
    return (DARK_GLASS if glassy else DARK) if dark() else LIGHT_GLASS if glassy else LIGHT


def set_mode(mode: str) -> None:
    QGuiApplication.styleHints().setColorScheme(MODES.get(mode, Qt.ColorScheme.Unknown))


def font(size: int = BODY, strong: bool = False) -> QFont:
    f = QFont("Segoe UI Variable Display" if size >= 20 else "Segoe UI Variable Text")
    f.setFamilies([f.family(), "Segoe UI"])
    f.setPixelSize(px(size))
    f.setWeight(QFont.Weight.DemiBold if strong else QFont.Weight.Normal)
    return f


# ---- icons: the font Windows itself uses
GLYPHS = {
    "collage": "\ue8a9", "pen": "\ued63", "marker": "\ue7e6", "line": "\ue738", "arrow": "\ue72a", "box": "\ue739", "ring": "\uea3a",
    "hide": "\ued1a", "dropper": "\uef3c", "split": "\ue89a", "patch": "\ue75c", "text": "\ue8d2", "eye": "\ue7b3", "download": "\ue896", "photos": "\ue91b", "star": "\ue734", "star_fill": "\ue735", "people": "\ue716", "album": "\ue7aa",
    "tag": "\ue8ec", "year": "\ue787", "today": "\ue8bf", "trash": "\ue74d", "lock": "\ue72e", "unlock": "\ue785", "search": "\ue721",
    "upload": "\ue898", "refresh": "\ue72c", "settings": "\ue713", "sun": "\ue706", "moon": "\ue708", "stop": "\ue71a",
    "tools": "\ue90f", "brush": "\ue771", "letters": "\ue8d2", "sort": "\ue8cb", "full": "\ue740", "sound": "\ue767", "silent": "\ue74f", "full_end": "\ue73f", "select_all": "\ue73a", "select_none": "\ue739", "globe": "\ue774", "falling": "\ue74b", "video": "\ue714", "whole": "\ue9a6", "actual": "\ue8a3", "own_size": "\ue73f", "width": "\ue8ab", "height": "\ue8cb", "fill": "\ue740", "export": "\uede1", "more": "\ue712", "pin": "\ue718", "close": "\ue711", "right": "\ue76c",
    "down": "\ue70d", "left": "\ue76b", "back": "\ue72b", "slides": "\ue786", "turn": "\ue7ad", "crop": "\ue7a8",
    "movie": "\ue8b2", "undo": "\ue7a7", "save": "\ue74e", "save_copy": "\uea35", "info": "\ue946", "play": "\ue768", "pause": "\ue769", "place": "\ue707",
    "filter": "\ue71c", "camera": "\ue722", "zoom_in": "\ue8a3", "zoom_out": "\ue71f", "check": "\ue73e", "file": "\ue8a5",
    "grid": "\uf0e2", "print": "\ue749", "plus": "\ue710", "minus": "\ue738", "history": "\ue81c", "reset": "\ue777", "edit": "\ue70f", "duplicates": "\ue8c8", "folder": "\ue8b7", "open": "\ue8a7", "pc": "\ue7f4", "server": "\ue753", "up": "\ue74a", "enhance": "\ue945", "contrast": "\ue7a1", "colour": "\ue790", "redo": "\ue7a6", "compare": "\ue8ab", "add_person": "\ue8fa",
}


def paint_icon(p: QPainter, name: str, rect: QRectF, color: QColor) -> None:
    p.save()
    if name in ("flip_h", "flip_v"):                # not in the icon font
        p.translate(rect.center())
        if name == "flip_v":
            p.rotate(90)
        s = rect.width() / 16
        p.scale(s, s)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(color)
        p.drawLine(QPointF(0, -7), QPointF(0, 7))
        p.drawPolygon(QPolygonF([QPointF(-2.5, -5), QPointF(-2.5, 5), QPointF(-7, 5)]))
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(2.5, -5), QPointF(2.5, 5), QPointF(7, 5)]))
    else:
        f = QFont("Segoe Fluent Icons")
        f.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
        f.setPixelSize(int(rect.height()))
        f.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)     # no coloured edges
        p.setFont(f)
        p.setPen(color)
        if name == "turn_left":
            p.translate(rect.center())
            p.scale(-1, 1)
            p.translate(-rect.center())
            name = "turn"
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, GLYPHS[name])
    p.restore()


def icon(name: str, color: QColor | None = None, size: int = 16, gap: int = 0) -> QIcon:
    """gap: empty space after the icon; Qt has no setting for the distance to the label."""
    t, out = theme(), QIcon()
    faded = QColor(t.muted)
    faded.setAlpha(110)
    for mode, c in ((QIcon.Mode.Normal, color or t.text), (QIcon.Mode.Disabled, faded)):
        pm = QPixmap((size + gap) * 2, size * 2)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        paint_icon(p, name, QRectF(0, 0, size, size), c)
        p.end()
        out.addPixmap(pm, mode)
    return out


def round_pixmap(pm: QPixmap, size: int, gap: int = 0) -> QPixmap:
    """The middle of a picture as a circle, with empty space after it."""
    out, circle = QPixmap((size + gap) * 2, size * 2), QRectF(0, 0, size * 2, size * 2)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addEllipse(circle)
    p.setClipPath(path)
    side = min(pm.width(), pm.height())
    p.drawPixmap(circle, pm, QRectF((pm.width() - side) / 2, (pm.height() - side) / 2, side, side))
    p.end()
    out.setDevicePixelRatio(2)
    return out


class Button(QPushButton):
    """An icon, optionally with a label. kind: 'quiet' (default), 'plain' or 'primary'."""

    def __init__(self, glyph: str, text: str = "", tip: str = "", slot=None, kind: str = "quiet"):
        super().__init__(text)
        self.glyph = glyph
        self.setProperty("kind", kind)
        self.setProperty("bare", not text)
        self.gap, self.side = 6 if text else 0, 16
        self.setIconSize(QSize(16 + self.gap, 16))
        self.setToolTip(tip)
        if not text:
            self.setAccessibleName(tip.split(" (")[0])     # with a label, Qt reads the label
        if slot:
            self.clicked.connect(lambda: slot())
        self.restyle()

    def enlarge(self, side: int, width: int) -> None:
        """For what is used all the time, and hit without looking."""
        self.side = side
        self.setIconSize(QSize(side, side))
        self.setMinimumWidth(width)
        self.restyle()

    def shorten(self, text: str) -> None:
        """Only the icon when there is no room for the words, or the words again."""
        if not self.accessibleName():
            self.setAccessibleName(self.text().replace("&", ""))
        self.setText(text)
        self.setProperty("bare", not text)
        self.gap = 6 if text else 0
        self.setIconSize(QSize(16 + self.gap, 16))
        self.restyle()
        self.style().polish(self)

    def set_glyph(self, glyph: str) -> None:
        if glyph != self.glyph:
            self.glyph = glyph
            self.restyle()

    def restyle(self) -> None:
        if self.glyph:
            self.setIcon(icon(self.glyph, theme().on_accent if self.property("kind") == "primary" else None,
                              self.side, self.gap))


def signed(button: QPushButton, glyph: str) -> QPushButton:
    """An icon on a button in a dialog, after its kind is set. The same ones everywhere: a cross for leaving, a disk for saving."""
    button.setProperty("signed", True)
    button.setIconSize(QSize(16 + config.SIGN_GAP, 16))
    button.setIcon(icon(glyph, theme().on_accent if button.property("kind") == "primary" else None, 16, config.SIGN_GAP))
    button.style().polish(button)               # those in a message have their look already
    return button


class ShortLabel(QLabel):
    """One line that is shortened with an ellipsis when there is no room. The tooltip has all of it."""

    def __init__(self, text: str = "", mode=Qt.TextElideMode.ElideRight):
        super().__init__(textFormat=Qt.TextFormat.PlainText)
        self.mode = mode
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def sizeHint(self) -> QSize:
        one = self.fontMetrics().height() + self.contentsMargins().top() + self.contentsMargins().bottom()
        return QSize(super().sizeHint().width(), one)   # it draws one line, so it takes one line

    def minimumSizeHint(self) -> QSize:
        return QSize(40, self.fontMetrics().height())

    def paintEvent(self, _e) -> None:
        p, room = QPainter(self), self.contentsRect()
        p.setPen(self.palette().color(self.foregroundRole()) if self.property("muted") else theme().text)
        text = self.fontMetrics().elidedText(self.text(), self.mode, room.width())
        p.drawText(room, Qt.AlignmentFlag.AlignVCenter, text)


class Check(QCheckBox):
    """A box to tick, drawn here because Windows' own disappears against our colours."""
    BOX = 18

    def sizeHint(self) -> QSize:
        words = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, self.text())
        return QSize(self.BOX + 10 + words.width() + 4, max(28, words.height() + 6))

    minimumSizeHint = sizeHint

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1, (self.height() - self.BOX) / 2, self.BOX, self.BOX)
        on = self.isChecked()
        p.setPen(QPen(t.text if on and self.hasFocus() else t.accent if on or self.hasFocus() else t.edge, 2 if self.hasFocus() else 1))
        p.setBrush(t.accent if on else t.canvas)
        p.drawRoundedRect(box, 4, 4)
        if on:
            paint_icon(p, "check", box.adjusted(3, 3, -3, -3), t.on_accent)
        p.setPen(t.text if self.isEnabled() else t.muted)
        p.drawText(self.rect().adjusted(self.BOX + 10, 0, 0, 0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextShowMnemonic, self.text())


class Toggle(Check):
    """Turns a whole part of the app on or off. Told by where the knob is as well as by the colour."""
    WIDE, HIGH = 40, 20

    def sizeHint(self) -> QSize:
        words = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, self.text())
        return QSize(self.WIDE + 14 + words.width() + 4, max(32, words.height() + 6))

    minimumSizeHint = sizeHint

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1, (self.height() - self.HIGH) / 2, self.WIDE - 2, self.HIGH)
        on = self.isChecked()
        p.setPen(QPen(t.text if on and self.hasFocus() else t.accent if on or self.hasFocus() else t.edge, 2 if self.hasFocus() else 1))
        p.setBrush(t.accent if on else t.canvas)
        p.drawRoundedRect(box, self.HIGH / 2, self.HIGH / 2)
        knob = QRectF(0, 0, 12, 12)
        knob.moveCenter(box.center())
        knob.moveLeft(box.right() - 16 if on else box.left() + 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.on_accent if on else t.edge)
        p.drawEllipse(knob)
        p.setPen(t.text if self.isEnabled() else t.muted)
        p.drawText(self.rect().adjusted(self.WIDE + 14, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextShowMnemonic, self.text())


class Slider(QSlider):
    """Goes to where it is clicked, and can be dragged on from there."""

    def mousePressEvent(self, e) -> None:
        if e.buttons() != Qt.MouseButton.LeftButton or self.minimum() == self.maximum():
            return super().mousePressEvent(e)
        how = QStyleOptionSlider()
        self.initStyleOption(how)
        part = lambda which: self.style().subControlRect(QStyle.ComplexControl.CC_Slider, how, which, self)
        handle, groove = part(QStyle.SubControl.SC_SliderHandle), part(QStyle.SubControl.SC_SliderGroove)
        x = e.position().x()
        if not handle.left() <= x <= handle.right():
            self.setSliderDown(True)            # as if it was dragged here
            self.setSliderPosition(QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), round(x - groove.left() - handle.width() / 2),
                groove.width() - handle.width(), how.upsideDown))
        # The handle is under the pointer now, also for somebody who clicked a little above or below it. Qt takes over from here.
        super().mousePressEvent(QMouseEvent(e.type(), QPointF(x, handle.center().y()), e.scenePosition(), e.globalPosition(),
                                            e.button(), e.buttons(), e.modifiers()))

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if self.isSliderDown() and e.button() == Qt.MouseButton.LeftButton:     # never left behind: the video could not move it
            self.setSliderDown(False)


class Rows(QStyledItemDelegate):
    """The rows in a list under a combo box. Qt would have coloured the picture on the chosen one."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if option.state & QStyle.StateFlag.State_Selected and not option.icon.isNull():
            picture = option.icon.pixmap(option.decorationSize, option.widget.devicePixelRatioF())
            option.icon = QIcon(picture)
            option.icon.addPixmap(picture, QIcon.Mode.Selected)


class Choice(QComboBox):
    """A combo box with the same arrow as everything else, and an icon for each choice if it has any."""
    glyphs: tuple[str, ...] = ()
    SHORT = 60
    short = False                               # only the icon, when there is no room for the words
    _backdrop = None

    def __init__(self, parent=None, **named):
        super().__init__(parent, **named)
        self.setItemDelegate(Rows(self))        # Qt's own for this list does not follow the style sheet
        self.setMaxVisibleItems(config.LIST_ROWS)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)         # not from the wheel

    def wheelEvent(self, e) -> None:
        """Someone who scrolls past it has not asked for another choice."""
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()

    def shorten(self, short: bool) -> None:
        if short != self.short:
            self.short = short
            self.updateGeometry()
            self.update()

    def showPopup(self) -> None:
        from ui.glass import Backdrop           # which needs the colours here
        if not self._backdrop:
            box = self.view().window()
            box.setFrameShape(QFrame.Shape.NoFrame)
            box.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
            for w in (box, self.view(), self.view().viewport()):
                w.setAutoFillBackground(False)  # the glass is behind it
            self._backdrop = Backdrop(box, lambda: self.window())
        self.view().setMinimumWidth(super().sizeHint().width() + 8 if self.short else 0)
        super().showPopup()

    def set_glyphs(self, *glyphs: str) -> None:
        self.glyphs = glyphs
        self.setIconSize(QSize(20, 16))
        self.restyle()

    def restyle(self) -> None:
        for i, glyph in enumerate(self.glyphs):
            self.setItemIcon(i, icon(glyph, gap=4))

    def paint_sign(self, p: QPainter, place: QRectF) -> None:
        """What is chosen, when there is only room for its icon."""
        if self.glyphs:
            paint_icon(p, self.glyphs[max(0, self.currentIndex())], place, theme().text)

    def sizeHint(self) -> QSize:
        size = super().sizeHint() + QSize(8, 0)         # Qt forgets the arrow, and cuts the last letter
        return QSize(self.SHORT, size.height()) if self.short else size

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint() if self.glyphs else super().minimumSizeHint()

    def paintEvent(self, e) -> None:
        if self.short:
            p, option = QStylePainter(self), QStyleOptionComboBox()
            self.initStyleOption(option)
            p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
            self.paint_sign(p, QRectF(12, self.height() / 2 - 8, 16, 16))
        else:
            super().paintEvent(e)
        paint_icon(QPainter(self), "down", QRectF(self.width() - 22, self.height() / 2 - 5, 10, 10), theme().muted)


def mark(action, glyph: str):
    """An icon on a choice in a menu; `restyle` in the window draws it again when the theme changes."""
    action.setProperty("glyph", glyph)
    action.setIcon(icon(glyph))
    return action


def paint_title_bar(window, surface: QColor | None = None) -> None:
    """Let the Windows title bar continue what is below it instead of using the accent colour."""
    try:
        t, dwm, hwnd = theme(), ctypes.windll.dwmapi, ctypes.c_void_p(int(window.winId()))
        for attribute, value in ((20, int(dark())), (35, _ref(surface or t.panel)), (36, _ref(t.text))):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), 4)
    except (AttributeError, OSError):
        pass                                        # Windows 10 keeps its own colour


def _ref(c: QColor) -> int:
    return c.red() | c.green() << 8 | c.blue() << 16


def field() -> QColor:
    """Behind what can be filled in. On glass it is a darker or lighter piece of it."""
    c = QColor(theme().canvas)
    c.setAlpha(110 if glassy else 255)
    return c


def _css(c: QColor, alpha: int = 255) -> str:
    a = min(alpha, c.alpha())
    return c.name() if a == 255 else f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"


def stylesheet() -> str:
    now = theme()
    t = {f.name: _css(getattr(now, f.name)) for f in fields(Theme)}
    t["field"] = _css(field())
    t["window"] = "transparent" if glassy else t["panel"]           # Backdrop has painted it already
    return f"""
    QWidget {{ color: {t['text']}; font-family: 'Segoe UI Variable Text','Segoe UI'; font-size: {px(BODY)}px; }}
    QToolTip {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line']}; padding: 5px 8px; font-size: {px(CAPTION)}px; }}
    QLabel, QCheckBox, QStackedWidget, QScrollArea, QTreeWidget {{ background: transparent; }}
    QMainWindow {{ background: {t['canvas']}; }}
    QDialog {{ background: {t['panel']}; }}
    QLabel[muted="true"] {{ color: {t['muted']}; }}
    QLabel[heading="true"] {{ font-weight: 600; }}
    QLabel[found="true"] {{ color: {t['accent']}; }}
    QListWidget[index="true"] {{ background: transparent; border: none; outline: none; }}
    QListWidget[index="true"]::item {{ border-radius: 6px; padding-left: 8px; color: {t['text']}; }}
    QListWidget[index="true"]::item:hover, QListWidget[index="true"]::item:selected {{ background: {t['hover']}; }}
    QLabel[problem="true"] {{ color: {t['red']}; }}
    QLabel[small="true"] {{ font-size: {px(CAPTION)}px; }}
    QLabel[title="true"] {{ font-family: 'Segoe UI Variable Display','Segoe UI'; font-size: {px(TITLE)}px; font-weight: 600; }}
    QWidget[canvas="true"] {{ background: {t['canvas']}; }}

    QKeySequenceEdit {{ background: transparent; border: none; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit {{ background: {t['field']}; border: 1px solid {t['edge']}; border-radius: 6px; padding: 0 10px; min-height: 34px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateTimeEdit:focus {{ border: 2px solid {t['accent']}; padding: 0 9px; min-height: 32px; }}
    QPlainTextEdit {{ background: {t['field']}; border: 1px solid {t['edge']}; border-radius: 6px; padding: 4px 6px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; placeholder-text-color: {t['muted']}; }}
    QPlainTextEdit:focus {{ border: 2px solid {t['accent']}; padding: 3px 5px; }}
    QLineEdit {{ placeholder-text-color: {t['muted']}; }}
    QLineEdit:read-only {{ background: transparent; border-color: transparent; }}
    QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {t['faint']}; border-color: {t['line']}; }}
    QDateTimeEdit::drop-down {{ border: none; width: 34px; }}
    QDateTimeEdit::down-arrow {{ image: none; }}
    QDateTimeEdit:disabled {{ color: {t['faint']}; border-color: {t['line']}; }}
    QCalendarWidget, QCalendarWidget QWidget {{ background: transparent; alternate-background-color: transparent; }}
    QCalendarWidget QToolButton {{ border: none; border-radius: 6px; padding: 6px 8px; font-weight: 600; color: {t['text']}; }}
    QCalendarWidget QToolButton:hover {{ background: {t['hover']}; }}
    QCalendarWidget QToolButton:focus {{ border: 2px solid {t['accent']}; padding: 4px 6px; }}
    QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
    QCalendarWidget QMenu {{ background: {t['raised']}; }}
    QCalendarWidget QSpinBox {{ background: {t['raised']}; min-width: 64px; }}
    QCalendarWidget QAbstractItemView {{ border: none; outline: none; padding: 4px; selection-background-color: transparent; }}
    QComboBox {{ combobox-popup: 0; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox QAbstractItemView {{ background: transparent; border: none; padding: 4px; outline: none; }}
    QComboBox QAbstractItemView::item {{ color: {t['text']}; padding: 7px 10px; border-radius: 4px; }}
    QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{ background: {t['hover']}; }}

    QPushButton {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 6px; padding: 0 14px; min-height: 34px; }}
    QPushButton:hover {{ background: {t['hover']}; }}
    QPushButton:focus {{ border: 2px solid {t['accent']}; }}
    QPushButton:disabled {{ color: {t['faint']}; }}
    QPushButton[signed="true"] {{ padding: 0 16px 0 12px; }}
    QMessageBox, QDialogButtonBox {{ button-layout: 3; }}
    QPushButton[kind="quiet"] {{ background: transparent; border: 2px solid transparent; padding: 0 10px; min-height: 32px; }}
    QPushButton[kind="quiet"]:hover {{ background: {t['hover']}; }}
    QPushButton[kind="quiet"]:pressed, QPushButton[kind="quiet"]:checked {{ background: {t['line']}; }}
    QPushButton[kind="quiet"]:focus {{ border-color: {t['accent']}; }}
    QPushButton[kind="quiet"]:checked:focus {{ border-color: {t['text']}; }}
    QPushButton[marked="true"] {{ padding: 0 32px 0 10px; }}
    QPushButton[flush="true"] {{ padding: 0 8px 0 0; }}
    QPushButton[flush="true"]:hover {{ background: transparent; color: {t['link']}; }}
    QPushButton[tab="true"] {{ padding: 0 6px; }}
    QPushButton[bare="true"] {{ padding: 0; min-width: 34px; max-width: 34px; }}
    QPushButton[kind="primary"] {{ background: {t['accent']}; color: {t['on_accent']}; border: 1px solid {t['accent']}; font-weight: 600; }}
    QPushButton[kind="primary"]:focus {{ border: 2px solid {t['text']}; }}
    QPushButton[kind="primary"]:disabled {{ background: {t['line']}; color: {t['muted']}; border-color: {t['line']}; }}
    QPushButton[kind="link"] {{ background: transparent; color: {t['link']}; border: 2px solid transparent; border-radius: 4px; padding: 0; margin-left: -2px; min-height: 20px; text-align: left; }}
    QPushButton[kind="link"]:hover {{ text-decoration: underline; }}
    QPushButton[kind="link"]:focus {{ border-color: {t['accent']}; }}
    QPushButton[kind="coffee"] {{ background: #ffdd00; color: #000000; border: 1px solid #ffdd00; font-weight: 600; }}
    QPushButton[kind="coffee"]:hover {{ background: #ffe84d; }}
    QPushButton[kind="coffee"]:focus {{ border: 2px solid {t['text']}; }}
    QPushButton::menu-indicator {{ image: none; width: 0; }}

    QTreeWidget, QListWidget {{ border: none; outline: none; }}
    QListWidget {{ background: {t['canvas']}; }}
    PersonDialog QListWidget, LabelDialog QListWidget, JoinDialog QListWidget {{ border: 1px solid {t['line']}; border-radius: 8px; padding: 4px; }}
    PersonDialog QListWidget::item, LabelDialog QListWidget::item, JoinDialog QListWidget::item {{ padding: 4px 8px; border-radius: 6px; }}
    PersonDialog QListWidget::item:hover, LabelDialog QListWidget::item:hover, JoinDialog QListWidget::item:hover {{ background: {t['hover']}; }}
    PersonDialog QListWidget::item:selected, LabelDialog QListWidget::item:selected, JoinDialog QListWidget::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}
    QTreeWidget[framed="true"], QListWidget[framed="true"] {{ background: {t['canvas']}; border: 1px solid {t['line']}; border-radius: 8px; padding: 4px; }}
    QTreeWidget[framed="true"]::item, QListWidget[framed="true"]::item {{ padding: 4px 6px; border: none; }}
    QTreeWidget[framed="true"]::item:hover, QListWidget[framed="true"]::item:hover {{ background: {t['hover']}; }}
    QTreeWidget[framed="true"]::item:selected, QListWidget[framed="true"]::item:selected {{ background: {t['line']}; color: {t['text']}; }}
    QTreeWidget[framed="true"] QHeaderView, QTreeWidget[framed="true"] QHeaderView::section {{ background: {t['canvas']}; color: {t['muted']}; border: none; }}
    QTreeWidget[framed="true"] QHeaderView::section {{ border-bottom: 1px solid {t['line']}; padding: 4px 6px 6px 6px; }}
    QTreeWidget[framed="true"] QScrollBar:vertical {{ background: {t['canvas']}; }}
    QRadioButton {{ background: transparent; spacing: 8px; min-height: 26px; }}
    QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid {t['edge']}; border-radius: 8px; background: {t['canvas']}; }}
    QRadioButton::indicator:hover {{ border-color: {t['accent']}; }}
    QRadioButton::indicator:checked {{ width: 6px; height: 6px; border: 5px solid {t['accent']}; background: {t['on_accent']}; }}
    QRadioButton::indicator:focus {{ border-color: {t['text']}; }}
    QRadioButton::indicator:disabled {{ border-color: {t['line']}; }}
    QPushButton[kind="card"] {{ min-height: 76px; border-radius: 8px; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    Lightbox QScrollBar:vertical, QListWidget QScrollBar:vertical {{ background: {t['canvas']}; }}
    Block QScrollBar:vertical {{ margin: 12px 0; }}
    QScrollBar::handle:vertical {{ background: {t['track']}; border-radius: 4px; min-height: 36px; margin: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['text']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: transparent; }}

    QSlider {{ background: transparent; min-height: 24px; }}
    QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {t['track']}; }}
    QSlider::sub-page:horizontal {{ border-radius: 2px; background: {t['accent']}; }}
    QSlider[both="true"]::sub-page:horizontal {{ background: {t['track']}; }}
    QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: {t['accent']}; }}
    QSlider::handle:horizontal:focus {{ background: {t['text']}; }}
    QSlider::handle:horizontal:disabled, QSlider::sub-page:horizontal:disabled {{ background: {t['line']}; }}

    QMenu {{ background: {t['raised']}; border: none; padding: 6px; }}
    QDialog[glass="true"], QMenu[glass="true"] {{ background: {t['window']}; }}
    QMenu::item {{ background: transparent; padding: 8px 16px 8px 12px; border-radius: 4px; }}
    QMenu::icon {{ padding-left: 10px; }}
    QMenu::icon:checked {{ background: {t['line']}; border-radius: 4px; }}
    QMenu::item:selected {{ background: {t['hover']}; }}
    QMenu::item:disabled {{ color: {t['faint']}; }}
    QMenu::separator {{ height: 1px; background: {t['line']}; margin: 6px 4px; }}
    QProgressBar {{ background: {t['line']}; border: none; border-radius: 3px; max-height: 6px; color: transparent; }}
    QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
    QListWidget#suggestions {{ background: {t['panel']}; border: 1px solid {t['edge']}; border-radius: 8px; }}
    QFrame#uploads {{ background: transparent; border: none; }}
    QFrame#uploads QListWidget {{ background: transparent; }}
    QFrame#uploads QListWidget QScrollBar:vertical {{ background: transparent; }}
    QFrame#uploads QProgressBar {{ background: {t['line']}; border: none; }}
    QFrame#uploads QProgressBar::chunk {{ background: {t['accent']}; }}
    QLabel#drop {{ background: transparent; color: {t['text']}; border: 3px dashed {t['accent']}; border-radius: 16px; font-size: {px(20)}px; font-weight: 600; }}
    QPushButton#regret {{ background: transparent; color: {t['link']}; border: none; border-left: 1px solid {t['muted']}; border-radius: 0; padding: 0 14px; min-height: 0; font-weight: 600; }}
    QPushButton#regret:hover, QPushButton#regret:focus {{ text-decoration: underline; }}
    QLabel#toast {{ background: transparent; color: {t['text']}; padding: 11px 18px; }}
    """
