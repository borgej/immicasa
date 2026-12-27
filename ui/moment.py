"""Asks when pictures were taken."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import (QAbstractSpinBox, QDateEdit, QHBoxLayout, QLabel, QPushButton, QRadioButton, QTimeEdit, QVBoxLayout)

from core.config import DIALOG_TEXT, FIRST_YEAR
from core.language import many, tr
from ui.glass import Dialog
from ui.theme import signed


def shifted(before: dict[str, str], first: str, to: datetime, same: bool) -> dict[str, str]:
    """The new times. The first picture gets this one, and the others that as well, or they keep their distance to the first.
    What stands behind a time, about its distance from UTC, stays."""
    was = {i: datetime.fromisoformat(m) for i, m in before.items()}
    by = to - was[first].replace(tzinfo=None, microsecond=0)
    exact = "milliseconds" if was[first].tzinfo else "auto"         # the way it was written
    return {i: (to.replace(tzinfo=t.tzinfo) if same else t + by).isoformat(timespec=exact) for i, t in was.items()}


class MomentDialog(Dialog):
    """The answer is in `moment`, `same` and `own` (what the files say counts again)."""

    def __init__(self, parent, now: str, n: int, local: bool, given: bool):
        """now: when the first of the n pictures was taken. given: some have a time the user has given before."""
        super().__init__(parent)
        self.setWindowTitle(tr("Endre dato"))
        self.own = False
        self._now = datetime.fromisoformat(now).replace(tzinfo=None, microsecond=0)
        title = QLabel(tr("Når er bildet tatt?") if n == 1 else tr("Når er bildene tatt?"))
        title.setProperty("title", True)
        self.day = QDateEdit(QDate(self._now.year, self._now.month, self._now.day), minimumDate=QDate(FIRST_YEAR, 1, 1),
                             displayFormat=tr("dd.MM.yyyy"))
        self.time = QTimeEdit(QTime(self._now.hour, self._now.minute, self._now.second), displayFormat="HH:mm:ss")
        row = QHBoxLayout()
        row.setSpacing(12)
        for box, name in ((self.day, tr("&Dato")), (self.time, tr("&Klokkeslett"))):
            box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)      # the arrow keys and the wheel do it
            box.setAccessibleName(name.replace("&", ""))
            label = QLabel(name)
            label.setBuddy(box)
            col = QVBoxLayout()
            col.addWidget(label)
            col.addWidget(box)
            row.addLayout(col, 1)
        self.shift = QRadioButton(tr("&Flytt alle like mye"), checked=True)
        self.alike = QRadioButton(tr("&Gi alle det samme tidspunktet"))
        apart = tr("Tidspunktet gjelder det eldste bildet, og de andre beholder avstanden til det. Bruk dette når kameraklokken gikk feil.")
        hint = QLabel(apart, wordWrap=True)
        self.shift.toggled.connect(lambda on: hint.setText(apart if on else tr("Bruk dette for skannede bilder fra samme dag.")))
        note = QLabel(tr("Datoen lagres i ImmiCasa. Filene endres ikke.") if local else
                      tr("Datoen lagres i Immich. Originalfilene endres ikke."), wordWrap=True)
        for label in (hint, note):
            label.setProperty("muted", True)
            label.setFixedWidth(DIALOG_TEXT)
        hint.setMinimumHeight(hint.heightForWidth(DIALOG_TEXT))         # the window stays as it is when the words change
        self.b_own = signed(QPushButton(many(n, "Bruk datoen i &filen", "Bruk datoene i f&ilene")), "file")
        self.b_own.clicked.connect(self._as_the_files)
        self.b_own.setVisible(given)
        ok, cancel = QPushButton(tr("&Endre"), default=True), signed(QPushButton(tr("&Avbryt")), "close")
        ok.setProperty("kind", "primary")
        signed(ok, "check")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.b_own)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        lay.addWidget(title)
        lay.addLayout(row)
        for w in (self.shift, self.alike, hint):
            w.setVisible(n > 1)
            if n > 1:
                lay.addWidget(w)
            else:
                w.setParent(self)
        lay.addWidget(note)
        lay.addLayout(buttons)
        self.day.setFocus()
        self.day.setSelectedSection(self.day.sectionAt(0))

    def _as_the_files(self) -> None:
        self.own = True
        self.accept()

    @property
    def same(self) -> bool:
        return self.alike.isChecked()

    @property
    def moment(self) -> datetime:
        d, t = self.day.date(), self.time.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second())

    @property
    def changed(self) -> bool:
        return self.own or self.same or self.moment != self._now
