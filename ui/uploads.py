"""The panel in the corner that sends files to Immich and says how each of them went."""

from __future__ import annotations

import contextlib
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QProgressBar, QSizePolicy, QStyle,
                               QStyledItemDelegate, QVBoxLayout)

from core.language import tr, number
from core import config, transfer
from core.api import ReadOnlyError
from core.catalog import Catalog
from core.problems import explain
from ui import render
from ui.glide import Glide
from ui.tasks import Tasks
from ui.theme import CAPTION, Button, ShortLabel, font, icon, theme

FILE = Qt.ItemDataRole.UserRole
WAITING, SENDING, NEW, KNOWN, TRASHED, FAILED, STOPPED = "waiting", "sending", "new", "known", "trashed", "failed", "stopped"
STEPS = 64                              # the bar is divided this finely within each file, so one big file is no standstill
TEXTS = {WAITING: tr("Venter"), SENDING: tr("Laster opp …"), NEW: tr("Lastet opp"), KNOWN: tr("Finnes fra før"),
         TRASHED: tr("Finnes fra før, i papirkurven"), STOPPED: tr("Ikke lastet opp")}
GLYPH = {NEW: "check", KNOWN: "photos", TRASHED: "trash", FAILED: "close", STOPPED: "close"}


@dataclass(eq=False)
class File:
    path: Path
    client: object                              # None once the app has moved to another server
    album: tuple[str, str] | None = None        # id, name
    state: str = WAITING
    problem: str = ""
    ident: str = ""                             # the picture in Immich
    picture: QPixmap | None = None
    row: QListWidgetItem | None = None
    here: tuple[Catalog, str] | None = None     # a picture in the library on this PC, which may get a new name while it waits
    extra: tuple[list[str], str | None] | None = None       # its labels and caption, should it leave the library meanwhile
    part: float = 0.0                           # how much of this file has been sent, while it is being sent

    @property
    def text(self) -> str:
        return tr("Feilet: {problem}", problem=self.problem) if self.state == FAILED else TEXTS[self.state]


def summary(files: list[File]) -> str:
    count = lambda *states: sum(f.state in states for f in files)
    parts = [f"{number(n)} {what}" for n, what in (
        (count(NEW), tr("lastet opp")), (count(KNOWN, TRASHED), tr("fantes fra før")), (count(FAILED), tr("feilet")),
        (count(STOPPED), tr("ikke lastet opp"))) if n]
    return ", ".join(parts)


class Row(QStyledItemDelegate):
    SIDE = 36

    def sizeHint(self, _option, _index) -> QSize:
        return QSize(100, config.UPLOAD_ROW)

    def paint(self, p: QPainter, option, index) -> None:
        t, f, r = theme(), index.data(FILE), option.rect
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        states = QStyle.StateFlag
        if f.ident and option.state & (states.State_MouseOver | states.State_HasFocus):
            p.fillRect(r, t.hover)
        box = QRectF(r.left() + 12, r.top() + (r.height() - self.SIDE) / 2, self.SIDE, self.SIDE)
        path = QPainterPath()
        path.addRoundedRect(box, 4, 4)
        p.fillPath(path, t.placeholder)
        if f.picture:
            p.setClipPath(path)
            p.drawPixmap(box, f.picture, QRectF(f.picture.rect()))
            p.setClipping(False)
        x, w = r.left() + 60, r.width() - 72
        p.setFont(font(13))
        p.setPen(t.text)
        p.drawText(x, r.top() + 5, w, 20, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(f.path.name, Qt.TextElideMode.ElideMiddle, w))
        if f.state in GLYPH:
            icon(GLYPH[f.state], t.red if f.state == FAILED else t.muted).paint(p, x, r.top() + 28, 12, 12)
            x, w = x + 18, w - 18
        p.setFont(font(CAPTION))
        p.setPen(t.red if f.state == FAILED else t.muted)
        p.drawText(x, r.top() + 25, w, 18, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(f.text, Qt.TextElideMode.ElideRight, w))
        p.restore()


def square(path: Path, side: int) -> QImage | None:
    """The middle of the picture, no larger than it is drawn: there may be thousands."""
    try:
        image = render.reduced(str(path), side * 4)         # with enough left when a long one is cut to its middle
    except OSError:
        return None
    if image.isNull():                          # the upload will say what is wrong
        return None
    image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    return image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)


