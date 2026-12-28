"""The buttons in the settings that put the persons in a file, and read them from one."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from shiboken6 import isValid

from core import people_file
from core.language import many, tr
from core.library import day_title, file_size
from core.problems import explain
from ui.dialogs import ask
from ui.theme import Button


class KeepPeople(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.b_save = Button("export", tr("&Eksporter til fil …"), slot=self.save, kind="plain")
        self.b_load = Button("open", tr("&Importer fra fil …"), slot=self.load, kind="plain")
        self.said = QLabel(wordWrap=True)
        self.said.setProperty("muted", True)
        self.said.hide()
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.b_save)
        row.addWidget(self.b_load)
        row.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addLayout(row)
        lay.addWidget(self.said)

    def _tell(self, text: str, busy: bool = False) -> None:
        self.said.setText(text)
        self.said.show()
        for b in (self.b_save, self.b_load):
            b.setEnabled(not busy)

    def _failed(self, window):
        return lambda exc: self._done(window, str(exc) if type(exc) in (people_file.NotOurs, ValueError) else explain(exc))

    def _done(self, window, text: str) -> None:
        """Below the buttons, or in the window when the settings are closed."""
        self._tell(text) if isValid(self) else window.toast(text)

    def save(self) -> None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        start = Path(folder) / (tr("Personer") + f" {datetime.now():%Y-%m-%d}{people_file.ENDING}")
        name = QFileDialog.getSaveFileName(self, tr("Lagre personene"), str(start), tr("Personer fra ImmiCasa") + f" (*{people_file.ENDING})")[0]
        if not name:
            return
        window, path = self.window_, Path(name)

        def done(people) -> None:
            self._done(window, " ".join((counted(people), tr("Lagret i {path} ({size}).", path=path, size=file_size(path.stat().st_size)))))

        self._tell(tr("Lagrer …"), busy=True)
        window.tasks.run(lambda: people_file.save(window._library(), path, lambda: window.thumbs.stopped), done, self._failed(window))

    def load(self) -> None:
        name = QFileDialog.getOpenFileName(self, tr("Velg filen med personene"), QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
                                           tr("Personer fra ImmiCasa") + f" (*{people_file.ENDING})")[0]
        if not name:
            return
        window = self.window_

        def read(people) -> None:
            if not isValid(self):               # nobody is there to answer
                return
            day = day_title(people.made[:10])
            if not ask(self, tr("Importere personene?"), " ".join((counted(people), tr("Filen er fra {day}.", day=day), tr("Navn og valg som er gjort her fra før, blir stående."))),
                       tr("Importer"), glyph="open"):
                self.said.hide()
                return self._free()
            self._tell(tr("Importerer …"), busy=True)
            window.tasks.run(lambda: people_file.put(window._library(), people), done, self._failed(window))

        def done(told) -> None:
            window.people_came()
            self._done(window, " ".join(filter(None, (
                many(told.placed, "Personene er hentet inn. 1 bilde fikk ansiktene sine.", "Personene er hentet inn. {n} bilder fikk ansiktene sine."),
                many(told.waiting, "1 bilde er ikke i biblioteket ennå, og får dem når det kommer.",
                     "{n} bilder er ikke i biblioteket ennå, og får dem når de kommer.") if told.waiting else ""))))
        self._tell(tr("Leser filen …"), busy=True)
        window.tasks.run(lambda: people_file.load(Path(name)), read, self._failed(window))

    def _free(self) -> None:
        for b in (self.b_save, self.b_load):
            b.setEnabled(True)


def counted(people) -> str:
    named = many(people.named, "1 person med navn", "{n} personer med navn")
    return (tr("{named}, og {hidden}.", named=named, hidden=many(people.hidden, "1 som er skjult", "{n} som er skjult")) if people.hidden else named + ".")
