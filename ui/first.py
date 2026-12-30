"""The question at the first start: what is to be found in the pictures. Nothing is fetched until the user has said yes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout

from core import parts
from core.config import DIALOG_MARGINS, FIRST_WIDTH
from core.language import tr
from core.library import file_size
from ui.dialogs import buttons
from ui.glass import Dialog
from ui.theme import Toggle, signed

FACES, CONTENT, TEXT = "faces", "content", "text"


class FirstDialog(Dialog):
    """works: what each part is done by, by its name. The answer is in `chosen`."""

    def __init__(self, parent, works: dict):
        super().__init__(parent)
        self.setWindowTitle(tr("Velkommen til ImmiCasa"))
        self.setFixedWidth(FIRST_WIDTH)
        self._sizes = {name: 0 if work.ready else parts.size(parts.missing(work.folder, work.wanted)) for name, work in works.items()}
        title = QLabel(tr("Hva vil du kunne søke etter?"))
        title.setProperty("title", True)
        note = QLabel(tr("Velg det du vil ha. Alt skjer på denne PC-en, og bildene sendes ikke til noen."), wordWrap=True)
        note.setProperty("muted", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(note)
        lay.addSpacing(8)
        self.toggles: dict[str, Toggle] = {}
        rows = QGridLayout()
        rows.setHorizontalSpacing(16)
        rows.setVerticalSpacing(0)
        rows.setColumnMinimumWidth(0, Toggle.WIDE + 14 - rows.horizontalSpacing())      # the words begin below the name
        rows.setColumnStretch(1, 1)
        for name, said, words in (
                (FACES, tr("&Personer"), tr("Samler ansikter som ligner. Du gir dem navn, og de kjennes igjen i nye bilder.")),
                (CONTENT, tr("&Innhold i bildene"), tr("Søk etter for eksempel strand, fjell eller barn som bader.")),
                (TEXT, tr("&Tekst i bildene"), tr("Søk etter det som står på skilt, kvitteringer, brev og annet."))):
            if name not in works:
                continue
            on = self.toggles[name] = Toggle(said)
            on.setAccessibleDescription(words)
            on.toggled.connect(self._count)
            size, more = QLabel(file_size(self._sizes[name]) if self._sizes[name] else tr("Er lastet ned")), QLabel(words, wordWrap=True)
            for w in (size, more):
                w.setProperty("muted", True)
            at = rows.rowCount()
            rows.addWidget(on, at, 0, 1, 2)
            rows.addWidget(size, at, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rows.addWidget(more, at + 1, 1)
            rows.setRowMinimumHeight(at + 2, 14)
        lay.addLayout(rows)
        source = tr("Modeller hentes fra huggingface.co og biblioteker fra pypi.org.")
        if FACES in works:
            source += " " + tr("Modellen for ansikter, InsightFace, er gitt fri bare til ikke-kommersiell forskning.")
        last = QLabel(tr("Arbeidet går i bakgrunnen, én ting om gangen, og tar en stund første gang. Alt kan slås av, på og fjernes i innstillingene.") + "\n\n" + source,
                      wordWrap=True)
        last.setProperty("muted", True)
        lay.addWidget(last)
        lay.addSpacing(10)
        self.ok, row = buttons(self, tr("&Last ned og start"), "download")
        self.no = row.itemAt(row.count() - 2).widget()
        self.no.setText(tr("I&kke nå"))
        lay.addLayout(row)
        self._count()

    @property
    def chosen(self) -> list[str]:
        return [name for name, on in self.toggles.items() if on.isChecked()]

    def _count(self) -> None:
        size = sum(self._sizes[name] for name in self.chosen)
        self.ok.setEnabled(bool(self.chosen))
        self.ok.setText(tr("&Last ned {size} og start", size=file_size(size)) if size else tr("&Last ned og start") if not self.chosen else tr("&Start"))
        signed(self.ok, "play" if self.chosen and not size else "download")
