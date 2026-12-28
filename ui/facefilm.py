"""A film of one person where the face stays in the same place while the pictures glide into each other. The window plays it with small
pictures; what is saved is drawn by the same code with larger ones. Nothing is changed in the library or on the server."""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QEventLoop, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtMultimedia import QMediaCaptureSession, QMediaFormat, QMediaRecorder, QVideoFrame, QVideoFrameInput
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core import config
from core.api import ImmichError
from core.facefilm import laid, seen, spread
from core.language import decimal, tr
from core.library import Asset, assets_from_bucket, month_title, pictures
from ui import render
from ui.glass import Dialog
from ui.info import face_box
from ui.sheet import softened
from ui.theme import Button, Check, Choice, Slider

LOST = object()                                 # it could not be fetched now: asked for again the next time
SHAPES = ((tr("Skjerm (16:9)"), (1920, 1080)), (tr("Kvadrat"), (1080, 1080)), (tr("Mobil (9:16)"), (1080, 1920)))


@dataclass(frozen=True)
class Look:
    sheet: tuple[int, int] = (1920, 1080)
    size: float = config.FACEFILM_SIZE / 100    # of the face, in parts of the shorter side
    each: float = config.FACEFILM_EACH / 10     # seconds
    dates: bool = True
    newest: bool = False                        # first


@dataclass
class Still:
    """A picture with the person in it. face: in fractions of the picture."""
    asset: Asset
    face: tuple[float, float, float, float]
    small: QImage | None = None

    @property
    def month(self) -> str:
        return month_title(self.asset.taken[:7] + "-01")


def everyone_of(client, person: str) -> list[Asset]:
    """All pictures of them, the oldest first."""
    asked = {"personId": person, "visibility": "timeline"}
    months = [b["timeBucket"] for b in client.buckets(**asked)]
    if client.is_local:
        got = [client.bucket(m, **asked) for m in months]
    else:                                       # one question for each month, and there may be hundreds
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            got = list(pool.map(lambda m: client.bucket(m, **asked), months))
    found = [a for bucket in got for a in assets_from_bucket(bucket) if a.is_image]
    return sorted(found, key=lambda a: a.taken)


def face_in(client, asset: Asset, person: str) -> tuple[float, float, float, float] | None:
    boxes = [face_box(f) for f in client.faces(asset.id) if (f.get("person") or {}).get("id") == person]
    box = max(boxes, key=lambda b: b.width() * b.height(), default=None)
    return None if box is None or box.isEmpty() else (box.left(), box.top(), box.right(), box.bottom())


def large_enough(face, size: QSize) -> bool:
    return max((face[2] - face[0]) * size.width(), (face[3] - face[1]) * size.height()) >= config.FACEFILM_LEAST


