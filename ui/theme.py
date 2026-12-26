"""Design tokens, icons and the style sheet.

Surfaces are plain greys so that the photographs are the only colour on screen.
Five colours have one job: telling the kinds of sources apart.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, fields

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QPen, QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QPushButton, QSizePolicy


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


def _t(*c: str) -> Theme:
    return Theme(*(QColor(x) for x in c))


LIGHT = _t("#ffffff", "#f4f4f4", "#ffffff", "#dcdcdc", "#1f1f1f", "#616161", "#e8e8e8", "#e7e7e7", "#858585", "#1565d8",
           "#ffffff", "#ffc83d", "#d3201a", "#9a6a00", "#128036", "#1565d8", "#c03080")
DARK = _t("#1c1c1c", "#262626", "#333333", "#404040", "#f3f3f3", "#ababab", "#303030", "#363636", "#7c7c7c", "#5aa5ff",
          "#0b1b2e", "#ffc83d", "#ff6a63", "#ffc13b", "#4fd173", "#5aa5ff", "#f394c6")

BODY, CAPTION, TITLE = 14, 12, 22           # pixels; Windows scales them with the display
MODES = {"system": Qt.ColorScheme.Unknown, "light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}


def theme() -> Theme:
    return DARK if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else LIGHT


def set_mode(mode: str) -> None:
    QGuiApplication.styleHints().setColorScheme(MODES.get(mode, Qt.ColorScheme.Unknown))


def font(size: int = BODY, strong: bool = False) -> QFont:
    f = QFont("Segoe UI Variable Display" if size >= 20 else "Segoe UI Variable Text")
    f.setFamilies([f.family(), "Segoe UI"])
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.DemiBold if strong else QFont.Weight.Normal)
    return f


# ---- icons: the font Windows itself uses
GLYPHS = {
    "photos": "\ue91b", "star": "\ue734", "star_fill": "\ue735", "people": "\ue716", "album": "\ue7aa",
    "tag": "\ue8ec", "year": "\ue787", "trash": "\ue74d", "lock": "\ue72e", "unlock": "\ue785", "search": "\ue721",
    "upload": "\ue898", "refresh": "\ue72c", "settings": "\ue713", "sun": "\ue706", "moon": "\ue708", "stop": "\ue71a",
    "tools": "\ue90f", "brush": "\ue771", "letters": "\ue8d2", "sort": "\ue8cb", "full": "\ue740", "sound": "\ue767", "silent": "\ue74f", "full_end": "\ue73f", "select_all": "\ue73a", "select_none": "\ue739", "globe": "\ue774", "falling": "\ue74b", "video": "\ue714", "whole": "\ue9a6", "actual": "\ue9a7", "own_size": "\ue73f", "width": "\ue8ab", "height": "\ue8cb", "fill": "\ue740", "export": "\uede1", "more": "\ue712", "pin": "\ue718", "close": "\ue711", "right": "\ue76c",
    "down": "\ue70d", "left": "\ue76b", "back": "\ue72b", "slides": "\ue786", "turn": "\ue7ad", "crop": "\ue7a8",
    "undo": "\ue7a7", "save": "\ue74e", "info": "\ue946", "play": "\ue768", "pause": "\ue769", "place": "\ue707",
    "camera": "\ue722", "zoom_in": "\ue8a3", "zoom_out": "\ue71f", "check": "\ue73e", "file": "\ue8a5",
    "reset": "\ue777", "edit": "\ue70f", "duplicates": "\ue8c8", "folder": "\ue8b7", "pc": "\ue7f4", "server": "\ue753", "up": "\ue74a", "enhance": "\ue945", "contrast": "\ue7a1", "colour": "\ue790", "redo": "\ue7a6", "compare": "\ue8ab", "add_person": "\ue8fa",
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
        self.gap = 6 if text else 0
        self.setIconSize(QSize(16 + self.gap, 16))
        self.setToolTip(tip)
        if not text:
            self.setAccessibleName(tip.split(" (")[0])     # with a label, Qt reads the label
        if slot:
            self.clicked.connect(lambda: slot())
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
                              gap=self.gap))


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

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(theme().text)
        text = self.fontMetrics().elidedText(self.text(), self.mode, self.width())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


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


class Choice(QComboBox):
    """A combo box with the same arrow as everything else, and an icon for each choice if it has any."""
    glyphs: tuple[str, ...] = ()

    def set_glyphs(self, *glyphs: str) -> None:
        self.glyphs = glyphs
        self.setIconSize(QSize(20, 16))
        self.restyle()

    def restyle(self) -> None:
        for i, glyph in enumerate(self.glyphs):
            self.setItemIcon(i, icon(glyph, gap=4))

    def sizeHint(self) -> QSize:
        return super().sizeHint() + QSize(8, 0)         # Qt forgets the arrow, and cuts the last letter

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint() if self.glyphs else super().minimumSizeHint()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        paint_icon(QPainter(self), "down", QRectF(self.width() - 22, self.height() / 2 - 5, 10, 10), theme().muted)


def mark(action, glyph: str):
    """An icon on a choice in a menu; `restyle` in the window draws it again when the theme changes."""
    action.setProperty("glyph", glyph)
    action.setIcon(icon(glyph))
    return action


def paint_title_bar(window) -> None:
    """Let the Windows title bar continue the top bar instead of using the accent colour."""
    try:
        t, dwm, hwnd = theme(), ctypes.windll.dwmapi, ctypes.c_void_p(int(window.winId()))
        for attribute, value in ((20, int(t is DARK)), (35, _ref(t.panel)), (36, _ref(t.text))):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), 4)
    except (AttributeError, OSError):
        pass                                        # Windows 10 keeps its own colour


def _ref(c: QColor) -> int:
    return c.red() | c.green() << 8 | c.blue() << 16


def stylesheet() -> str:
    t = {f.name: getattr(theme(), f.name).name() for f in fields(Theme)}
    return f"""
    QWidget {{ background: {t['panel']}; color: {t['text']}; font-family: 'Segoe UI Variable Text','Segoe UI'; font-size: {BODY}px; }}
    QToolTip {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line']}; padding: 5px 8px; font-size: {CAPTION}px; }}
    QLabel, QCheckBox {{ background: transparent; }}
    QLabel[muted="true"] {{ color: {t['muted']}; }}
    QLabel[heading="true"] {{ font-weight: 600; }}
    QLabel[problem="true"] {{ color: {t['red']}; }}
    QLabel[title="true"] {{ font-family: 'Segoe UI Variable Display','Segoe UI'; font-size: {TITLE}px; font-weight: 600; }}
    QWidget[canvas="true"] {{ background: {t['canvas']}; }}

    QKeySequenceEdit {{ background: transparent; border: none; }}
    QLineEdit, QComboBox, QSpinBox {{ background: {t['canvas']}; border: 1px solid {t['edge']}; border-radius: 6px; padding: 0 10px; min-height: 34px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 2px solid {t['accent']}; padding: 0 9px; min-height: 32px; }}
    QLineEdit {{ placeholder-text-color: {t['muted']}; }}
    QLineEdit:read-only {{ background: transparent; border-color: transparent; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox QAbstractItemView {{ background: {t['raised']}; border: 1px solid {t['line']}; selection-background-color: {t['hover']}; selection-color: {t['text']}; outline: none; }}

    QPushButton {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 6px; padding: 0 14px; min-height: 34px; }}
    QPushButton:hover {{ background: {t['hover']}; }}
    QPushButton:focus {{ border: 2px solid {t['accent']}; }}
    QPushButton:disabled {{ color: {t['muted']}; }}
    QPushButton[kind="quiet"] {{ background: transparent; border: 2px solid transparent; padding: 0 10px; min-height: 32px; }}
    QPushButton[kind="quiet"]:hover {{ background: {t['hover']}; }}
    QPushButton[kind="quiet"]:pressed, QPushButton[kind="quiet"]:checked {{ background: {t['line']}; }}
    QPushButton[kind="quiet"]:focus {{ border-color: {t['accent']}; }}
    QPushButton[flush="true"] {{ padding: 0 8px 0 0; }}
    QPushButton[flush="true"]:hover {{ background: transparent; color: {t['accent']}; }}
    QPushButton[tab="true"] {{ padding: 0 6px; }}
    QPushButton[bare="true"] {{ padding: 0; min-width: 34px; max-width: 34px; }}
    QPushButton[kind="primary"] {{ background: {t['accent']}; color: {t['on_accent']}; border: 1px solid {t['accent']}; font-weight: 600; }}
    QPushButton[kind="primary"]:focus {{ border: 2px solid {t['text']}; }}
    QPushButton[kind="primary"]:disabled {{ background: {t['line']}; color: {t['muted']}; border-color: {t['line']}; }}
    QPushButton[kind="link"] {{ background: transparent; color: {t['accent']}; border: 2px solid transparent; border-radius: 4px; padding: 0; margin-left: -2px; min-height: 20px; text-align: left; }}
    QPushButton[kind="link"]:hover {{ text-decoration: underline; }}
    QPushButton[kind="link"]:focus {{ border-color: {t['accent']}; }}
    QPushButton::menu-indicator {{ image: none; width: 0; }}

    QTreeWidget, QListWidget {{ border: none; outline: none; }}
    QListWidget {{ background: {t['canvas']}; }}
    PersonDialog QListWidget, LabelDialog QListWidget {{ border: 1px solid {t['line']}; border-radius: 8px; padding: 4px; }}
    PersonDialog QListWidget::item, LabelDialog QListWidget::item {{ padding: 4px 8px; border-radius: 6px; }}
    PersonDialog QListWidget::item:hover, LabelDialog QListWidget::item:hover {{ background: {t['hover']}; }}
    PersonDialog QListWidget::item:selected, LabelDialog QListWidget::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}
    QTreeWidget[framed="true"], QListWidget[framed="true"] {{ background: {t['canvas']}; border: 1px solid {t['line']}; border-radius: 8px; padding: 4px; }}
    QTreeWidget[framed="true"]::item, QListWidget[framed="true"]::item {{ padding: 4px 6px; border: none; }}
    QTreeWidget[framed="true"]::item:hover, QListWidget[framed="true"]::item:hover {{ background: {t['hover']}; }}
    QTreeWidget[framed="true"]::item:selected, QListWidget[framed="true"]::item:selected {{ background: {t['line']}; color: {t['text']}; }}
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
    QScrollBar::handle:vertical {{ background: {t['line']}; border-radius: 4px; min-height: 36px; margin: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: transparent; }}

    QSlider {{ background: transparent; min-height: 24px; }}
    QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {t['line']}; }}
    QSlider::sub-page:horizontal {{ border-radius: 2px; background: {t['accent']}; }}
    QSlider[both="true"]::sub-page:horizontal {{ background: {t['line']}; }}
    QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: {t['accent']}; }}
    QSlider::handle:horizontal:focus {{ background: {t['text']}; }}
    QSlider::handle:horizontal:disabled, QSlider::sub-page:horizontal:disabled {{ background: {t['line']}; }}

    QMenu {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 8px; padding: 6px; }}
    QMenu::item {{ background: transparent; padding: 8px 16px 8px 12px; border-radius: 4px; }}
    QMenu::icon {{ padding-left: 10px; }}
    QMenu::icon:checked {{ background: {t['line']}; border-radius: 4px; }}
    QMenu::item:selected {{ background: {t['hover']}; }}
    QMenu::item:disabled {{ color: {t['muted']}; }}
    QMenu::separator {{ height: 1px; background: {t['line']}; margin: 6px 4px; }}
    QProgressBar {{ background: {t['line']}; border: none; border-radius: 3px; max-height: 6px; color: transparent; }}
    QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
    QFrame#uploads {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; }}
    QFrame#uploads QListWidget {{ background: transparent; }}
    QFrame#uploads QListWidget QScrollBar:vertical {{ background: transparent; }}
    QFrame#uploads QProgressBar {{ background: {t['line']}; border: none; }}
    QFrame#uploads QProgressBar::chunk {{ background: {t['accent']}; }}
    QLabel#drop {{ background: {t['panel']}; color: {t['text']}; border: 3px dashed {t['accent']}; font-size: 20px; font-weight: 600; }}
    QPushButton#regret {{ background: transparent; color: {t['panel']}; border: none; border-left: 1px solid {t['muted']}; border-radius: 0; padding: 0 14px; min-height: 0; font-weight: 600; }}
    QPushButton#regret:hover, QPushButton#regret:focus {{ text-decoration: underline; }}
    QLabel#toast {{ background: {t['text']}; color: {t['panel']}; border-radius: 8px; padding: 11px 18px; }}
    """
