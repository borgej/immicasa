"""Tells that there is a newer version, and puts it in place when the user wants it."""

from __future__ import annotations

from threading import Event

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from core import update
from core.config import DIALOG_MARGINS, DIALOG_TEXT
from core.language import tr
from core.library import file_size
from ui.glass import Dialog
from ui.tasks import Tasks
from ui.theme import signed
from version import __version__

FOUND, FETCHING, READY = "found", "fetching", "ready"


class Updates(QObject):
    changed = Signal()
    told = Signal(float)                        # how much has been fetched, 0 to 1
    said = Signal(str)                          # something the user should know
    answered = Signal(str, str)                 # to the one who asked: "new", "none" or "failed", and the words

    def __init__(self, parent=None):
        super().__init__(parent)
        self.release: update.Release | None = None
        self.state = self.problem = ""
        self.ready = None                       # the file that takes the place of this one when the app has closed
        self.by_hand = False                    # the app cannot write where it is
        self.tasks, self._cancel, self._asking = Tasks(self), Event(), False
        self._waited = False                    # the user waits for the answer

    def look(self, auto: bool = False, asked: bool = False) -> None:
        """auto: fetch it as well. asked: the user waits for an answer, also when there is nothing new."""
        if self.state in (FETCHING, READY):
            if asked:
                self._answer()
            return
        self._waited |= asked                   # it may be looking already, since the app started
        if self._asking:
            return
        self._asking = True

        def done(release) -> None:
            self._asking, waited, self._waited = False, self._waited, False
            if self.state in (FETCHING, READY):    # the user was faster
                return self._answer() if waited else None
            self.release = release
            self.state, self.problem = FOUND if release else "", ""
            self.changed.emit()
            if release and auto and release.file and update.program():
                self.fetch()
            if waited:
                self._answer()

        def failed(exc: Exception) -> None:
            self._asking, waited, self._waited = False, self._waited, False
            if waited:
                self.answered.emit("failed", tr("Fikk ikke sett etter ny versjon: {why}", why=update.reason(exc)))
        self.tasks.run(update.newer, done, failed)

    def _answer(self) -> None:
        if not self.release:
            return self.answered.emit("none", tr("Du har den nyeste versjonen."))
        version = self.release.version
        self.answered.emit("new", tr("ImmiCasa {version} er hentet.", version=version) if self.state == READY else
                           tr("ImmiCasa {version} hentes nå.", version=version) if self.state == FETCHING else tr("ImmiCasa {version} er kommet.", version=version))

    def fetch(self) -> None:
        if self.state != FOUND:
            return
        self.state, self.problem = FETCHING, ""
        self._cancel, release = Event(), self.release
        cancel = self._cancel
        self.changed.emit()

        def done(ready) -> None:
            self.ready, self.state = ready, READY if ready else FOUND
            self.changed.emit()
            if ready:
                self.said.emit(tr("ImmiCasa {version} er hentet, og brukes fra neste gang appen starter.", version=release.version))

        def failed(exc: Exception) -> None:
            self.state, self.problem = FOUND, tr("Oppdateringen ble ikke hentet: {why}", why=update.reason(exc))
            self.by_hand = isinstance(exc, PermissionError)
            self.changed.emit()
        self.tasks.run(lambda: update.fetch(release, self.told.emit, cancel), done, failed)

    def cancel(self) -> None:
        self._cancel.set()

    def close(self, wait: int) -> None:
        self.cancel()
        self.tasks.pool.waitForDone(wait)


class UpdateDialog(Dialog):
    """Closing it does not stop anything: the button in the main window opens it again. Accepted: start the app again."""

    def __init__(self, parent, updates: Updates):
        super().__init__(parent)
        self.updates, release = updates, updates.release
        self.setWindowTitle(tr("Ny versjon"))
        title = QLabel(f"ImmiCasa {release.version}")
        title.setProperty("title", True)
        self.words = QLabel(wordWrap=True)
        self.words.setFixedWidth(DIALOG_TEXT)
        self.problem = QLabel(wordWrap=True)
        self.problem.setFixedWidth(DIALOG_TEXT)
        self.problem.setProperty("problem", True)
        self.bar = QProgressBar(maximum=1000, textVisible=False)
        self.bar.setAccessibleName(tr("Henter oppdateringen"))
        news = signed(QPushButton(tr("&Hva er nytt?")), "info")
        news.setToolTip(release.page)
        news.clicked.connect(self._open_page)
        self.go, self.later = QPushButton(default=True), QPushButton()
        self.go.setProperty("kind", "primary")
        self.go.clicked.connect(self._go)
        self.later.clicked.connect(self._later)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(news)
        buttons.addStretch()
        buttons.addWidget(self.later)
        buttons.addWidget(self.go)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        for w in (title, self.words, self.bar, self.problem):
            lay.addWidget(w)
        lay.addLayout(buttons)
        updates.changed.connect(self._show)
        updates.told.connect(self._tell)
        self._show()
        self.go.setFocus()

    def _tell(self, part: float) -> None:
        self.bar.setValue(round(part * 1000))

    def _show(self) -> None:
        state, release = self.updates.state, self.updates.release
        self.by_hand = self.updates.by_hand or not (release.file and update.program())
        self.words.setText(
            tr("Den nye versjonen er hentet. Start appen på nytt for å bruke den.") if state == READY else
            tr("Henter oppdateringen. Du kan lukke dette vinduet og bruke appen imens.") if state == FETCHING else
            tr("Du har {version}. Den nye lastes ned fra GitHub.", version=__version__) if self.by_hand else
            tr("Du har {version}. Den nye er på {size} og hentes fra GitHub.", version=__version__, size=file_size(release.weight)))
        self.bar.setVisible(state == FETCHING)
        self.problem.setText(self.updates.problem)
        self.problem.setVisible(bool(self.updates.problem))
        self.go.setText(tr("&Start på nytt") if state == READY else tr("Åpne &nedlastingssiden") if self.by_hand else tr("&Oppdater"))
        self.go.setVisible(state != FETCHING)
        signed(self.go, "refresh" if state == READY else "globe" if self.by_hand else "download")
        self.later.setText(tr("&Avbryt") if state == FETCHING else tr("S&enere"))
        signed(self.later, "close")
        self.adjustSize()

    def _open_page(self) -> None:
        QDesktopServices.openUrl(QUrl(self.updates.release.page))

    def _go(self) -> None:
        if self.updates.state == READY:
            self.accept()
        elif self.by_hand:
            self._open_page()
            self.reject()
        else:
            self.updates.fetch()

    def _later(self) -> None:
        if self.updates.state == FETCHING:
            self.updates.cancel()
        else:
            self.reject()
