"""The panel to the right of a picture: what is known about it, and who is in it."""

from __future__ import annotations

import threading
from collections import Counter

import httpx
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractScrollArea, QSizePolicy, QSpacerItem, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core.language import decimal, many, tr
from core.config import FACE, FACT_WIDTH, FOLD, MAP_DARK, MAP_EXCERPT, MAP_EXCERPT_ZOOM, MAP_TILE, PORTRAIT, READ_FILM_TOLD, READ_TOLD
from core.library import day_title, file_size, clock
from core.places import tiles, to_world
from ui import prefs
from ui.glass import Menu
from ui.render import unpacked
from ui.theme import Button, ShortLabel, dark, field, font, mark, paint_icon, round_pixmap, theme

LOCKED = tr("Klikk hengelåsen i biblioteket for å tillate endringer")


class Link(QPushButton):
    """Text that leads to more pictures."""

    def __init__(self, text: str, slot, tip: str = "", width: int = FACT_WIDTH):
        super().__init__()
        self.setText(QFontMetrics(font()).elidedText(text, Qt.TextElideMode.ElideRight, width - 6)
                     .replace("&", "&&"))
        self.setAccessibleName(text)
        self.setProperty("kind", "link")
        self.setToolTip(tip or text)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: slot())


def broken(path: str, fits) -> str:
    """The whole path over as many lines as it takes, divided after a \\ where that is possible. fits(line): is there room for it?"""
    lines = [""]
    for part in path.replace("\\", "\\\n").split("\n"):
        if lines[-1] and not fits(lines[-1] + part):
            lines.append("")
        for ch in part if not fits(lines[-1] + part) else (part,):
            if lines[-1] and not fits(lines[-1] + ch):
                lines.append("")
            lines[-1] += ch
    return "\n".join(lines)


class PathLink(Link):
    """Where the file is. Opens the folder in Windows with the file chosen."""

    def __init__(self, path: str, slot):
        super().__init__(path, slot, tr("Vis filen i Utforsker"))
        fits = QFontMetrics(font())
        self.setText(broken(path, lambda line: fits.horizontalAdvance(line) <= FACT_WIDTH - 6).replace("&", "&&"))


class FileName(QLineEdit):
    """Can be marked and copied, all of it or a part. The keys that do something else go on to the picture."""

    def __init__(self, name: str):
        super().__init__(name, readOnly=True)
        self.setFrame(False)
        self.setStyleSheet("QLineEdit, QLineEdit:focus, QLineEdit:hover { background: transparent; border: none; padding: 0; min-height: 0; }")
        self.setTextMargins(-2, 0, 0, 0)        # in line with what is below
        self.setFixedWidth(FACT_WIDTH)
        self.setCursorPosition(0)               # the beginning of a long one
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAccessibleName(tr("Filnavn"))
        self.setToolTip(name)

    def _mine(self, e) -> bool:
        K, some = QKeySequence.StandardKey, (QKeySequence.StandardKey.SelectNextChar, QKeySequence.StandardKey.SelectPreviousChar,
                                             QKeySequence.StandardKey.SelectStartOfLine, QKeySequence.StandardKey.SelectEndOfLine)
        return any(e.matches(k) for k in (K.Copy, K.SelectAll, *some))

    def event(self, e) -> bool:
        if e.type() == e.Type.ShortcutOverride:
            e.setAccepted(self._mine(e))
            return e.isAccepted()
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        if e.matches(QKeySequence.StandardKey.Copy):
            self.take()
        elif self._mine(e):
            super().keyPressEvent(e)
        else:                                   # the panel would scroll with the arrows
            to = self.parentWidget()
            while to and not isinstance(to, QAbstractScrollArea):
                to = to.parentWidget()
            QCoreApplication.sendEvent(to.parentWidget(), e) if to else e.ignore()

    def take(self) -> None:
        QGuiApplication.clipboard().setText(self.selectedText() or self.text())

    def contextMenuEvent(self, e) -> None:
        menu = Menu(self)
        mark(menu.addAction(tr("&Kopier det merkede") if self.hasSelectedText() else tr("&Kopier filnavnet"), self.take), "duplicates")
        mark(menu.addAction(tr("&Merk alt"), self.selectAll), "check")
        menu.exec(e.globalPos())
        menu.deleteLater()


