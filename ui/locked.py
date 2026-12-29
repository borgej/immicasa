"""The locked folder in Immich, in a window of its own, so that nothing from it ends up among the other pictures or on the disk."""

from __future__ import annotations

from PySide6.QtCore import QRegularExpression, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter, QPixmap, QRegularExpressionValidator, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from core.config import DIALOG_MARGINS, DIALOG_TEXT, LOCKED_SIZE
from core.language import many, tr
from core.library import Asset, pictures
from core.locked import Locked
from core.problems import explain
from core.video import VideoRelay
from ui.dialogs import buttons
from ui.glass import Dialog
from ui.lightbox import Lightbox
from ui.render import decode, in_memory
from ui.tasks import Tasks, Thumbnails
from ui.theme import Button, Slider


class Unkept(Thumbnails):
    """Only in memory."""

    def fetch(self, client, _key: str, _kind: str, ident: str) -> QImage:
        return in_memory(client.thumbnail(ident))


class Door(Dialog):
    """Asks for the login the first time, and for the PIN code each time. Accepted when the folder is open."""

    def __init__(self, parent, client: Locked, tasks: Tasks, email: str = ""):
        super().__init__(parent)
        self.client, self.tasks, self._gone = client, tasks, False         # the tasks may outlive this window
        self.setWindowTitle(tr("Låst mappe"))
        title = QLabel(tr("Åpne den låste mappen"))
        title.setProperty("title", True)
        self.note = note = QLabel(tr("Skriv PIN-koden du bruker i Immich.") if client.logged_in else
                      tr("Immich viser ikke denne mappen med API-nøkkelen, så du må logge inn med den vanlige kontoen din. "
                         "Passordet og PIN-koden lagres ikke, og innloggingen glemmes når appen lukkes."), wordWrap=True)
        note.setProperty("muted", True)
        note.setFixedWidth(DIALOG_TEXT)
        self.email, self.password, self.pin = QLineEdit(email), QLineEdit(echoMode=QLineEdit.EchoMode.Password), QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.pin.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,6}"), self.pin))
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.problem.setFixedWidth(DIALOG_TEXT)
        self.problem.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(6)
        lay.addWidget(title)
        lay.addWidget(note)
        self._login = []                        # only shown when there is no login
        for words, field, there in ((tr("&E-post"), self.email, not client.logged_in), (tr("&Passord"), self.password, not client.logged_in),
                                    (tr("P&IN-kode"), self.pin, True)):
            name = QLabel(words)
            name.setBuddy(field)
            field.setAccessibleName(words.replace("&", ""))
            for w in (name, field):
                w.setVisible(there)
                if field is not self.pin:
                    self._login.append(w)
                lay.addWidget(w)
        lay.addWidget(self.problem)
        lay.addSpacing(8)
        self.ok, row = buttons(self, tr("&Åpne"), "unlock")
        self.ok.clicked.disconnect()
        self.ok.clicked.connect(self._try)
        lay.addLayout(row)
        (self.pin if client.logged_in else self.password if email else self.email).setFocus()

    def _try(self) -> None:
        c, email, password, pin = self.client, self.email.text().strip(), self.password.text(), self.pin.text()
        if not c.logged_in and not (email and password) or len(pin) != 6:
            return self._say(tr("PIN-koden har seks tall.") if c.logged_in or email and password else tr("Fyll ut alle feltene."))
        self.ok.setEnabled(False)

        def work() -> None:
            if not c.logged_in:
                c.login(email, password)
            c.unlock(pin)

        def failed(exc: Exception) -> None:
            if self._gone:
                return
            self.ok.setEnabled(True)
            for w in self._login:
                w.setVisible(not c.logged_in)
            self._say(explain(exc))
            field = self.pin if c.logged_in else self.password
            field.clear()
            field.setFocus()

        def opened(_n) -> None:
            if self._gone:                      # "Avbryt" while it was on its way
                return self.tasks.run(c.lock, None, lambda _exc: None, quiet=True)
            self.accept()
        self.tasks.run(work, opened, failed, quiet=True)

    def _say(self, words: str) -> None:
        self.problem.setText(words)
        self.problem.show()
        self.adjustSize()

    def done(self, answer: int) -> None:
        self._gone = True
        for field in (self.password, self.pin):
            field.clear()
        super().done(answer)


