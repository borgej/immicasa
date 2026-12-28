"""A collage of the chosen pictures: a window with the sheet to the right and the choices to the left. What is saved is drawn by the
same code as what is seen, only with larger pictures. Nothing is changed in the library or on the server."""

from __future__ import annotations

import ctypes
import math
import os
import random
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from core import config
from core.api import ImmichError
from core.collage import Place, arranged
from core.language import tr
from core.library import Asset, pictures
from ui import render
from ui.glass import Dialog
from ui.printing import Layout, PrintDialog
from ui.sheet import softened
from ui.theme import Button, Check, Choice, Slider, theme
from ui.viewer import TINTS, Swatch

LAYOUTS = (("mosaic", tr("Mosaikk")), ("centre", tr("Ett stort bilde")), ("grid", tr("Rutenett")), ("pile", tr("Bunke")), ("contact", tr("Kontaktark")),
           ("blend", tr("Oppå hverandre")))
SHAPES = ((tr("Skjerm (16:9)"), 16 / 9), (tr("Papir (A4)"), 2 ** 0.5), ("3:2", 3 / 2), ("4:3", 4 / 3), (tr("Kvadrat"), 1.0))


@dataclass(frozen=True)
class Look:
    kind: str = "mosaic"
    shape: float = 16 / 9
    gap: float = config.COLLAGE_GAP / 1000      # part of the shorter side
    paper: str = "#ffffff"                      # or "blur", the first picture blurred
    shadow: bool = False
    names: bool = False
    seed: int = 1


def _cover(size: QSizeF, room: QRectF) -> QRectF:
    """The middle part of a picture that fills the room."""
    part = room.size().scaled(size, Qt.AspectRatioMode.KeepAspectRatio)
    return QRectF((size.width() - part.width()) / 2, (size.height() - part.height()) / 2, part.width(), part.height())


def shrunk(image: QImage, size: QSizeF) -> QImage:
    """Just large enough to fill the size. The painter only looks at the nearest pixels, and a large picture would be grainy."""
    want = QSizeF(image.size()).scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
    if want.width() * 1.2 > image.width():
        return image
    return image.scaled(want.toSize().expandedTo(QSize(1, 1)), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def draw(p: QPainter, w: float, h: float, look: Look, places: list[Place], shapes: list[float], names: list[str],
         picture: Callable[[int, QSizeF], QImage | None], back: QImage | None = None, lifted: int = -1) -> list[QRectF]:
    """picture: number n, large enough to fill this. None: it has not come yet. Returns where they are, before they are turned."""
    short, rooms = min(w, h), []
    gap = look.gap * short
    paper = QColor("#1c1c1c" if look.paper == "blur" else look.paper)
    p.fillRect(QRectF(0, 0, w, h), paper)
    if look.paper == "blur" and back is not None:
        p.drawImage(QRectF(0, 0, w, h), back, _cover(QSizeF(back.size()), QRectF(0, 0, w, h)))
        p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0, config.SHEET_DARK))
    ink = QColor("#1c1c1c" if paper.lightnessF() > 0.5 else "#f4f4f4")
    inner = QRectF(gap / 2, gap / 2, w - gap, h - gap)      # as wide at the edge as between them
    for n, place in enumerate(places):
        pile = look.kind == "pile"
        blend = look.kind == "blend"
        room = QRectF(place.x * w, place.y * h, place.w * w, place.h * h) if pile or blend else QRectF(
            inner.x() + place.x * inner.width(), inner.y() + place.y * inner.height(), place.w * inner.width(), place.h * inner.height()).adjusted(
            gap / 2, gap / 2, -gap / 2, -gap / 2)
        words = QRectF()
        if look.names and not pile and not blend:
            high = min(config.COLLAGE_NAMES * short, room.height() * 0.2)
            words = QRectF(room.x(), room.bottom() - high, room.width(), high)
            room.setBottom(room.bottom() - high * 1.1)
        if room.width() < 1 or room.height() < 1:
            rooms.append(room)
            continue
        if place.whole:
            size = QSizeF(shapes[n], 1).scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
            room = QRectF(room.center().x() - size.width() / 2, room.center().y() - size.height() / 2, size.width(), size.height())
        rooms.append(QRectF(room))
        p.save()
        p.translate(room.center())
        p.rotate(place.angle)
        room.moveCenter(QPointF())
        if look.shadow and not blend:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 14))
            far = config.COLLAGE_SHADOW * short
            for step in range(8):
                grow = far * (step / 7 - 0.25)
                p.drawRoundedRect(room.translated(far * 0.25, far * 0.4).adjusted(-grow, -grow, grow, grow), max(0, grow), max(0, grow))
        if pile:                                # as a print, with a white edge
            edge = config.COLLAGE_EDGE * min(room.width(), room.height())
            p.fillRect(room, QColor("white"))
            room = room.adjusted(edge, edge, -edge, -edge)
        if n == lifted:
            p.setOpacity(0.35)
        elif blend:
            p.setOpacity(1 / (n + 1))           # so that all are seen as much
        image = picture(n, room.size())
        if image is None or image.isNull():
            p.fillRect(room, QColor(128, 128, 128, 70))
        else:
            p.drawImage(room, image, _cover(QSizeF(image.size()), room))
        p.restore()
        if not words.isEmpty() and names[n]:
            font = QFont("Segoe UI")
            font.setPixelSize(max(1, round(words.height() * 0.68)))
            p.setFont(font)
            p.setPen(ink)
            p.drawText(words, Qt.AlignmentFlag.AlignCenter, QFontMetricsF(font).elidedText(names[n], Qt.TextElideMode.ElideMiddle, words.width()))
    return rooms