def length(ms: int) -> str:
    """0:07, 12:30, 1:02:03"""
    minutes, seconds = divmod(max(0, ms) // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


class _Mark(QWidget):
    def __init__(self, glyph: str):
        super().__init__()
        self.glyph = glyph
        self.setFixedSize(18, 22)

    def paintEvent(self, _e) -> None:
        paint_icon(QPainter(self), self.glyph, QRectF(1, 3, 16, 16), theme().muted)


def _clear(lay) -> None:
    while lay.count():
        lay.takeAt(0).widget().deleteLater()


class Histogram(QWidget):
    """How much of the picture is dark, middle and light, for each colour."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(72)
        self.setAccessibleName(tr("Histogram"))
        self.setToolTip(tr("Histogram: mørke toner til venstre, lyse til høyre"))
        self.bars: list[list[int]] = []

    def show_pixels(self, rgbx: bytes) -> None:
        self.bars = []
        for channel in range(3 if rgbx else 0):
            count = Counter(rgbx[channel::4])
            self.bars.append([sum(count[v + k] for k in range(4)) for v in range(0, 256, 4)])
        self.update()

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(field())
        p.drawRoundedRect(self.rect(), 6, 6)
        if not self.bars:
            return
        inside = [v for bars in self.bars for v in bars[1:-1]]      # pure black or white must not flatten the rest
        peak, w, h = max(1, *inside), self.width() - 12, self.height() - 10
        for bars, name in zip(self.bars, ("red", "green", "blue")):
            shape = [QPointF(6, 5 + h)]
            shape += [QPointF(6 + w * i / (len(bars) - 1), 5 + h * (1 - min(1, v / peak))) for i, v in enumerate(bars)]
            shape.append(QPointF(6 + w, 5 + h))
            color = QColor(getattr(t, name))
            color.setAlpha(120)
            p.setBrush(color)
            p.drawPolygon(QPolygonF(shape))


class Fold(ShortLabel):
    """A long line kept to one line: clicking it opens the whole text behind it."""

    opened = Signal()

    def __init__(self, text: str):
        super().__init__(text)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.opened.emit()
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.opened.emit()
        else:
            super().keyPressEvent(e)


class Facts(QWidget):
    """An icon and a line or two each. A fact with a link can be clicked."""
    linked = Signal(tuple)                      # (kind, value, title)
    file_wanted = Signal()                      # to see it in Explorer

    def __init__(self, atlas=None):
        super().__init__()
        self._atlas = atlas
        self._cuts: list[Excerpt] = []
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(14)

    def stop(self) -> None:
        for cut in self._cuts:
            cut.stop()
        self._cuts = []

    def show_facts(self, facts: list[tuple]) -> None:
        self.stop()                               # or a fetch is still on the way when the atlas closes
        _clear(self._lay)
        for glyph, text, extra, link in facts:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)                  # as in the buttons below
            line.addWidget(_Mark(glyph), 0, Qt.AlignmentFlag.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(1)
            side = None
            if link and link[0] == "map":
                button = Link(text, lambda at=link[1]: self._maps(at), tr("Åpne stedet i et kart i nettleseren"))
                button.setObjectName("maps")
                words.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
                if self._atlas is not None:
                    cut = Excerpt(self._atlas, link[1])
                    cut.opened.connect(lambda at=link[1]: self.linked.emit(("map", at, "")))
                    self._cuts.append(cut)
                    words.addWidget(cut, 0, Qt.AlignmentFlag.AlignLeft)
            elif link and link[0] == "times":
                words.addWidget(self._words(text))
                for said, at in link[1]:
                    words.addWidget(Link(f"{length(at)}  {said}", lambda to=at: self.linked.emit(("time", to, "")), tr("Gå hit i videoen: {what}", what=said)), 0,
                                    Qt.AlignmentFlag.AlignLeft)
            elif link and link[0] != "path":
                tip = tr("Velg på kartet hvor det er tatt") if link[0] == "spot" else tr("Vis alle bilder: {what}", what=text)
                words.addWidget(Link(text, lambda to=link: self.linked.emit(to), tip), 0,
                                Qt.AlignmentFlag.AlignLeft)
            elif glyph == "file":               # one long word cannot wrap
                words.addWidget(FileName(text))
            elif glyph == "text" and link is None and extra and len(extra) > FOLD:      # long writing behind a click
                words.addWidget(self._words(text))
                one = Fold(extra)
                one.setProperty("muted", True)
                whole = self._words(extra)
                whole.setProperty("muted", True)
                whole.hide()
                words.addWidget(one)
                words.addWidget(whole)
                side = Button("eye", tip=tr("Vis hele teksten"))

                def swap(*_unused, one=one, whole=whole, side=side):      # bound now: the loop rebinds these for the next line
                    shut = one.isHidden()
                    one.setHidden(not shut)
                    whole.setHidden(shut)
                    side.set_glyph("hide" if not shut else "eye")
                    side.setToolTip(tr("Skjul teksten") if not shut else tr("Vis hele teksten"))
                    side.setAccessibleName(side.toolTip())
                one.opened.connect(swap)
                side.clicked.connect(swap)
                extra = ""                              # it is here already, not in the muted line below
            else:
                words.addWidget(self._words(text))
            if extra:
                label = self._words(extra)
                label.setProperty("muted", True)
                words.addWidget(label)
            if link and link[0] == "path":
                words.addWidget(PathLink(link[1], self.file_wanted.emit), 0, Qt.AlignmentFlag.AlignLeft)
            line.addLayout(words, 1)
            line.addSpacerItem(QSpacerItem(0, 0, QSizePolicy.Policy.Expanding))     # else narrow lines are centred
            if side is not None:
                line.addWidget(side, 0, Qt.AlignmentFlag.AlignTop)
            if link and link[0] == "day":
                change = Button("edit", tip=tr("Endre dato og klokkeslett"), slot=lambda: self.linked.emit(("moment", None, "")))
                change.setFocusPolicy(Qt.FocusPolicy.TabFocus)
                line.addWidget(change, 0, Qt.AlignmentFlag.AlignTop)
            self._lay.addWidget(row)

    def _maps(self, at: tuple[float, float]) -> None:
        menu = Menu(self)
        for name, address in map_pages(*at):
            mark(menu.addAction(name, lambda to=address: QDesktopServices.openUrl(QUrl(to))), "globe")
        menu.addSeparator()
        mark(menu.addAction(tr("&Vis på kartet her"), lambda: self.linked.emit(("map", at, ""))), "place")
        mark(menu.addAction(tr("&Endre stedet …"), lambda: self.linked.emit(("spot", at, ""))), "edit")
        mark(menu.addAction(tr("&Kopier koordinatene"),
                            lambda: QGuiApplication.clipboard().setText("{:.6f}, {:.6f}".format(*at))), "duplicates")
        button = self.findChild(QPushButton, "maps")
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    @staticmethod
    def _words(text: str) -> QLabel:
        label = QLabel(text, wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setMaximumWidth(FACT_WIDTH)
        return label


class Excerpt(QWidget):
    """A small map of where the picture was taken, with a mark on the spot. Clicking it opens the map in the app.
    The pieces are asked for once, when the excerpt is first drawn, and fetched in the background."""
    opened = Signal(tuple)                      # (lat, lon)
    _came = Signal(QImage)

    def __init__(self, atlas, at: tuple[float, float]):
        super().__init__()
        self.atlas, self.at = atlas, at
        self.setFixedSize(FACT_WIDTH, MAP_EXCERPT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Åpne stedet på kartet"))
        self.setAccessibleName(tr("Kartutsnitt"))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._pm: QPixmap | None = None
        self._asking, self._gone = False, False
        self._thread: threading.Thread | None = None
        self._came.connect(self._stored)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), 6, 6)
        p.setClipPath(shape)
        p.fillRect(self.rect(), theme().water)
        if self._pm is not None:
            p.drawPixmap(self.rect(), self._pm)
        if dark():
            p.fillRect(self.rect(), QColor(0, 0, 0, MAP_DARK))
        middle = QPointF(self.width() / 2, self.height() / 2)
        p.setPen(QPen(theme().canvas, 2))
        p.setBrush(theme().accent)
        p.drawEllipse(middle, 5, 5)
        if self._pm is None and not self._asking:
            self._asking = True
            x, y = to_world(*self.at)                     # the plan is made here, so the worker reads nothing from the widget
            found = tiles(x, y, MAP_EXCERPT_ZOOM, self.width(), self.height(), MAP_TILE)
            self._thread = threading.Thread(target=self._fetch, args=(found, self.width(), self.height()), daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Let the pieces that are on the way finish before the atlas closes. As `Pieces.stop` in the map."""
        self._gone = True
        if self._thread is not None:
            self._thread.join(0.3)

    def _fetch(self, found, wide: int, high: int) -> None:
        image = QImage(wide, high, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        for col, row, left, top in found:
            try:
                piece = unpacked(self.atlas.tile(MAP_EXCERPT_ZOOM, col, row))
            except (OSError, ValueError, httpx.HTTPError):   # no network, or not a picture: the water stays
                continue
            painter.drawImage(int(round(left)), int(round(top)), piece)
        painter.end()
        if self._gone:
            return
        try:
            self._came.emit(image)
        except RuntimeError:                    # the panel was cleared before the pieces came
            pass

    def _stored(self, image: QImage) -> None:
        if not image.isNull():
            self._pm = QPixmap.fromImage(image)
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(self.at)
            e.accept()
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.opened.emit(self.at)
        else:
            super().keyPressEvent(e)


class _FaceRow(QWidget):
    def __init__(self, panel: People, face: dict):
        super().__init__()
        self.panel, self.face = panel, face
        person = face.get("person") or {}
        self.name = person.get("name") or ""
        self.key = "person-" + person["id"] if person.get("id") else None
        self.cut: QPixmap | None = None
        line = QHBoxLayout(self)
        line.setContentsMargins(FACE + 12, 3, 0, 3)
        line.setSpacing(4)
        width = FACT_WIDTH - 40
        if self.name:
            line.addWidget(Link(self.name, lambda: panel.linked.emit(("person", person["id"], self.name)),
                                tr("Vis alle bilder av {name}", name=self.name), width))
        elif panel.writable:
            line.addWidget(Link(tr("Hvem er dette?"), lambda: panel.named.emit(face), tr("Sett navn på ansiktet"), width))
        else:
            unknown = QLabel(tr("Ukjent"))
            unknown.setProperty("muted", True)
            line.addWidget(unknown)
        line.addStretch()
        more = Button("more", tip=(tr("Valg for {name}", name=self.name) if self.name else tr("Valg for ansiktet")))
        more.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        more.setEnabled(panel.writable)
        if not panel.writable:
            more.setToolTip(LOCKED)
        more.clicked.connect(lambda: self._menu(more))
        line.addWidget(more)
        self.setFixedHeight(FACE + 8)

    def _menu(self, button) -> None:
        menu = Menu(self)
        mark(menu.addAction(tr("&Dette er en annen …") if self.name else tr("&Hvem er dette? …"),
                            lambda: self.panel.named.emit(self.face)), "people" if self.name else "add_person")
        if self.name and self.panel.local:
            mark(menu.addAction(tr("&Bruk som hovedbilde"), lambda: self.panel.chosen.emit(self.face)), "photos")
        mark(menu.addAction(tr("&Fjern fra bildet …"), lambda: self.panel.removed.emit(self.face)), "close")
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        circle = QRectF(0, 4, FACE, FACE)
        pm = self.panel.thumbs.get(self.key) if self.key else None
        if pm is None:                          # nobody yet: cut the face out of this picture
            if self.cut is None and self.panel.picture is not None:
                self.cut = QPixmap.fromImage(prefs.shown(cut_face(self.panel.picture, face_box(self.face)).toImage()))
            pm = self.cut
        if pm is None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme().placeholder)
            p.drawEllipse(circle)
        else:
            p.drawPixmap(circle.topLeft(), round_pixmap(pm, FACE))

    def enterEvent(self, _e) -> None:
        self.panel.hovered.emit(face_box(self.face))

    def leaveEvent(self, _e) -> None:
        self.panel.hovered.emit(None)


class Portrait(QWidget):
    """The face of the person whose pictures are shown, before the name."""

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs, self.whose = thumbs, None
        self._face: QPixmap | None = None
        self.setFixedSize(PORTRAIT, PORTRAIT)
        self.hide()
        thumbs.ready.connect(self._ready)

    def show_person(self, ident: str | None) -> None:
        if ident != self.whose:
            self.whose, self._face = ident, None
        self.setVisible(bool(ident))
        if ident:
            self.thumbs.want([("person-" + ident, "person", ident)], replace=False)
            self._ready("person-" + ident)

    def _ready(self, key: str) -> None:
        if self.whose and key == "person-" + self.whose and (pm := self.thumbs.get(key)):
            self._face = round_pixmap(pm, PORTRAIT)     # kept: the memory for thumbnails may let go of it
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self._face:
            return p.drawPixmap(0, 0, self._face)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme().placeholder)
        p.drawEllipse(self.rect())


