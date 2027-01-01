"""All the Exif in a picture, to be seen, and changed where that can be done."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from core import tags
from core.config import DIALOG_MARGINS, EXIF_NAMES, EXIF_ROW, EXIF_WINDOW
from core.language import many, tr
from core.problems import explain
from ui.dialogs import buttons
from ui.glass import Dialog
from ui.tasks import Tasks
from ui.theme import Check, theme, signed

TAG = Qt.ItemDataRole.UserRole
PARTS = ((tags.MAIN, tr("Bildet")), (tags.CAMERA, tr("Kamera og opptak")), (tags.PLACE, tr("Sted (GPS)")))


class Values(QTreeWidget):
    """The names stay as they are: only what stands beside them is edited."""

    def edit(self, index, trigger, event) -> bool:
        return super().edit(index.siblingAtColumn(1) if index.isValid() else index, trigger, event)

    def keyPressEvent(self, e) -> None:
        item = self.currentItem()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and item and item.flags() & Qt.ItemFlag.ItemIsEditable:
            return self.editItem(item, 1)
        super().keyPressEvent(e)


class ExifDialog(Dialog):
    """`wanted` has the changes: (part, number) → words, or None for a tag to be taken away."""

    def __init__(self, parent, tasks: Tasks, load, name: str, why_not: str):
        """load: gives the file, on another thread. why_not: why nothing can be changed, if so."""
        super().__init__(parent)
        self.setWindowTitle(tr("EXIF-data"))
        room = self.screen().availableGeometry()
        self.resize(min(EXIF_WINDOW[0], room.width() - 40), min(EXIF_WINDOW[1], room.height() - 60))
        self.wanted: dict[tuple[int, int], str | None] = {}
        self._why_not, self._gone, self._filling = why_not, False, False
        self._there: list[tags.Tag] = []
        self.finished.connect(self._over)
        title = QLabel(name)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setProperty("title", True)
        self.filter = QLineEdit(placeholderText=tr("Søk i navn og verdier"), clearButtonEnabled=True)
        self.filter.textChanged.connect(self._sift)
        self.empty = Check(tr("Vis også &tomme felt"))
        self.empty.toggled.connect(lambda _on: self._fill())
        self.empty.setVisible(not why_not)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self.filter, 1)
        top.addWidget(self.empty)
        self.list = Values(columnCount=2)
        self.list.setHeaderHidden(True)
        self.list.setProperty("framed", True)
        self.list.setAccessibleName(tr("EXIF-data"))
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        # The editor is a QLineEdit inside the tree. The rule for all of them in the app gives a see-through
        # background and 34 pixels, so the old value shows through and the editor spills over the row.
        self.restyle()
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.list.setColumnWidth(0, EXIF_NAMES)
        self.list.itemChanged.connect(self._edited)
        self.said = QLabel(tr("Leser filen …"), wordWrap=True)
        self.said.setProperty("muted", True)
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.problem.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        lay.addWidget(title)
        lay.addLayout(top)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.said)
        lay.addWidget(self.problem)
        if why_not:
            row = QHBoxLayout()
            row.addStretch()
            shut = signed(QPushButton(tr("&Lukk"), default=True), "close")
            shut.clicked.connect(self.reject)
            row.addWidget(shut)
        else:
            self.ok, row = buttons(self, tr("&Lagre"))
            self.ok.setEnabled(False)
        lay.addLayout(row)
        tasks.run(lambda: tags.every(load()), self._read, self._failed, quiet=True)
        self.filter.setFocus()

    def _over(self) -> None:
        self._gone = True

    def restyle(self) -> None:
        """The editor keeps its own colours, so it follows the theme when the system theme flips."""
        t = theme()
        self.list.setStyleSheet(
            f"QLineEdit {{ background: {t.canvas.name()}; border: 1px solid {t.edge.name()}; border-radius: 6px; padding: 0 4px; min-height: 0;"
            f" selection-background-color: {t.accent.name()}; selection-color: {t.on_accent.name()}; }}"
            f" QLineEdit:focus {{ border: 2px solid {t.accent.name()}; padding: 0 3px; min-height: 0; }}")

    def _failed(self, exc: Exception) -> None:
        if not self._gone:
            self.said.setText(tr("Kunne ikke lese filen: {why}", why=explain(exc)))

    def _read(self, found: list[tags.Tag]) -> None:
        if self._gone:
            return
        self._there = found
        if not found and not self._why_not:
            self.empty.setChecked(True)         # there is something to fill in
        self._fill()
        self._tell()

    def _tell(self) -> None:
        said = self._why_not or tr("Dobbeltklikk en verdi for å endre den. Tøm feltet for å fjerne den. Originalen tas vare på når du lagrer.")
        self.said.setText(said if self._there else tr("Bildet har ingen EXIF-data.") + " " + said)

    def _fill(self) -> None:
        self._filling = True
        self.list.clear()
        t = theme()
        shown = self._there + (tags.missing(self._there) if self.empty.isChecked() else [x for x in tags.missing(self._there) if x.key in self.wanted])
        for part, title in PARTS:
            mine = [x for x in shown if x.part == part]
            if not mine:
                continue
            head = QTreeWidgetItem(self.list, [title])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setFirstColumnSpanned(True)
            strong = head.font(0)
            strong.setBold(True)
            head.setFont(0, strong)
            for x in mine:
                row = QTreeWidgetItem(head, [x.name, self._now(x)])
                row.setData(0, TAG, x)
                row.setSizeHint(0, QSize(0, EXIF_ROW))
                row.setToolTip(1, self._now(x))
                if x.fixed:
                    row.setForeground(1, t.muted)
                    row.setToolTip(1, tr("Endres med etikettene.") if x.number == tags.KEYWORDS else tr("Kan bare ses, ikke endres."))
                elif not self._why_not:
                    row.setFlags(row.flags() | Qt.ItemFlag.ItemIsEditable)
                self._mark(row, x)
            head.setExpanded(True)
        self._filling = False
        self._sift()

    def _now(self, x: tags.Tag) -> str:
        return (self.wanted[x.key] or "") if x.key in self.wanted else x.text

    def _mark(self, row: QTreeWidgetItem, x: tags.Tag) -> None:
        strong = row.font(1)
        strong.setBold(x.key in self.wanted)
        for column in (0, 1):
            row.setFont(column, strong)

    def _sift(self) -> None:
        word = self.filter.text().strip().casefold()
        for i in range(self.list.topLevelItemCount()):
            head, some = self.list.topLevelItem(i), False
            for n in range(head.childCount()):
                row = head.child(n)
                fits = word in row.text(0).casefold() or word in row.text(1).casefold()
                row.setHidden(not fits)
                some = some or fits
            head.setHidden(not some)

    def _edited(self, row: QTreeWidgetItem, column: int) -> None:
        x = row.data(0, TAG)
        if self._filling or column != 1 or x is None:
            return
        text, problem = row.text(1).strip(), ""
        if text == x.text:
            self.wanted.pop(x.key, None)
        elif not text:
            self.wanted[x.key] = None
        else:
            try:
                tags.check(x, text)
                self.wanted[x.key] = text
            except ValueError as exc:
                problem = f"{x.name}: {exc}"
        self._filling = True
        row.setText(1, self._now(x))
        row.setToolTip(1, self._now(x))
        self._mark(row, x)
        self._filling = False
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.ok.setEnabled(bool(self.wanted))
        self.ok.setText(many(len(self.wanted), "&Lagre 1 endring", "&Lagre {n} endringer") if self.wanted else tr("&Lagre"))