def made(client, assets: list[Asset], shapes: list[float], names: list[str], look: Look, back: QImage | None = None, small_ones: list[QImage] = (),
         progress=None, cancel=None) -> tuple[QImage | None, int]:
    """In full size, one picture in memory at a time. Nothing if it was stopped. Also how many could only be had as they were in the window."""
    longest = config.COLLAGE_SIDE
    w, h = (longest, round(longest / look.shape)) if look.shape >= 1 else (round(longest * look.shape), longest)
    out = QImage(w, h, QImage.Format.Format_RGB32)
    if out.isNull():
        raise ValueError(tr("Bildet kunne ikke lages."))

    poor = 0

    def picture(n: int, size: QSizeF) -> QImage | None:
        nonlocal poor
        if cancel and cancel.is_set():
            return None
        if progress:
            progress(n, len(assets), names[n])
        try:
            small = render.decode(client.thumbnail(assets[n].id, "preview"))
        except (ImmichError, ValueError, OSError):      # gone since the window was open: better than no collage
            poor += 1
            return small_ones[n] if small_ones else None
        need = QSizeF(small.size()).scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        if small.width() < need.width():
            try:
                info = client.asset(assets[n].id)
                if not info.get("isEdited"):    # the full one is without the edits
                    small = render.full_size(client, info)[0]
            except (ImmichError, ValueError, OSError):  # only the preview can be drawn
                pass
        return shrunk(small, size)
    p = QPainter(out)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        draw(p, w, h, look, arranged(look.kind, shapes, look.shape, look.seed), shapes, names, picture, back)
    finally:
        p.end()
    return (None if cancel and cancel.is_set() else out), poor


def write(image: QImage, path: Path) -> None:
    """The whole file or nothing."""
    tmp = path.with_name(path.name + ".part")
    try:
        if not image.save(str(tmp), "PNG" if path.suffix.lower() == ".png" else "JPG", -1 if path.suffix.lower() == ".png" else config.COPY_QUALITY):
            raise ValueError(tr("Bildet kunne ikke lagres der. Velg en annen mappe."))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def set_wallpaper(path: Path) -> None:
    if not ctypes.windll.user32.SystemParametersInfoW(0x14, 0, str(path), 3):       # remembered, and told to the desktop
        raise ValueError(tr("Windows ville ikke bruke bildet som bakgrunnsbilde."))