class Headline(ShortLabel):
    """What the pictures are. The name of a person can be clicked, to change it."""
    clicked = Signal()
    _tip, _over = "", False

    def offer(self, tip: str) -> None:
        """tip: what a click does. Empty when it does nothing."""
        self._tip = tip
        self.setCursor(Qt.CursorShape.PointingHandCursor) if tip else self.unsetCursor()
        self.setText(self.text())

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip("\n".join(filter(None, (text, self._tip))))

    def enterEvent(self, e) -> None:
        self._over = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._over = False
        self.update()

    def mousePressEvent(self, e) -> None:
        if self._tip and e.button() == Qt.MouseButton.LeftButton:
            return self.clicked.emit()
        super().mousePressEvent(e)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self._over and self._tip:
            room, words = self.contentsRect(), self.fontMetrics()
            y = room.center().y() + words.ascent() // 2 + 4
            p = QPainter(self)
            p.setPen(theme().muted)
            p.drawLine(room.left(), y, min(room.right(), room.left() + words.horizontalAdvance(self.text())), y)


class NameField(QLineEdit):
    """The name, while it is changed where it stands. Enter keeps it, and so does a click somewhere else. Esc does not."""
    kept = Signal(str, bool)                    # and whether it was with Enter
    over = Signal(bool)                         # whether the user was still in it

    def __init__(self):
        super().__init__()
        self._open = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(tr("Navn"))
        self.hide()
        self.returnPressed.connect(lambda: self.end(True, True))

    def begin(self, name: str, least: int, width: int) -> None:
        self.setText(name)
        self.setMinimumWidth(least)
        self.setMaximumWidth(width)
        self._open = True
        self.show()
        self.selectAll()
        self.setFocus()

    def end(self, keep: bool, key: bool = False) -> None:
        """key: the user pressed one for it."""
        if not self._open:
            return
        self._open, inside = False, key or self.hasFocus()
        self.hide()                             # takes the focus away, which would have ended it once more
        self.over.emit(inside)
        if keep:
            self.kept.emit(self.text().strip(), key)

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ShortcutOverride and e.key() == Qt.Key.Key_Escape:
            e.accept()                          # or it would have left the search or the page
            return True
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            return self.end(False, True)
        super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        if e.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            self.end(True)