class Files(QListWidget):
    chosen = Signal(object)

    def __init__(self):
        super().__init__()
        self.setItemDelegate(Row(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        Glide(self)
        self.setAccessibleName(tr("Filer som lastes opp"))
        self.itemClicked.connect(lambda item: self.chosen.emit(item.data(FILE)))

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem():
            self.chosen.emit(self.currentItem().data(FILE))
        else:
            super().keyPressEvent(e)


class Uploads(QFrame):
    changed = Signal()                          # its size, or whether it is shown
    opened = Signal(str, str)                   # a picture in Immich: id, file name
    finished = Signal(bool)                     # nothing left to send; whether Immich has something new

    def __init__(self, parent):
        super().__init__(parent, objectName="uploads")
        self.files: list[File] = []
        self._waiting: deque[File] = deque()
        self._sending = 0
        self._quit = threading.Event()
        self.tasks = Tasks(self)
        self.tasks.pool.setMaxThreadCount(config.UPLOADS_AT_ONCE)
        self.title = ShortLabel()
        self.title.setProperty("heading", True)
        self.where = ShortLabel()
        self.where.setProperty("muted", True)
        self.b_retry = Button("redo", tr("Prøv ig&jen"), tr("Last opp dem som ikke ble lastet opp"), self.retry, "plain")
        self.b_stop = Button("stop", tr("Avbryt"), tr("Stopp opplastingen"), self.stop, "plain")
        self.b_close = Button("close", tip=tr("Lukk"), slot=self.dismiss)
        self.bar = QProgressBar(textVisible=False)
        self.bar.setFixedHeight(4)
        self.bar.setAccessibleName(tr("Fremdrift"))
        self.list = Files()
        self.list.chosen.connect(lambda f: f.ident and self.opened.emit(f.ident, f.path.name))
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(self.title)
        words.addWidget(self.where)
        head = QHBoxLayout()
        head.setContentsMargins(14, 10, 8, 8)
        head.setSpacing(6)
        head.addLayout(words, 1)
        head.addWidget(self.b_stop)
        head.addWidget(self.b_close)
        for label in (self.title, self.where):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot = QHBoxLayout()
        foot.setContentsMargins(14, 0, 14, 0)
        foot.addStretch()
        foot.addWidget(self.b_retry)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 6)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.bar)
        lay.addWidget(self.list)
        lay.addLayout(foot)
        self.setFixedWidth(config.UPLOAD_WIDTH)
        self._away = QTimer(self, singleShot=True, interval=config.UPLOAD_SHOWN_MS)
        self._away.timeout.connect(self._leave)
        self._tick = QTimer(self, interval=300)          # while one file is being sent, the bar must still move
        self._tick.timeout.connect(self._moving)
        self.hide()

    @property
    def left(self) -> int:
        return len(self._waiting) + self._sending

    def add(self, client, paths: list[Path], album: tuple[str, str] | None = None,
            here: list[tuple[Catalog, str]] | None = None) -> None:
        """here: which picture in the library each of them is."""
        if not self.left:                       # the last round is over
            self.files.clear()
            self.list.clear()
        for path, known in zip(paths, here or [None] * len(paths)):
            f = File(path, client, album, here=known)
            if known:
                with contextlib.suppress(ValueError):
                    f.extra = known[0].sidecar(known[1])
            f.row = QListWidgetItem()
            f.row.setData(FILE, f)
            f.row.setData(Qt.ItemDataRole.AccessibleTextRole, path.name)
            self.list.addItem(f.row)
            self.files.append(f)
            self._waiting.append(f)
        self._away.stop()
        self.list.setFixedHeight(config.UPLOAD_ROW * min(len(self.files), config.UPLOAD_ROWS))
        self.show()
        self.raise_()
        self._pump()

    def stop(self) -> None:
        """What is being sent right now is sent to the end."""
        while self._waiting:
            self._set(self._waiting.popleft(), STOPPED)
        self._refresh()

    def forget_server(self) -> None:
        """The app is now connected to another server, where none of this belongs."""
        self.stop()
        for f in self.files:
            f.client, f.ident = None, ""
        self._refresh()

    def abandon(self) -> None:
        """The app is closing: cut off what is being sent, too."""
        self._quit.set()
        self.stop()

    def retry(self) -> None:
        for f in self.files:
            if f.client and f.state in (FAILED, STOPPED):
                self._set(f, WAITING)
                self._waiting.append(f)
        self._pump()

    def dismiss(self) -> None:
        if not self.left:
            self._away.stop()
            self.hide()
            self.files.clear()
            self.list.clear()
            self.changed.emit()

    def _leave(self) -> None:
        if self.underMouse() or self.list.hasFocus():
            self._away.start()
        else:
            self.dismiss()

    def _set(self, f: File, state: str, problem: str = "") -> None:
        f.state, f.problem = state, problem
        f.row.setToolTip(f"{f.path}\n{f.text}")
        f.row.setData(Qt.ItemDataRole.AccessibleTextRole, f"{f.path.name}: {f.text}")
        self.list.viewport().update()

    def _pump(self) -> None:
        while self._waiting and self._sending < config.UPLOADS_AT_ONCE:
            self._send(self._waiting.popleft())
        if not self._sending:
            self._tick.stop()
        self._refresh()

    def _moving(self) -> None:
        if self._sending:
            self._refresh()

    def _send(self, f: File) -> None:
        self._sending += 1
        f.part = 0.0
        self._tick.start()
        self._set(f, SENDING)
        if not self.list.underMouse():
            self.list.scrollToItem(f.row)

        c, album, side = f.client, f.album[0] if f.album else None, round(Row.SIDE * self.devicePixelRatioF())

        def work():
            path, picture, file, extra = f.path, None, None, None
            try:
                if f.here:
                    catalog, i = f.here
                    try:
                        file, extra = catalog.hold(i), catalog.sidecar(i)
                        path = Path(file.name)
                    except ValueError:          # its folder was taken out of the library, but the user asked for this file
                        if file:
                            file.close()
                        file, extra = open(path, "rb"), f.extra
                if f.picture is None and path.suffix.lower() in config.READABLE:
                    picture = square(path, side)
                return path, picture, *transfer.send(c, path, album, self._quit, extra, file,
                                                     got=lambda d, t: setattr(f, "part", min(1.0, d / t))), ""
            except ReadOnlyError:               # locked while the file was being read
                return path, picture, STOPPED, "", ""
            except transfer.NotInAlbum as exc:
                return path, picture, FAILED, exc.ident, explain(exc)
            except Exception as exc:            # shown on the row, with its picture
                return path, picture, FAILED, "", explain(exc)

        def done(result):
            f.path, picture, state, ident, problem = result
            f.ident = ident if f.client else ""
            f.picture = QPixmap.fromImage(picture) if picture else f.picture
            over(state, problem)

        def over(state, problem=""):
            self._sending -= 1
            self._set(f, state, problem)
            self._pump()
            if not self.left:
                self.finished.emit(any(x.ident and (x.state in (NEW, FAILED) or x.album and x.state == KNOWN)
                                       for x in self.files))
                if all(x.state in (NEW, KNOWN) for x in self.files):
                    self._away.start()
                worst = next((x for x in self.files if x.state == FAILED), None)
                if worst:
                    self.list.scrollToItem(worst.row)
        self.tasks.run(work, done, lambda exc: over(FAILED, explain(exc)), quiet=True)

    def _refresh(self) -> None:
        total, left = len(self.files), self.left
        done = (total - left) + sum(f.part for f in self.files if f.state == SENDING)   # a file may be half sent
        self.bar.setMaximum(total * STEPS)
        self.bar.setValue(round(done * STEPS))
        self.bar.setVisible(bool(left))
        self.title.setText(tr("Laster opp {now} av {total}", now=number(total - left + 1), total=number(total)) if left else summary(self.files))
        albums = {f.album[1] for f in self.files if f.album}
        self.where.setText(tr("I albumet «{album}»", album=albums.pop()) if len(albums) == 1 else "")
        self.where.setVisible(bool(self.where.text()))
        self.b_stop.setVisible(bool(self._waiting))
        self.b_close.setVisible(not left)
        self.b_retry.setVisible(not left and any(f.client and f.state in (FAILED, STOPPED) for f in self.files))
        self.adjustSize()
        self.changed.emit()