class Board(QWidget):
    """The sheet. Drag one picture to another to have them change places."""
    swapped = Signal(int, int)
    first = Signal(int)                         # double click
    picked = Signal(str)                        # a colour, when asked for one

    def __init__(self):
        super().__init__()
        self.setMinimumSize(*config.COLLAGE_BOARD)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Kollasjen"))
        self.look, self.places, self.shapes, self.names, self.images = Look(), [], [], [], []
        self._rooms: list[QRectF] = []
        self._small: dict[tuple[int, int, int], QImage] = {}
        self._held = self._over = -1
        self.back: QImage | None = None
        self.picking = False

    def pick(self, on: bool) -> None:
        self.picking = on
        self.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)

    def _picture(self, n: int, size: QSizeF) -> QImage | None:
        if (image := self.images[n]) is None:
            return None
        size = size * self.devicePixelRatioF()
        w, h = (math.ceil(v / 32) * 32 for v in (size.width(), size.height()))      # in steps, or the slider would make new ones all the time
        key = image.cacheKey(), w, h
        if key not in self._small:
            if len(self._small) > 4 * len(self.images):
                self._small.clear()
            self._small[key] = shrunk(image, QSizeF(w, h))
        return self._small[key]

    def sheet(self) -> QRectF:
        size = QSizeF(self.look.shape, 1).scaled(QSizeF(self.size()) - QSizeF(4, 4), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())

    def at(self, pos: QPointF) -> int:
        if self.look.kind == "blend":           # which one is it?
            return -1
        pos = pos - self.sheet().topLeft()
        for n in reversed(range(len(self._rooms))):
            d, a = pos - self._rooms[n].center(), math.radians(-self.places[n].angle)
            if (abs(d.x() * math.cos(a) - d.y() * math.sin(a)) <= self._rooms[n].width() / 2
                    and abs(d.x() * math.sin(a) + d.y() * math.cos(a)) <= self._rooms[n].height() / 2):
                return n
        return -1

    def paintEvent(self, _e) -> None:
        sheet, p, t = self.sheet(), QPainter(self), theme()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        p.save()
        p.setClipRect(sheet)
        p.translate(sheet.topLeft())
        self._rooms = draw(p, sheet.width(), sheet.height(), self.look, self.places, self.shapes, self.names, self._picture, self.back,
                           self._held if self._over != self._held else -1)
        if self._held >= 0 and self._over not in (-1, self._held):
            p.translate(self._rooms[self._over].center())
            p.rotate(self.places[self._over].angle)
            room = QRectF(self._rooms[self._over])
            room.moveCenter(QPointF())
            p.setPen(QPen(t.accent, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(room.adjusted(1.5, 1.5, -1.5, -1.5))
        p.restore()
        p.setPen(QPen(t.line, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(sheet)

    def mousePressEvent(self, e) -> None:
        if self.picking:
            if e.button() == Qt.MouseButton.LeftButton and self.sheet().contains(e.position()):
                seen = self.grab().toImage()
                self.picked.emit(seen.pixelColor((e.position() * seen.devicePixelRatio()).toPoint()).name())
        elif e.button() == Qt.MouseButton.LeftButton:
            self._held = self._over = self.at(e.position())

    def mouseMoveEvent(self, e) -> None:
        if self.picking:
            return
        here = self.at(e.position())
        if self._held >= 0 and not e.buttons() & Qt.MouseButton.LeftButton:
            self._held = -1
        self.setCursor(Qt.CursorShape.ClosedHandCursor if self._held >= 0 else Qt.CursorShape.OpenHandCursor if here >= 0 else Qt.CursorShape.ArrowCursor)
        if self._held >= 0 and here != self._over:
            self._over = here
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        held, over, self._held, self._over = self._held, self.at(e.position()), -1, -1
        if held >= 0 and over >= 0 and held != over:
            self.swapped.emit(held, over)
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        self._held = -1
        if not self.picking and (n := self.at(e.position())) > 0:
            self.first.emit(n)


class CollageDialog(Dialog):
    """The answer is in `wallpaper` or `paper` (or else it is to be saved), `assets`, `shapes`, `names`, `look` and `back`."""

    def __init__(self, parent, client, tasks, assets: list[Asset], last: Layout = Layout()):
        """last: how something was printed the last time."""
        super().__init__(parent)
        self.setWindowTitle(tr("Lag kollasj"))
        self.client, self.assets, self.look, self.wallpaper = client, list(assets), Look(), False
        self.shapes, self.names = [1.5] * len(assets), [""] * len(assets)
        self.images: list[QImage | None] = [None] * len(assets)
        self._lost, self.back, self._behind = 0, None, 0
        self.tasks, self.last, self.paper = tasks, last, None      # paper: the window that knows how it is to be printed
        self._own: set = set()                  # what the user has chosen, and a layout must not change
        self.board = Board()
        self.board.swapped.connect(self._swap)
        self.board.first.connect(self._first)
        self.board.picked.connect(self._picked)
        title = QLabel(tr("Lag kollasj"))
        title.setProperty("title", True)
        self.kind, self.format = Choice(), Choice()
        for label, value in ((b, a) for a, b in LAYOUTS):
            self.kind.addItem(label, value)
        for label, value in SHAPES:
            self.format.addItem(label, value)
        self.upright = Check(tr("Stående"))
        self.gap = Slider(Qt.Orientation.Horizontal, minimum=0, maximum=config.COLLAGE_GAP_MOST, value=config.COLLAGE_GAP)
        self.shadow, self.with_names = Check(tr("Skygge")), Check(tr("Vis filnavn"))
        self.colours = {colour: Swatch(colour, name, lambda c=colour: self._change(paper=c)) for colour, name in TINTS}
        row = QHBoxLayout()
        row.setSpacing(2)
        for b in self.colours.values():
            row.addWidget(b)
        self.other = Swatch("#ffffff", tr("Fargen du hentet"), lambda: self._change(paper=self.other.colour.name()))
        self.other.hide()
        self.b_drop = Button("dropper", tip=tr("Hent en farge fra kollasjen"))
        self.b_drop.setCheckable(True)
        self.b_drop.toggled.connect(self.board.pick)
        row.addWidget(self.other)
        row.addStretch()
        row.addWidget(self.b_drop)
        self.blur = Check(tr("Det første bildet uskarpt bak"))
        self.blur.clicked.connect(lambda on: self._change(paper="blur" if on else "#ffffff"))
        self.b_mix = Button("refresh", tr("&Bland på nytt"), tr("Bildene i en annen rekkefølge"), self._mix)
        self.hint = hint = QLabel(tr("Dra et bilde til et annet for å bytte plass. Dobbeltklikk for å sette det først."), wordWrap=True)
        hint.setProperty("muted", True)
        self.missing = QLabel(wordWrap=True)
        self.missing.hide()
        self.b_save = Button("save", tr("&Lagre som bilde …"), "", self.accept, "primary")
        self.b_save.setDefault(True)
        self.b_wall = Button("pc", tr("Bruk som bakgrunnsbil&de"), tr("På skrivebordet på denne PC-en"), self._as_wallpaper, "plain")
        self.b_print = Button("print", tr("S&kriv ut …"), tr("Se hvordan den blir på arket, og velg skriver"), self._print, "plain")
        b_no = Button("close", tr("&Avbryt"), "", self.reject, "plain")
        choices, area = QWidget(), QScrollArea(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
        area.setFixedWidth(config.COLLAGE_CHOICES + 16)         # room for the scroll bar on a low screen
        area.setMinimumHeight(config.COLLAGE_LEAST)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QVBoxLayout(choices)
        lay.setContentsMargins(0, 0, 16, 0)
        lay.setSpacing(8)
        for name, box in ((tr("Oppsett"), self.kind), (tr("Format"), self.format), (None, self.upright), (tr("Avstand"), self.gap), (tr("Bakgrunn"), row), (None, self.blur),
                          (None, self.shadow), (None, self.with_names), (None, self.b_mix), (None, hint), (None, self.missing)):
            if name:
                lay.addSpacing(4)
                lay.addWidget(QLabel(name))
                if isinstance(box, QWidget):
                    box.setAccessibleName(name)
            lay.addWidget(box) if isinstance(box, QWidget) else lay.addLayout(box)
        lay.addStretch()
        area.setWidget(choices)
        for w in (area.viewport(), choices):    # the glass shows through
            w.setAutoFillBackground(False)
        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(title)
        side.addWidget(area, 1)
        for b in (self.b_save, self.b_print, self.b_wall, b_no):
            b.setFixedWidth(config.COLLAGE_CHOICES)
            side.addWidget(b)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(4)
        whole.addLayout(side)
        whole.addWidget(self.board, 1)
        self.kind.currentIndexChanged.connect(lambda _n: self._kind())
        self.format.currentIndexChanged.connect(lambda _n: self._shape())
        self.upright.toggled.connect(lambda _on: self._shape())
        self.gap.valueChanged.connect(lambda v: self._change(gap=v / 1000))
        self.shadow.toggled.connect(lambda on: self._change(shadow=on))
        self.with_names.toggled.connect(lambda on: self._change(names=on))
        for check in (self.shadow, self.with_names):
            check.clicked.connect(lambda _on, c=check: self._own.add(c))
        self._due = QTimer(self, singleShot=True, interval=0)       # many pictures come at once
        self._due.timeout.connect(self._draw)
        for asset in self.assets:
            self._fetch(tasks, asset)
        self._change()
        room = self.screen().availableGeometry()
        self.resize(min(config.COLLAGE_WINDOW[0], room.width() - 60), min(config.COLLAGE_WINDOW[1], room.height() - 80))

    def _fetch(self, tasks, asset: Asset) -> None:
        gone, client = [], self.client
        self.destroyed.connect(lambda: gone.append(True))

        def work():
            if gone:
                return None
            info = client.asset(asset.id)
            image = render.decode(client.thumbnail(asset.id, "thumbnail" if client.is_local else "preview"))
            side = config.COLLAGE_SMALL
            if max(image.width(), image.height()) > side:
                image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            return image, info.get("originalFileName") or ""

        def done(found):
            if gone or found is None:
                return
            n = next(n for n, a in enumerate(self.assets) if a is asset)        # it may have been moved meanwhile
            self.images[n], self.names[n] = found
            self.shapes[n] = found[0].width() / max(1, found[0].height())
            self._due.start()

        def failed(_exc):
            if gone:
                return
            self._order([n for n, a in enumerate(self.assets) if a is not asset])
            self._lost += 1
            self.missing.setText(tr("{pictures} kunne ikke vises, og er ikke med.", pictures=pictures(self._lost)))
            self.missing.show()
        tasks.run(work, done, failed, quiet=True)

    def _kind(self) -> None:
        kind = self.kind.currentData()
        for check, on in ((self.with_names, kind == "contact"), (self.shadow, kind == "pile")):
            if check not in self._own:
                check.setChecked(on)
        self.with_names.setEnabled(kind not in ("pile", "blend"))
        self.gap.setEnabled(kind not in ("pile", "blend"))
        self.shadow.setEnabled(kind != "blend")
        self.hint.setVisible(kind != "blend")
        self._change(kind=kind)

    def _shape(self) -> None:
        shape = self.format.currentData()
        self._change(shape=1 / shape if self.upright.isChecked() else shape)

    def _change(self, **changes) -> None:
        self.look = replace(self.look, **changes)
        for colour, b in self.colours.items():
            b.setChecked(colour == self.look.paper)
        self.other.setChecked(self.other.isVisibleTo(self) and self.look.paper == self.other.colour.name() and self.look.paper not in self.colours)
        self.blur.setChecked(self.look.paper == "blur")
        self._due.start()

    def _picked(self, colour: str) -> None:
        self.b_drop.setChecked(False)
        self.other.colour = QColor(colour)
        self.other.show()
        self.other.update()
        self._change(paper=colour)

    def _draw(self) -> None:
        first = self.images[0] if self.images else None
        if self.look.paper == "blur" and first is not None and first.cacheKey() != self._behind:
            self.back, self._behind = softened(first), first.cacheKey()
        self.board.back = self.back
        b = self.board
        b.look, b.shapes, b.names, b.images = self.look, self.shapes, self.names, self.images
        b.places = arranged(self.look.kind, self.shapes, self.look.shape, self.look.seed)
        b.update()
        ready = bool(self.images) and all(i is not None for i in self.images)
        self.b_save.setEnabled(ready)
        self.b_wall.setEnabled(ready)
        self.b_print.setEnabled(ready)

    def _order(self, order: list[int]) -> None:
        self.assets, self.shapes, self.names, self.images = ([part[n] for n in order] for part in (self.assets, self.shapes, self.names, self.images))
        self._draw()

    def _swap(self, a: int, b: int) -> None:
        order = list(range(len(self.assets)))
        order[a], order[b] = b, a
        self._order(order)

    def _first(self, n: int) -> None:
        self._order([n, *(k for k in range(len(self.assets)) if k != n)])

    def _mix(self) -> None:
        self.look = replace(self.look, seed=self.look.seed + 1)
        order = list(range(len(self.assets)))
        random.shuffle(order)
        self._order(order)

    def _print(self) -> None:
        """"Cancel" leads back here, with the collage as it was."""
        small, longest = self.look.shape, config.COLLAGE_PRINTED
        image = QImage(*((longest, round(longest / small)) if small >= 1 else (round(longest * small), longest)), QImage.Format.Format_RGB32)
        p = QPainter(image)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        draw(p, image.width(), image.height(), self.look, self.board.places, self.shapes, self.names, lambda n, size: shrunk(self.images[n], size), self.back)
        p.end()
        dialog = PrintDialog(self, self.tasks, [small], lambda _n: image, self.last, one=True)
        if dialog.exec():
            self.paper = dialog
            self.accept()

    def _as_wallpaper(self) -> None:
        self.wallpaper = True
        self.accept()