class Picture(QWidget):
    def __init__(self):
        super().__init__()
        self.image, self.words = QPixmap(), ""

    def show_image(self, image: QPixmap, words: str = "") -> None:
        self.image, self.words = image, words
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self.image.isNull():
            return p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.words)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        p.drawPixmap((self.width() - size.width()) // 2, (self.height() - size.height()) // 2, size.width(), size.height(), self.image)


class LockedWindow(Dialog):
    _came = Signal(int, object)

    def __init__(self, parent, client: Locked, tasks: Tasks, cell: int, read_only: bool = False, even: bool = False):
        super().__init__(parent)
        self.client, self.tasks, self.relay, self.changed, self._turn, self._gone = client, tasks, None, False, 0, False
        self.read_only = read_only
        self.player: QMediaPlayer | None = None
        self.asset: Asset | None = None
        self.setWindowTitle(tr("Låst mappe"))
        self.resize(QSize(*LOCKED_SIZE).boundedTo(parent.size()))
        self.thumbs = Unkept(None, self)
        self.thumbs.set_client(client)
        self.box = Lightbox(self.thumbs)
        self.box.even = even
        self.box.set_cell(cell)
        self.box.opened.connect(self._open)
        self.box.selection_changed.connect(self._tell)
        self.picture, self.video = Picture(), QVideoWidget()
        self.stack = QStackedWidget()
        for w in (self.box, self.picture, self.video):
            self.stack.addWidget(w)
        self.words = QLabel()
        self.words.setProperty("title", True)
        self.b_back = Button("back", tr("&Tilbake"), slot=self._close_picture, kind="plain")
        self.b_before = Button("left", tip=tr("Forrige bilde"), slot=lambda: self._step(-1))
        self.b_after = Button("right", tip=tr("Neste bilde"), slot=lambda: self._step(1))
        self.b_play = Button("pause", tip=tr("Spill av eller pause (mellomrom)"), slot=self._play_or_pause)
        self.seek = Slider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName(tr("Tidslinje"))
        self.seek.valueChanged.connect(lambda v: self.player and self.seek.isSliderDown() and self.player.setPosition(v))
        self.b_out = Button("unlock", tr("&Flytt ut av mappen"), tr("Appen er skrivebeskyttet. Klikk hengelåsen i hovedvinduet for å flytte bilder.") if read_only else tr("Bildene kommer tilbake blant de andre i Immich"), self._take_out, "plain")
        self.b_lock = Button("lock", tr("&Lås og lukk"), slot=self.accept, kind="primary")
        for b in (self.b_back, self.b_out, self.b_lock):
            b.setAutoDefault(False)
        top, low = QHBoxLayout(), QHBoxLayout()
        for w in (self.b_back, self.words):
            top.addWidget(w)
        top.addStretch()
        for w in (self.b_out, self.b_lock):
            top.addWidget(w)
        low.addWidget(self.b_before)
        low.addWidget(self.b_play)
        low.addWidget(self.seek, 1)
        low.addStretch()
        low.addWidget(self.b_after)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        lay.addLayout(top)
        lay.addWidget(self.stack, 1)
        lay.addLayout(low)
        for key, slot in (("Left", lambda: self._step(-1)), ("Right", lambda: self._step(1)), ("Space", self._play_or_pause)):
            QShortcut(QKeySequence(key), self.picture, slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
            QShortcut(QKeySequence(key), self.video, slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._show(0)
        self.box.set_view(None, tr("Henter bilder …"))
        self._fetch()

    def _run(self, work, then) -> None:
        def failed(exc: Exception) -> None:
            if self._gone:
                return
            if getattr(exc, "status", 0) == 401:                # Immich has locked it by itself
                self.expired = True
                return self.reject()
            self.box.set_view(None, explain(exc)) if not self.box.view_data else self.words.setText(explain(exc))
        self.tasks.run(work, lambda value: self._gone or then(value), failed, quiet=True)
    expired = False

    def _fetch(self) -> None:
        self._run(self.client.view, lambda view: (self.box.set_view(view, tr("Den låste mappen er tom.\nVelg bilder i Immich, høyreklikk og velg «Flytt til låst mappe».")),
                                                  self._tell(), self.box.setFocus()))

    # ---- what is shown
    def _show(self, page: int) -> None:
        self.stack.setCurrentIndex(page)
        self.b_back.setVisible(page > 0)
        for b in (self.b_before, self.b_after):
            b.setVisible(page > 0)
        for w in (self.b_play, self.seek):
            w.setVisible(page == 2)
        self._tell()

    def _chosen(self) -> list[Asset]:
        return [self.asset] if self.asset else list(self.box.selected.values())

    def _tell(self) -> None:
        n, every = len(self._chosen()), len(self.box.loaded_assets())
        self.b_out.setEnabled(n > 0 and not self.read_only)
        self.words.setText("" if self.asset else many(n, "{n} valgt", "{n} valgt") if n else pictures(every) if every else tr("Låst mappe"))

    def _open(self, asset: Asset) -> None:
        self.asset, self._turn = asset, self._turn + 1
        turn, c = self._turn, self.client
        self._stop()
        if not asset.is_image:
            self._show(2)
            self.video.setFocus()
            return self._play(asset)
        self.picture.show_image(self.thumbs.get(asset.cache_key) or QPixmap(), tr("Henter bildet …"))
        self._show(1)
        self.picture.setFocus()
        self._run(lambda: decode(c.thumbnail(asset.id, "preview"), in_memory),
                  lambda image: turn == self._turn and self.picture.show_image(QPixmap.fromImage(image)))

    def _step(self, by: int) -> None:
        every = [a.id for a in self.box.loaded_assets()]
        if self.asset and self.asset.id in every and 0 <= (n := every.index(self.asset.id) + by) < len(every):
            self._open(self.box.loaded_assets()[n])

    def _close_picture(self) -> None:
        self._turn += 1
        self._stop()
        self.asset = None
        self.picture.show_image(QPixmap())
        self._show(0)
        self.box.setFocus()

    # ---- video
    def _play(self, asset: Asset) -> None:
        if self.relay is None:
            self.relay = VideoRelay(self.client)
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.player.setAudioOutput(QAudioOutput(self))
            self.player.setVideoOutput(self.video)
            self.player.durationChanged.connect(self.seek.setMaximum)
            self.player.positionChanged.connect(lambda v: self.seek.isSliderDown() or self.seek.setValue(v))
            self.player.playbackStateChanged.connect(
                lambda s: self.b_play.set_glyph("pause" if s == QMediaPlayer.PlaybackState.PlayingState else "play"))
            self.player.errorOccurred.connect(lambda *_e: self.words.setText(tr("Kunne ikke spille av videoen. Gå tilbake og åpne den på nytt.")))
        self.player.setSource(QUrl(self.relay.url(asset.id)))
        self.player.play()

    def _play_or_pause(self) -> None:
        if self.player and self.stack.currentIndex() == 2:
            playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            self.player.pause() if playing else self.player.play()

    def _stop(self) -> None:
        if self.player:
            self.player.stop()
            self.player.setSource(QUrl())

    # ---- out of it, and away
    def _take_out(self) -> None:
        ids = [a.id for a in self._chosen()]
        if not ids or self.read_only:
            return
        self.b_out.setEnabled(False)
        self.changed = True                     # also when the window is closed before the answer comes

        def out(_n) -> None:
            if self.asset:
                self._close_picture()
            for i in ids:
                self.box.selected.pop(i, None)
            self.box.remove_assets(set(ids))
            self._tell()
        self._run(lambda: self.client.take_out(ids), out)

    def reject(self) -> None:
        if self.asset and not self.expired:     # Esc: one step at a time
            return self._close_picture()
        super().reject()

    def done(self, answer: int) -> None:
        self._gone = True
        self._stop()
        self.thumbs.stop()
        if self.relay:
            self.relay.close()
        super().done(answer)
