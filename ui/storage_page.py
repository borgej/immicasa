"""The page in the settings about what the app keeps on this PC."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from shiboken6 import isValid

from core import settings
from core.language import many, tr
from core.library import file_size
from core.problems import explain
from core.storage import KINDS, REST, measure
from ui.dialogs import ask
from ui.theme import Button, icon, theme

ROWS = {
    "thumbs": ("photos", tr("Miniatyrer"), tr("Små utgaver av bildene, så de vises raskt. Lages på nytt når de trengs.")),
    "library": ("album", tr("Bibliotek"), tr("Mapper, album, etiketter, bildetekster, navn på personer og det appen har funnet i bildene.")),
    "content": ("search", tr("Smart søk"), tr("Modellen som er lastet ned.")),
    "faces": ("people", tr("Ansiktsgjenkjenning"), tr("Modellen som er lastet ned.")),
    "text": ("text", tr("Tekst i bilder"), tr("Modellen som er lastet ned.")),
    "map": ("globe", tr("Kart"), tr("Kartet for stedene du har sett på.")),
    "program": ("open", tr("Rask start"), tr("En kopi av appen, så bilder du åpner fra Utforsker, vises raskt.")),
    REST: ("settings", tr("Innstillinger og annet"), tr("Valgene dine, og feil appen har skrevet ned."))}


class StoragePage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.home = window, settings.data_dir()
        self._asked = False
        self.total = QLabel(tr("Regner ut størrelsen …"), wordWrap=True)
        self.total.setProperty("heading", True)
        self.where = QLabel(str(self.home), wordWrap=True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.b_folder = Button("folder", tr("Åpne &mappen"), slot=lambda: self.open(self.home), kind="plain")
        self.b_clear = Button("trash", tr("&Tøm …"), slot=self.clear, kind="plain")
        self.b_clear.setAccessibleName(tr("Tøm miniatyrene"))
        self.b_clear.setEnabled(False)
        top = QHBoxLayout()
        top.setSpacing(16)
        both = QVBoxLayout()
        both.setSpacing(2)
        both.addWidget(self.total)
        both.addWidget(self.where)
        top.addLayout(both, 1)
        top.addWidget(self.b_folder, 0, Qt.AlignmentFlag.AlignVCenter)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.rows: dict[str, tuple[QLabel, list[QWidget]]] = {}
        self._marks: list[tuple[QLabel, str]] = []
        for at, (kind, (glyph, name, words)) in enumerate(ROWS.items()):
            path = self.home / KINDS[kind] if kind in KINDS else self.home
            mark, title, note, size = QLabel(), QLabel(name), QLabel(words, wordWrap=True), QLabel()
            note.setProperty("muted", True)
            size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._marks.append((mark, glyph))
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(title)
            text.addWidget(note)
            b = Button("folder", tip=tr("Vis {path}", path=path), slot=lambda p=path: self.open(p if p.is_dir() else self.home))
            b.setAccessibleName(tr("Vis mappen") + ": " + name)
            grid.addWidget(mark, at, 0)
            grid.addLayout(text, at, 1)
            grid.addWidget(size, at, 2)
            grid.addWidget(b, at, 3)
            all_ = [mark, title, note, size, b]
            if kind == "thumbs":
                grid.addWidget(self.b_clear, at, 4)
            self.rows[kind] = size, all_
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        lay.addLayout(top)
        lay.addLayout(grid)
        window.thumbs.cleared.connect(self._cleared)
        self.restyle()

    def restyle(self) -> None:
        for mark, glyph in self._marks:
            mark.setPixmap(icon(glyph, theme().muted).pixmap(QSize(16, 16)))

    def open(self, path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._asked:
            self._asked = True
            self.count()

    def count(self) -> None:
        home, thumbs = self.home, self.window_.thumbs

        def done(sizes: dict[str, int]) -> None:
            if not isValid(self):
                return
            self.total.setText(tr("{size} i alt", size=file_size(sum(sizes.values()))))
            for kind, (size, all_) in self.rows.items():
                size.setText(file_size(sizes[kind]) if sizes[kind] else tr("Tomt"))
                for w in all_:                  # what is not in use says nothing
                    w.setVisible(bool(sizes[kind]) or kind in ("thumbs", "library"))
            if thumbs.clearing:                 # asked for, and the window was closed and opened again
                self.rows["thumbs"][0].setText(tr("Tømmer …"))
            self.b_clear.setEnabled(not thumbs.clearing and sizes["thumbs"] > 0)
        self.window_.tasks.run(lambda: measure(home, lambda: thumbs.stopped), done, self._failed, quiet=True)

    def _failed(self, exc: Exception) -> None:
        if isValid(self):
            self.total.setText(explain(exc))

    def _cleared(self, percent: int) -> None:
        """Also when it was asked for in the settings before these."""
        self.rows["thumbs"][0].setText(tr("Tømmer … {n} %", n=percent))
        if percent == 100:
            self.count()

    def clear(self) -> None:
        if not ask(self, tr("Tømme miniatyrene?"), tr("Bildene dine røres ikke. Miniatyrene lages på nytt etter hvert som du ser på bildene, og så lenge vises de "
                                                      "litt saktere. De fra Immich hentes fra serveren igjen."), tr("Tøm"), glyph="trash"):
            return
        self.b_clear.setEnabled(False)
        self.rows["thumbs"][0].setText(tr("Tømmer …"))
        window = self.window_

        def done(left: int) -> None:
            if isValid(self):
                self.count()
            if left:
                window.toast(many(left, "1 miniatyr kunne ikke slettes.", "{n} miniatyrer kunne ikke slettes."))

        def failed(exc: Exception) -> None:
            window.toast(explain(exc))
            if isValid(self):
                self.count()
        window.tasks.run(window.thumbs.clear, done, failed, quiet=True)