class People(QWidget):
    linked = Signal(tuple)
    named = Signal(dict)                        # the user wants to say who this face is
    removed = Signal(dict)
    chosen = Signal(dict)                       # the face to show the person with
    local = False
    hovered = Signal(object)                    # QRectF (fractions of the picture) or None

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs, self.writable = thumbs, False
        self.picture: QImage | None = None
        self.faces: list[dict] = []
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        thumbs.ready.connect(self._ready)

    def _ready(self, key: str) -> None:
        if key.startswith("person-"):
            for row in self.findChildren(_FaceRow):
                row.update()

    def set_picture(self, picture: QImage | None) -> None:
        self.picture = picture
        for row in self.findChildren(_FaceRow):
            row.cut = None
            row.update()

    def fetch_thumbs(self) -> None:
        ids = {f["person"]["id"] for f in self.faces if f.get("person")}
        self.thumbs.want([("person-" + i, "person", i) for i in ids], replace=False)

    def show_faces(self, faces: list[dict], writable: bool) -> None:
        self.writable = writable
        self.hovered.emit(None)
        self.faces = sorted((f for f in faces if not (f.get("person") or {}).get("isHidden")),
                            key=lambda f: (not (f.get("person") or {}).get("name"), face_box(f).left()))
        self.fetch_thumbs()
        _clear(self._lay)
        for face in self.faces:
            self._lay.addWidget(_FaceRow(self, face))