def drawn(image: QImage, face, look: Look, size: tuple[int, int], text: str = "") -> QImage:
    """One picture of the film, with the same picture blurred where it does not reach."""
    w, h = size
    out = QImage(w, h, QImage.Format.Format_RGB32)
    if out.isNull():
        raise ValueError(tr("Bildet kunne ikke lages."))
    p = QPainter(out)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        x, y, wide, high = laid(face, (image.width(), image.height()), size, look.size)
        if x > 0 or y > 0 or x + wide < w or y + high < h:
            back = softened(image)
            room = QSize(w, h).scaled(back.size(), Qt.AspectRatioMode.KeepAspectRatio)
            p.drawImage(QRectF(0, 0, w, h), back, QRectF((back.width() - room.width()) / 2, (back.height() - room.height()) / 2, room.width(), room.height()))
            p.fillRect(0, 0, w, h, QColor.fromRgba(config.FACEFILM_SHADE))
        if wide < image.width() * .6:           # the painter only looks at the nearest pixels
            image = image.scaled(round(wide), round(high), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(x, y, wide, high), image, QRectF(image.rect()))
        if text:
            unit = min(w, h)
            font = QFont(p.font())
            font.setPixelSize(max(9, round(unit * config.FACEFILM_TEXT)))
            font.setWeight(QFont.Weight.DemiBold)
            p.setFont(font)
            edge = round(unit * config.FACEFILM_TEXT * 1.4)
            for off, colour in ((max(1, unit // 500), Qt.GlobalColor.black), (0, Qt.GlobalColor.white)):
                p.setPen(colour)
                p.drawText(QRectF(edge + off, off, w - 2 * edge, h - edge), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, text)
    finally:
        p.end()
    return out


def mixed(a: QImage, b: QImage | None, part: float) -> QImage:
    if b is None or part <= 0:
        return a
    out = a.copy()
    p = QPainter(out)
    p.setOpacity(part)
    p.drawImage(0, 0, b)
    p.end()
    return out


def write(path: Path, size: tuple[int, int], count: int, frame: Callable[[int], QImage], cancel=None) -> Path | None:
    """An MP4 of the pictures frame(0) to frame(count - 1), and where it is. None if it was stopped. Waits, in the thread it is called from."""
    part = path.with_name(f"{path.stem}.{os.getpid()}.part.mp4")       # the ending decides the format
    given, session, recorder, loop, look = QVideoFrameInput(), QMediaCaptureSession(), QMediaRecorder(), QEventLoop(), QTimer(interval=config.FILM_LOOK_MS)
    wrong: list[str] = []
    session.setVideoFrameInput(given)
    session.setRecorder(recorder)
    kind = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
    kind.setVideoCodec(QMediaFormat.VideoCodec.H264)
    recorder.setMediaFormat(kind)
    recorder.setQuality(QMediaRecorder.Quality.VeryHighQuality)
    recorder.setVideoResolution(QSize(*size))
    recorder.setVideoFrameRate(config.FACEFILM_RATE)
    recorder.setOutputLocation(QUrl.fromLocalFile(str(part)))
    recorder.errorOccurred.connect(lambda _e, text: wrong.append(text))
    for news in (given.readyToSendVideoFrame, recorder.recorderStateChanged, recorder.errorOccurred, look.timeout):
        news.connect(loop.quit)
    look.start()
    whole = False
    try:
        recorder.record()
        n, ready, moved = 0, None, time.monotonic()
        while n < count and not wrong and not (cancel and cancel.is_set()):
            if ready is None:
                ready = QVideoFrame(frame(n))
                ready.setStartTime(round(n * 1e6 / config.FACEFILM_RATE))
                ready.setEndTime(round((n + 1) * 1e6 / config.FACEFILM_RATE))
                moved = time.monotonic()        # the picture may have taken a while to fetch
            if given.sendVideoFrame(ready):
                n, ready, moved = n + 1, None, time.monotonic()
            elif time.monotonic() - moved > config.FACEFILM_WAIT_S:
                wrong.append(tr("Windows svarte ikke."))
            else:
                loop.exec()
        whole = n == count and not wrong
    finally:
        recorder.stop()                         # it lets go of the file only when it has stopped
        until = time.monotonic() + config.FACEFILM_WAIT_S
        while recorder.recorderState() != QMediaRecorder.RecorderState.StoppedState and time.monotonic() < until:
            loop.exec()
        if recorder.recorderState() != QMediaRecorder.RecorderState.StoppedState:
            wrong.append(tr("Windows svarte ikke."))
        look.stop()
        session.setRecorder(None)
        session.setVideoFrameInput(None)
        del recorder, given, session
        try:
            if whole and not wrong and part.exists():
                try:
                    os.replace(part, path)
                except PermissionError:         # the old one is open in a player: this one has taken a while to make
                    path = next(p for n in range(2, 1000) if not (p := path.with_name(f"{path.stem} ({n}){path.suffix}")).exists())
                    os.replace(part, path)
            else:
                part.unlink(missing_ok=True)
        except OSError as exc:
            wrong.append(exc.strerror or str(exc))
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
    if wrong:
        raise OSError(tr("Filmen kunne ikke lagres: {why}", why=wrong[0]))
    return path if whole else None


def made(client, stills: list[Still], look: Look, path: Path, progress=None, cancel=None) -> tuple[Path | None, int]:
    """The whole film, with at most two pictures in memory. Also how many could only be had as they were in the window."""
    order, poor = stills[::-1] if look.newest else stills, 0
    ready: dict[int, QImage] = {}

    def sheet(n: int) -> QImage:
        nonlocal poor
        if n not in ready:
            for old in [k for k in ready if k < n - 1]:
                del ready[old]
            s = order[n]
            if progress:
                progress(n, len(order), "")
            try:
                image = render.decode(client.thumbnail(s.asset.id, "preview"))
            except (ImmichError, ValueError, OSError):      # gone since the window was open
                poor += 1
                image = s.small
            ready[n] = drawn(image, s.face, look, look.sheet, s.month if look.dates else "")
        return ready[n]

    def frame(k: int) -> QImage:
        n, part = seen(k / config.FACEFILM_RATE, look.each, len(order))
        return mixed(sheet(n), sheet(n + 1) if part else None, part)
    return write(path, look.sheet, round(len(order) * look.each * config.FACEFILM_RATE), frame, cancel), poor


class Screen(QWidget):
    """Plays it, with what has come so far."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(*config.COLLAGE_BOARD)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.stills: list[Still] = []
        self.look, self.t, self.message = Look(), 0.0, ""
        self._drawn: dict[tuple, QImage] = {}
        self._beat = time.monotonic()
        self._clock = QTimer(self, interval=1000 // config.FACEFILM_RATE)
        self._clock.timeout.connect(self._tick)

    @property
    def playing(self) -> bool:
        return self._clock.isActive()

    def play(self, on: bool) -> None:
        self._beat = time.monotonic()
        self._clock.start() if on else self._clock.stop()

    def length(self) -> float:
        return len(self.stills) * self.look.each

    def show_these(self, stills: list[Still], look: Look) -> None:
        """The same picture stays on the screen when only the speed is another, or when more have come."""
        before, into = self._at(), self.t % self.look.each / self.look.each
        if (look.size, look.sheet, look.dates) != (self.look.size, self.look.sheet, self.look.dates):
            self._drawn.clear()
        self.stills, self.look = stills[::-1] if look.newest else list(stills), look
        n = next((i for i, s in enumerate(self.stills) if s is before), 0)
        self.t = (n + (into if n or before else 0)) * look.each if self.stills else 0.0
        self.update()

    def _at(self) -> Still | None:
        return self.stills[seen(self.t, self.look.each, len(self.stills))[0]] if self.stills else None

    def _tick(self) -> None:
        now = time.monotonic()
        if self.stills:
            before = seen(self.t, self.look.each, len(self.stills))
            self.t = (self.t + min(.2, now - self._beat)) % self.length()
            if seen(self.t, self.look.each, len(self.stills)) != before:        # nothing moves while a picture stands still
                self.update()
        self._beat = now

    def hideEvent(self, e) -> None:
        self.play(False)
        super().hideEvent(e)

    def resizeEvent(self, e) -> None:
        self._drawn.clear()
        super().resizeEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def _sheet(self, n: int, size: tuple[int, int]) -> QImage:
        s = self.stills[n]
        key = s.asset.id, size
        if key not in self._drawn:
            while len(self._drawn) > 3:
                del self._drawn[next(iter(self._drawn))]
            self._drawn[key] = drawn(s.small, s.face, self.look, size, s.month if self.look.dates else "")
        return self._drawn[key]

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if not self.stills:
            p.setPen(self.palette().text().color())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        ratio = self.devicePixelRatioF()
        room = QSize(*self.look.sheet).scaled((self.size().toSizeF() * ratio).toSize(), Qt.AspectRatioMode.KeepAspectRatio)
        size = max(2, room.width()), max(2, room.height())
        n, part = seen(self.t, self.look.each, len(self.stills))
        box = QRectF((self.width() - size[0] / ratio) / 2, (self.height() - size[1] / ratio) / 2, size[0] / ratio, size[1] / ratio)
        p.drawImage(box, self._sheet(n, size))
        if part:
            p.setOpacity(part)
            p.drawImage(box, self._sheet(n + 1, size))


class FaceFilmDialog(Dialog):
    """The answer is in `stills` and `look`."""

    def __init__(self, parent, client, tasks, person: str, name: str):
        super().__init__(parent)
        self.setWindowTitle(tr("Lag ansiktsfilm"))
        self.client, self.tasks, self.person, self.look = client, tasks, person, Look()
        self.assets: list[Asset] = []
        self._known: dict[str, Still | None] = {}       # None: the face cannot be used
        self._ticket, self._left, self._gone = 0, 0, []
        gone = self._gone
        self.destroyed.connect(lambda: gone.append(True))       # Qt would put the dialog itself in a parameter
        self.finished.connect(lambda _r: gone.append(True))
        self.screen_ = Screen()
        self.screen_.message = tr("Henter bildene …")
        self.screen_.clicked.connect(lambda: self.b_play.click())
        title = QLabel(tr("Ansiktsfilm av {name}", name=name) if name else tr("Lag ansiktsfilm"), wordWrap=True)
        title.setProperty("title", True)
        self.many, self.format = Choice(), Choice()
        for label, value in SHAPES:
            self.format.addItem(label, value)
        self.each = Slider(Qt.Orientation.Horizontal, minimum=config.FACEFILM_EACH_RANGE[0], maximum=config.FACEFILM_EACH_RANGE[1], value=config.FACEFILM_EACH)
        self.size_ = Slider(Qt.Orientation.Horizontal, minimum=config.FACEFILM_SIZE_RANGE[0], maximum=config.FACEFILM_SIZE_RANGE[1], value=config.FACEFILM_SIZE)
        self.dates, self.newest = Check(tr("Vis &måned og år"), checked=True), Check(tr("&Nyeste først"))
        self.facts = QLabel(wordWrap=True)
        self.facts.setProperty("muted", True)
        self.b_play = Button("pause", tr("&Pause"), "", self._play)
        self.b_save = Button("save", tr("&Lagre filmen …"), "", self.accept, "primary")
        self.b_save.setDefault(True)
        self.b_save.setEnabled(False)
        b_no = Button("close", tr("&Avbryt"), "", self.reject, "plain")
        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(title)
        self.pace = QLabel()
        for text, box in ((tr("Bilder"), self.many), (tr("Tid for hvert bilde"), self.each), (tr("Størrelse på ansiktet"), self.size_), (tr("Format"), self.format),
                          ("", self.dates), ("", self.newest), ("", self.facts)):
            if text:
                side.addSpacing(4)
                label = self.pace if box is self.each else QLabel(text)
                side.addWidget(label)
                box.setAccessibleName(text)
            side.addWidget(box)
        side.addStretch()
        for b in (self.b_save, b_no):
            side.addWidget(b)
        left = QWidget()
        left.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        left.setFixedWidth(config.COLLAGE_CHOICES)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(20)
        whole.addWidget(left)
        shown = QVBoxLayout()
        shown.setSpacing(12)
        shown.addWidget(self.screen_, 1)
        shown.addWidget(self.b_play, 0, Qt.AlignmentFlag.AlignHCenter)
        whole.addLayout(shown, 1)
        self.many.currentIndexChanged.connect(lambda _n: self._choose())
        self.format.currentIndexChanged.connect(lambda _n: self._change(sheet=tuple(self.format.currentData())))
        self.each.valueChanged.connect(lambda v: self._change(each=v / 10))
        self.size_.valueChanged.connect(lambda v: self._change(size=v / 100))
        self.dates.toggled.connect(lambda on: self._change(dates=on))
        self.newest.toggled.connect(lambda on: self._change(newest=on))
        self._due = QTimer(self, singleShot=True, interval=config.FACEFILM_TELL_MS)     # many come at once
        self._due.timeout.connect(self._show)
        room = self.screen().availableGeometry()
        self.resize(min(config.COLLAGE_WINDOW[0], room.width() - 60), min(config.COLLAGE_WINDOW[1], room.height() - 80))
        tasks.run(lambda: everyone_of(client, person), lambda found: gone or self._found(found), lambda exc: gone or self._failed(exc), quiet=True)

    @property
    def stills(self) -> list[Still]:
        return [s for a in self._these() if (s := self._known.get(a.id))]

    def _these(self) -> list[Asset]:
        return [self.assets[i] for i in spread([a.taken for a in self.assets], self.many.currentData() or 0)]

    def _failed(self, exc: Exception) -> None:
        self.screen_.message = tr("Bildene kunne ikke hentes: {why}", why=str(exc))
        self.screen_.update()

    def _found(self, assets: list[Asset]) -> None:
        self.assets = assets
        self.many.blockSignals(True)
        for n in [n for n in config.FACEFILM_MANY if n < len(assets)] + [min(len(assets), config.FACEFILM_MOST)]:
            self.many.addItem(tr("Alle ({n})", n=n) if n == len(assets) else tr("{n}, jevnt fordelt over tid", n=n), n)
        self.many.setCurrentIndex(min(config.FACEFILM_MANY_FIRST, self.many.count() - 1))
        self.many.blockSignals(False)
        self._choose()
        self.screen_.play(True)

    def _choose(self) -> None:
        """Only what is new is fetched."""
        self._ticket += 1
        ticket, gone, client, person = self._ticket, self._gone, self.client, self.person
        missing = [a for a in self._these() if a.id not in self._known]
        self._left = len(missing)

        def one(asset: Asset):
            if gone or ticket != self._ticket:
                return None
            face = face_in(client, asset, person)
            if face is None:
                return False
            image = render.decode(client.thumbnail(asset.id, "preview"))
            if not large_enough(face, image.size()):
                return False
            side = config.FACEFILM_SMALL
            if max(image.width(), image.height()) > side:
                image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            return Still(asset, face, image)

        def done(asset: Asset, still) -> None:
            if gone or still is None:
                return
            if still is not LOST and asset.id not in self._known:
                self._known[asset.id] = still or None
            if ticket == self._ticket:
                self._left -= 1
                if not self._due.isActive():
                    self._due.start()
        for a in missing:
            self.tasks.run(lambda a=a: one(a), lambda s, a=a: done(a, s), lambda _exc, a=a: done(a, LOST), quiet=True)
        self._show()

    def _change(self, **news) -> None:
        self.look = replace(self.look, **news)
        self._show()

    def _show(self) -> None:
        stills = self.stills
        self.pace.setText(tr("Tid for hvert bilde: {s} s", s=decimal(f"{self.look.each:.1f}")))
        self.screen_.message = (tr("Henter bildene …") if self._left else
                                tr("Ingen bilder der ansiktet er stort nok til en film.") if len(stills) < 2 else "")
        self.screen_.show_these(stills if len(stills) > 1 else [], self.look)
        self.b_save.setEnabled(len(stills) > 1 and not self._left)
        out = len(self._these()) - self._left - len(stills)
        seconds = round(len(stills) * self.look.each)
        lines = [tr("Henter: {now} av {total}", now=len(self._these()) - self._left, total=len(self._these()))] if self._left else []
        if len(stills) > 1 and not self._left:
            lines.append(tr("Filmen blir {time} lang.", time=f"{seconds // 60}:{seconds % 60:02}"))
        if out and not self._left:
            lines.append(tr("{pictures} er ikke med, fordi ansiktet er for lite eller ikke kunne hentes.", pictures=pictures(out)))
        self.facts.setText("\n".join(lines))

    def _play(self) -> None:
        on = not self.screen_.playing
        self.screen_.play(on)
        self.b_play.set_glyph("pause" if on else "play")
        self.b_play.setText(tr("&Pause") if on else tr("S&pill"))
