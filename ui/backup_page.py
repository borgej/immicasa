"""The page in the settings that puts what the user has done in a file, and reads it from one."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from shiboken6 import isValid

from core import backup
from core.language import many, tr
from core.library import day_title, file_size
from core.problems import explain
from ui.dialogs import ask
from ui.theme import Button, Check


class BackupPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.busy = window, False
        self.people = Check(tr("&Personer og ansikter"), checked=True)
        self.people.setToolTip(tr("Navn, skjulte personer, hovedbilder, sammenslåinger og alle ansiktene som er funnet"))
        self.marks = Check(tr("Al&bum, stjerner, etiketter og bildetekster"), checked=True)
        self.marks.setToolTip(tr("Også steder og datoer du har satt"))
        for box in (self.people, self.marks):
            box.toggled.connect(self._free)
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
        lay.addWidget(self.people)
        lay.addWidget(self.marks)
        lay.addSpacing(4)
        lay.addLayout(row)
        lay.addWidget(self.said)

    def _tell(self, text: str, busy: bool = False) -> None:
        self.said.setText(text)
        self.said.show()
        self.busy = busy
        self._free()

    def _failed(self, window):
        return lambda exc: self._done(window, str(exc) if type(exc) in (backup.NotOurs, ValueError) else explain(exc))

    def _done(self, window, text: str) -> None:
        """Below the buttons, or in the window when the settings are closed."""
        self._tell(text) if isValid(self) else window.toast(text)

    def save(self) -> None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        start = Path(folder) / (tr("Sikkerhetskopi") + f" {datetime.now():%Y-%m-%d}{backup.ENDING}")
        name = QFileDialog.getSaveFileName(self, tr("Lagre sikkerhetskopien"), str(start), tr("Sikkerhetskopi fra ImmiCasa") + f" (*{backup.ENDING})")[0]
        if not name:
            return
        window, path, people, marks = self.window_, Path(name), self.people.isChecked(), self.marks.isChecked()

        def done(saved) -> None:
            self._done(window, " ".join((counted(saved), tr("Lagret i {path} ({size}).", path=path, size=file_size(path.stat().st_size)))))

        self._tell(tr("Lagrer …"), busy=True)
        window.tasks.run(lambda: backup.save(window._library(), path, lambda: window.thumbs.stopped, people, marks), done, self._failed(window))

    def load(self) -> None:
        name = QFileDialog.getOpenFileName(self, tr("Velg sikkerhetskopien"), QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
                                           tr("Sikkerhetskopi fra ImmiCasa") + f" (*{backup.ENDING} *{backup.FIRST_ENDING})")[0]
        if not name:
            return
        window = self.window_

        def read(people) -> None:
            if not isValid(self):               # nobody is there to answer
                return
            day = day_title(people.made[:10])
            if not ask(self, tr("Importere sikkerhetskopien?"), " ".join((counted(people), tr("Filen er fra {day}.", day=day), tr("Det du har gjort her fra før, blir stående, og det som mangler, også stjerner, hentes fra filen."))),
                       tr("Importer"), glyph="open"):
                self._tell("")
                return self.said.hide()
            self._tell(tr("Importerer …"), busy=True)
            window.tasks.run(lambda: backup.put(window._library(), people), done, self._failed(window))

        def done(told) -> None:
            window.backup_came()
            self._done(window, " ".join(filter(None, (
                many(told.placed, "Sikkerhetskopien er hentet inn for 1 bilde.", "Sikkerhetskopien er hentet inn for {n} bilder."),
                many(told.waiting, "1 bilde er ikke i biblioteket ennå, og får sitt når det kommer.",
                     "{n} bilder er ikke i biblioteket ennå, og får sitt når de kommer.") if told.waiting else ""))))
        self._tell(tr("Leser filen …"), busy=True)
        window.tasks.run(lambda: backup.load(Path(name)), read, self._failed(window))

    def _free(self, *_) -> None:
        for b in (self.people, self.marks, self.b_load):
            b.setEnabled(not self.busy)
        self.b_save.setEnabled(not self.busy and (self.people.isChecked() or self.marks.isChecked()))


def counted(people) -> str:
    """What is in the file."""
    out = []
    if people.with_people:
        named = many(people.named, "1 person med navn", "{n} personer med navn")
        out.append(tr("{named}, og {hidden}.", named=named, hidden=many(people.hidden, "1 som er skjult", "{n} som er skjult")) if people.hidden else named + ".")
    if people.albums:
        out.append(many(len(people.albums), "1 album.", "{n} album."))
    if people.marked:
        out.append(many(people.marked, "1 bilde med stjerne, etikett, bildetekst eller album.", "{n} bilder med stjerne, etikett, bildetekst eller album."))
    return " ".join(out) or tr("Det er ingenting å ta vare på ennå.")
