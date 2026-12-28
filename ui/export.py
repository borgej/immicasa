"""What the copies of an export are to be: the kind of file, how large, and how much they may take up."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core import config
from core.language import many, number, tr
from core.library import Asset, file_size
from ui import convert
from ui.batch import high, spread
from ui.chosen import in_words
from ui.convert import Shape
from ui.dialogs import buttons
from ui.glass import Dialog
from ui.theme import Check, Choice, Slider

KINDS = (("", tr("Som originalen"), "file"), (convert.JPEG, "JPEG", "photos"), (convert.PNG, "PNG", "photos"), (convert.WEBP, "WebP", "photos"),
         (convert.TIFF, "TIFF", "photos"))


def _nearest(choice: Choice, value) -> None:
    choice.setCurrentIndex(max(0, choice.findData(value)))


class ExportDialog(Dialog):
    """The answer is in `shape`."""

    def __init__(self, parent, client, tasks, assets: list[Asset], last: Shape = Shape()):
        super().__init__(parent)
        self.client, self.tasks, self.shape = client, tasks, last
        self.pictures = [a for a in assets if a.is_image]
        self._count, self._videos = len(self.pictures), len(assets) - len(self.pictures)
        what = in_words(self._count, self._videos)
        self.setWindowTitle(tr("Eksporter {what}", what=what))
        title = QLabel(tr("Eksporter {what}", what=what))
        title.setProperty("title", True)
        self.kind, self.side, self.most = Choice(), Choice(), Choice()
        for kind, label, _glyph in KINDS:
            self.kind.addItem(label, kind)
        self.kind.set_glyphs(*(glyph for _k, _l, glyph in KINDS))
        self.side.addItem(tr("Full størrelse"), 0)
        for side in config.EXPORT_SIDES:
            self.side.addItem(tr("Høyst {n} piksler på lengste side", n=number(side)), side)
        self.side.set_glyphs(*["whole"] * self.side.count())
        self.most.addItem(tr("Ingen grense"), 0)
        for size in config.EXPORT_LIMITS:
            self.most.addItem(tr("Under {size}", size=file_size(size)), size)
        self.most.set_glyphs(*["file"] * self.most.count())
        self.quality = Slider(Qt.Orientation.Horizontal, minimum=config.EXPORT_LEAST, maximum=100, value=last.quality)
        self.percent = QLabel("")
        self.percent.setProperty("muted", True)
        self.percent.setFixedWidth(28)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._told = last.told                  # the choice, also while a kind that cannot have it is shown
        self.told = Check(tr("&Ta med kameradata og sted"), checked=last.told)
        self.told.setToolTip(tr("Datoen, kameraet, stedet, bildeteksten og etikettene som står i filen"))
        for choice, value in ((self.kind, last.kind), (self.side, last.side), (self.most, last.most)):
            _nearest(choice, value)
        self.weight = QLabel("")
        self.note = QLabel("", wordWrap=True)
        self.note.setProperty("muted", True)
        self.note.setMinimumHeight(high(3))     # so that nothing jumps
        self.note.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.ok, row = buttons(self, tr("&Velg mappe …"), "folder")

        form = QGridLayout()
        form.setHorizontalSpacing(0)
        form.setColumnMinimumWidth(0, config.EXPORT_WORDS)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)
        much = QHBoxLayout()
        much.addWidget(self.quality, 1)
        much.addWidget(self.percent)
        for n, (label, part, buddy) in enumerate(((tr("&Filtype"), self.kind, self.kind), (tr("&Størrelse"), self.side, self.side),
                                                  (tr("&Hver fil"), self.most, self.most), (tr("&Kvalitet"), much, self.quality))):
            words = QLabel(label)
            words.setBuddy(buddy)
            buddy.setAccessibleName(label.replace("&", ""))
            form.addWidget(words, n, 0)
            form.addWidget(part, n, 1) if isinstance(part, QWidget) else form.addLayout(part, n, 1)
        form.addWidget(self.told, 4, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*config.DIALOG_MARGINS)
        lay.setSpacing(16)
        for part in (title, form, self.weight, self.note, row):
            lay.addWidget(part) if isinstance(part, QWidget) else lay.addLayout(part)
        self.setFixedWidth(config.EXPORT_WIDTH)

        self._samples: dict[str, tuple | None] = {}     # the pictures themselves, which take the longest to fetch
        self._turn, self._gone, self._weighing = 0, [], False
        gone = self._gone
        self.destroyed.connect(lambda: gone.append(True))
        self._due = QTimer(self, singleShot=True, interval=config.EXPORT_WAIT_MS)
        self._due.timeout.connect(self._weigh)
        for choice in (self.kind, self.side, self.most):
            choice.currentIndexChanged.connect(self._changed)
        self.quality.valueChanged.connect(self._changed)
        self.told.clicked.connect(self._choose_told)
        self._changed()

    def _show_told(self, can: bool) -> None:
        self.told.setChecked(can and self._told)

    def _choose_told(self, on: bool) -> None:
        self._told = on
        self._changed()

    def done(self, result: int) -> None:
        self._turn += 1                         # nobody needs the sizes now, and the export wants the threads
        self._due.stop()
        super().done(result)

    def _changed(self) -> None:
        kind = self.kind.currentData()
        lossy, limit = kind in convert.LOSSY, self.most.currentData()
        self.shape = Shape(kind, self.side.currentData(), self.quality.value(), limit, self._told)
        for w, on in ((self.side, bool(kind)), (self.most, lossy), (self.quality, lossy and not limit), (self.told, kind in (convert.JPEG, convert.PNG))):
            w.setEnabled(on)
        self._show_told(kind not in (convert.WEBP, convert.TIFF))
        self.percent.setText(str(self.quality.value()) if lossy and not limit else "")
        if not kind:
            text = many(self._count + self._videos, "Filen kopieres som den er.", "Filene kopieres som de er.")
        else:
            text = tr("Kvaliteten blir så god som plassen tillater. Er ikke det nok, blir bildet mindre.") + " " if lossy and limit else ""
            if kind in (convert.WEBP, convert.TIFF):
                text += tr("Kameradata og sted følger ikke med i denne filtypen.")
            elif self.shape.told:
                text += tr("Kameradata følger bare med fra andre {kind}-filer.", kind="PNG" if kind == convert.PNG else "JPEG")
            if not self.shape.told or kind in (convert.WEBP, convert.TIFF) or self._videos:
                text += " " + tr("Videoer og animasjoner kopieres som de er, med alt som står i dem.")
        self.note.setText(text.strip())
        self._turn += 1
        self.weight.setText(tr("Regner ut størrelsen …") if kind and self._count else " ")
        if kind and self._count:
            self._due.start()
        else:
            self._due.stop()

    def _weigh(self) -> None:
        """Makes a few of them, to see how much they take up. One round at a time: a new one waits until the old has let go."""
        if self._weighing:
            return
        self._weighing = True
        turn, shape, kept, client, gone = self._turn, self.shape, self._samples, self.client, self._gone
        stopped = lambda: bool(gone) or turn != self._turn
        chosen = [a.id for a in spread(self.pictures, config.EXPORT_SAMPLES)]

        def work():
            sizes = []
            for ident in chosen:
                if stopped():
                    return None
                if ident not in kept:
                    kept[ident] = convert.picture(client, client.asset(ident))
                if kept[ident]:
                    try:
                        sizes.append(len(convert.encoded(kept[ident][0], shape, kept[ident][1], stopped)))
                    except InterruptedError:
                        return None
            return sizes

        def again() -> bool:
            """Whether this is still what is wanted. If not, the new choice is next."""
            if gone:
                return False
            self._weighing = False
            if turn != self._turn and self.shape.kind and not self.result():
                self._due.start()
            return turn == self._turn

        def done(sizes) -> None:
            if not again() or sizes is None:
                return
            if not sizes:
                return self.weight.setText(" ")
            each = sum(sizes) / len(sizes)
            self.weight.setText(tr("Filen blir {size}", size=file_size(each)) if self._count == 1 else
                              tr("Omtrent {size} for hvert bilde, og {all} i alt", size=file_size(each), all=file_size(each * self._count)))

        def failed(_exc) -> None:
            if again():
                self.weight.setText(tr("Størrelsen kan ikke regnes ut."))
        self.tasks.run(work, done, failed, quiet=True)