def face_box(face: dict) -> QRectF:
    w, h = face.get("imageWidth") or 1, face.get("imageHeight") or 1
    x1, y1, x2, y2 = (face["boundingBox" + s] for s in ("X1", "Y1", "X2", "Y2"))
    return QRectF(x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h)


def cut_face(image: QImage, box: QRectF) -> QPixmap:
    w, h = image.width(), image.height()
    side = max(1.0, 1.3 * max(box.width() * w, box.height() * h))
    middle = box.center()
    area = QRect(round(middle.x() * w - side / 2), round(middle.y() * h - side / 2), round(side), round(side))
    return QPixmap.fromImage(image.copy(area.intersected(image.rect())))


def map_pages(lat: float, lon: float) -> tuple[tuple[str, str], ...]:
    """Only the position is in the address, never anything about the picture."""
    at = f"{lat:.6f},{lon:.6f}"
    sides = f"{abs(lat):.6f}_{'N' if lat >= 0 else 'S'}_{abs(lon):.6f}_{'E' if lon >= 0 else 'W'}"
    return ((tr("&Google Maps"), f"https://www.google.com/maps/search/?api=1&query={at}"),
            (tr("&OpenStreetMap"), f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"),
            (tr("Google &Earth"), f"https://earth.google.com/web/search/{at}"),
            (tr("Geo&Hack"), f"https://geohack.toolforge.org/geohack.php?params={sides}"))


def describe(d: dict) -> list[tuple]:
    """(icon, main line, extra line, link or None); a link is (kind, value, title)."""
    x = d.get("exifInfo") or {}
    when = d["localDateTime"]
    day = day_title(when[:10])
    size = f"{d['width']} × {d['height']}" if d.get("width") and d.get("height") else ""
    if x.get("fileSizeInByte"):
        much = x["fileSizeInByte"]
        size += ", " * bool(size) + file_size(much)
    facts: list[tuple] = [("year", day, clock(when[11:16]), ("day", when[:10], day)),
                          ("file", d["originalFileName"], size, ("path", d["originalPath"], "") if d.get("folder") else None)]
    if d.get("folder"):
        name = d["folder"].rstrip("\\").rsplit("\\", 1)[-1]
        facts.append(("folder", name, "", ("folder", d["folder"], name)))
    if lines := d.get("written"):
        films = [line for line in lines if line[1] is not None]
        if films:
            more = len(films) - READ_FILM_TOLD
            facts.append(("text", tr("Tekst i videoen"), many(more, "og 1 linje til", "og {n} linjer til") if more > 0 else "", ("times", films[:READ_FILM_TOLD], "")))
    if text := "\n".join(line for line, at in lines or () if at is None):
        facts.append(("text", tr("Tekst i bildet"), text if len(text) <= READ_TOLD else text[:READ_TOLD] + " …", None))
    make, model = x.get("make") or "", x.get("model") or ""
    camera = (model if model.startswith(make) else f"{make} {model}").strip()
    shot = [decimal(f"f/{x['fNumber']:g}") if x.get("fNumber") else "", f"{x['exposureTime']} s" if x.get("exposureTime") else "",
            f"ISO {x['iso']}" if x.get("iso") else "", decimal(f"{x['focalLength']:g} mm") if x.get("focalLength") else ""]
    shot_text = "   ".join(s for s in shot if s)
    if camera or shot_text:
        link = ("filter", {k: x[k] for k in ("make", "model") if x.get(k)}, camera) if camera else None
        facts.append(("camera", camera or shot_text, shot_text if camera else "", link))
    if x.get("city") or x.get("country"):
        place = x.get("city") or x["country"]
        link = ("filter", {k: x[k] for k in ("city", "country") if x.get(k)}, place)
        facts.append(("place", place, x.get("country") or "" if x.get("city") else "", link))
    lat, lon = x.get("latitude"), x.get("longitude")
    if lat is not None and lon is not None and (lat or lon):    # 0, 0 is a camera that did not know
        where = f"{decimal(f'{abs(lat):.4f}')}° {'N' if lat >= 0 else 'S'}, {decimal(f'{abs(lon):.4f}')}° {tr('Ø') if lon >= 0 else tr('V')}"
        facts.append(("globe", tr("Vis i kart"), where, ("map", (lat, lon), "")))
    else:
        facts.append(("globe", tr("Legg til sted"), tr("Velg på kartet hvor det er tatt"), ("spot", None, "")))
    for tag in d.get("tags") or []:
        facts.append(("tag", tag["value"], "", ("tag", tag["id"], tag["value"])))
    return facts
