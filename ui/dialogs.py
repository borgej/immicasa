"""Questions to the user."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QComboBox, QCompleter, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout)

from core.language import many, tr
from core.api import TO_CHANGE, TO_SEE
from core.config import DIALOG_MARGINS, FACE, LABELS_SHOWN, SETUP_NAME, SETUPS_KEPT
from core.labels import rank, settle
from core.library import pictures
from core.people import key, tidy
from ui.glass import Dialog, Message
from ui.glide import Glide
from ui.theme import CAPTION, Choice, font, icon, paint_icon, px, round_pixmap, theme, signed

PERSON = Qt.ItemDataRole.UserRole
LIKE = PERSON + 1
AWAY = PERSON + 2                             # only known from Immich, in no picture here
GAP = 6                         # between a picture and the words after it in a list


def _beside_faces(glyph: str) -> QIcon:
    """As wide as the faces, so that all names begin at the same place."""
    pm = QPixmap((FACE + GAP) * 2, FACE * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_icon(p, glyph, QRectF((FACE - 20) / 2, (FACE - 20) / 2, 20, 20), theme().text)
    p.end()
    return QIcon(pm)


def ask(parent, title: str, text: str, action: str, other: str = "", glyph: str = "check") -> bool:
    """A question whose buttons say what they do. The letter of the first one is never that of the other, which is «Avbryt»
    unless something else is given, with its letter marked."""
    box = Message(QMessageBox.Icon.NoIcon, title, f"<b>{title}</b>", parent=parent)
    box.setInformativeText(text)
    no = other or tr("&Avbryt")
    taken = no[no.index("&") + 1].casefold()
    letter = next(i for i, x in enumerate(action) if x.isalpha() and x.casefold() != taken)
    yes = box.addButton(f"{action[:letter]}&{action[letter:]}", QMessageBox.ButtonRole.AcceptRole)
    yes.setProperty("kind", "primary")
    signed(yes, glyph)
    box.setDefaultButton(signed(box.addButton(no, QMessageBox.ButtonRole.RejectRole), "close"))
    box.exec()
    box.deleteLater()
    return box.clickedButton() is yes


def ask_save(parent, title: str, text: str, over: bool = True, discard: bool = True):
    """Save is on the picture itself, and SaveAll a copy. over: it can be saved on the picture. discard: there is something to discard."""
    B = QMessageBox.StandardButton
    box = Message(QMessageBox.Icon.Question, title, text, B.SaveAll | B.Cancel | (B.Discard if discard else B.NoButton) | (B.Save if over else B.NoButton), parent=parent)
    if over:
        box.setDefaultButton(B.Save)
        box.button(B.Save).setProperty("kind", "primary")
    for which, words, glyph in ((B.Save, tr("&Lagre"), "save"), (B.SaveAll, tr("Lagre &som kopi"), "save_copy"), (B.Discard, tr("&Forkast"), "trash"),
                                (B.Cancel, tr("&Avbryt"), "close")):
        if b := box.button(which):
            b.setText(words)
            signed(b, glyph)
    answer = box.exec()
    box.deleteLater()
    return answer


class RightsDialog(Dialog):
    """What the API key must be allowed to, with the names Immich shows."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Rettigheter for API-nøkkelen"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        title = QLabel(tr("Rettigheter for API-nøkkelen"))
        title.setProperty("title", True)
        note = QLabel(tr("Du velger dem når du lager nøkkelen i Immich, under Kontoinnstillinger, API-nøkler. Det enkleste er å velge alle. "
                         "Vil du gi så få som mulig, er det disse appen bruker."), wordWrap=True)
        note.setProperty("muted", True)
        lay.addWidget(title)
        lay.addWidget(note)
        groups = QHBoxLayout()
        groups.setSpacing(36)
        for head, text, names in ((tr("For å se bildene"), tr("Trengs alltid."), TO_SEE),
                                  (tr("For å endre noe i Immich"), tr("Trengs for å laste opp, redigere og ordne.\nasset.upload trengs også for «Finnes det i Immich?»."), TO_CHANGE)):
            name, more, half = QLabel(head), QLabel(text), (len(names) + 1) // 2
            name.setProperty("heading", True)
            more.setProperty("muted", True)
            both, lists = QVBoxLayout(), QHBoxLayout()
            both.setSpacing(4)
            lists.setSpacing(20)
            for some in (names[:half], names[half:]):
                shown = QLabel("\n".join(some))
                shown.setAccessibleName(head)
                shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
                lists.addWidget(shown, 0, Qt.AlignmentFlag.AlignTop)
            both.addWidget(name)
            both.addWidget(more)
            both.addSpacing(6)
            both.addLayout(lists)
            both.addStretch()
            groups.addLayout(both)
        groups.addStretch()
        lay.addSpacing(4)
        lay.addLayout(groups)
        lay.addSpacing(6)
        close = signed(QPushButton(tr("&Lukk"), default=True), "close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        close.setFocus()


def show_rights(parent) -> None:
    dialog = RightsDialog(parent)
    dialog.exec()
    dialog.deleteLater()


SHORTCUTS = (                                        # what the keys do, where they mean something. F1 shows this.
    (tr("Hele vinduet"), (
        ("F1", tr("Denne hjelpen")),
        ("F5", tr("Oppfrisk, og let etter nye bilder på PC-en")),
        ("Ctrl+F", tr("Søkeruten")),
        ("Ctrl+M", tr("Importer filer")),
        ("Ctrl+Shift+M", tr("Importer mappe")),
        ("Ctrl+V", tr("Lim inn filer fra Utforsker")),
        ("Ctrl+Shift+S", tr("Eksporter")),
        ("Ctrl+P", tr("Skriv ut")),
        ("Ctrl+4", tr("Lysbildefremvisning")),
        ("Ctrl+Shift+F", tr("Finn bilder etter farge")),
        ("Ctrl+,", tr("Innstillinger")),
        (tr("Alt+bokstav"), tr("Knappen med den bokstaven")),
    )),
    (tr("I biblioteket"), (
        (tr("Piltaster"), tr("Forrige og neste bilde")),
        ("Enter", tr("Åpne bildet")),
        ("Esc", tr("Tilbake")),
        ("Ctrl+A", tr("Velg alle bildene, eller ingen")),
        ("Ctrl+H", tr("Hold utvalget")),
        ("Ctrl+D", tr("Fjern alle valg")),
        (tr("Mellomrom"), tr("Stjern det valgte")),
        ("Ctrl+E", tr("Rediger alle de valgte")),
        ("F2", tr("Gi filene nytt navn")),
        ("Ctrl+C", tr("Kopier")),
        ("T", tr("Etiketter")),
        ("Ctrl+R / Ctrl+Shift+R", tr("Roter de valgte")),
        ("Delete", tr("Papirkurv")),
    )),
    (tr("Når du ser et bilde"), (
        (tr("Piltaster"), tr("Forrige og neste bilde")),
        (tr("Mellomrom"), tr("Neste bilde, eller pause i en video")),
        (tr("Shift+Mellomrom"), tr("Stjern")),
        ("E", tr("Rediger, eller ferdig")),
        ("I", tr("Panelet om bildet")),
        ("F11", tr("Fullskjerm")),
        (tr("Ctrl+hjul"), tr("Zoom")),
        (tr("M, pil opp / ned"), tr("Lyd av og på, og lydstyrke")),
        ("Ctrl+C", tr("Kopier bildet")),
        ("Ctrl+Shift+C", tr("Kopier redigeringen")),
        ("Ctrl+Z / Ctrl+Y", tr("Angre / gjør om")),
        ("F2", tr("Gi filen nytt navn")),
        ("Delete", tr("Papirkurv")),
        ("Esc", tr("Tilbake")),
    )),
)


class ShortcutsDialog(Dialog):
    """Which key does what, in the three places where keys have their own meaning."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Snarveier"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        title = QLabel(tr("Snarveier"))
        title.setProperty("title", True)
        note = QLabel(tr("Trykk Esc for å lukke."), wordWrap=True)
        note.setProperty("muted", True)
        lay.addWidget(title)
        lay.addWidget(note)
        groups = QHBoxLayout()
        groups.setSpacing(28)
        for head, rows in SHORTCUTS:
            box, grid = QVBoxLayout(), QGridLayout()
            box.setSpacing(8)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(5)
            grid.setColumnMinimumWidth(0, 132)
            name = QLabel(head)
            name.setProperty("heading", True)
            box.addWidget(name)
            for r, (keys, what) in enumerate(rows):
                key = QLabel(keys)
                key.setProperty("heading", True)
                key.setTextFormat(Qt.TextFormat.PlainText)
                what_label = QLabel(what)
                what_label.setProperty("muted", True)
                grid.addWidget(key, r, 0)
                grid.addWidget(what_label, r, 1)
            box.addLayout(grid)
            box.addStretch()
            groups.addLayout(box)
        groups.addStretch()
        lay.addSpacing(4)
        lay.addLayout(groups)
        lay.addSpacing(6)
        close = signed(QPushButton(tr("&Lukk"), default=True), "close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        close.setFocus()


def show_keys(parent) -> None:
    dialog = ShortcutsDialog(parent)
    dialog.exec()
    dialog.deleteLater()


def buttons(dialog: Dialog, ok: str, glyph: str = "save", cancel_auto: bool = True) -> tuple[QPushButton, QHBoxLayout]:
    yes, no, row = QPushButton(ok, autoDefault=False), QPushButton(tr("&Avbryt")), QHBoxLayout()    # Enter on "Avbryt" cancels
    if not cancel_auto:
        no.setAutoDefault(False)
        no.setDefault(False)
    yes.setProperty("kind", "primary")
    signed(yes, glyph)
    signed(no, "close")
    yes.setDefault(True)
    yes.clicked.connect(dialog.accept)
    no.clicked.connect(dialog.reject)
    row.setSpacing(8)
    row.addStretch()
    row.addWidget(no)
    row.addWidget(yes)
    return yes, row


class _Enter(QObject):
    """Enter answers the question with what is written, also while names that begin the same way are shown below it."""

    def __init__(self, box: QComboBox, ok: QPushButton):
        super().__init__(box)
        self._ok, self._names = ok, box.completer()
        self._names.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)    # never fills in a name by itself
        popup, look = self._names.popup(), theme()
        popup.setItemDelegate(QStyledItemDelegate(popup))       # Qt's own does not follow the style sheet
        popup.setStyleSheet(f"QListView {{ background: {look.panel.name()}; border: 1px solid {look.edge.name()}; outline: none; font-size: {px(14)}px; }}"
                            f"QListView::item {{ color: {look.text.name()}; padding: 7px 10px; border-radius: 4px; }}"
                            f"QListView::item:hover, QListView::item:selected {{ background: {look.hover.name()}; }}")
        for w in (box.lineEdit(), self._names.popup()):
            w.installEventFilter(self)

    def eventFilter(self, w, e) -> bool:
        if e.type() != QEvent.Type.KeyPress or e.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return False
        names = self._names.popup()
        if w is names and names.currentIndex().isValid():
            return False                        # Qt puts that name in the field
        names.hide()
        self._ok.click()
        return True


def pick(parent, title: str, note: str, items: list[str]) -> tuple[str, bool]:
    """One from a list, or something new. The title is also what the button does."""
    dialog, box, head, text = Dialog(parent), Choice(), QLabel(title), QLabel(note, wordWrap=True)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(400)
    head.setProperty("title", True)
    text.setProperty("muted", True)
    box.setEditable(True)
    box.setInsertPolicy(Choice.InsertPolicy.NoInsert)
    box.addItems(items)
    box.setAccessibleName(title)
    box.setAccessibleDescription(note)
    box.lineEdit().selectAll()
    ok, row = buttons(dialog, title)
    _Enter(box, ok)
    box.editTextChanged.connect(lambda t: ok.setEnabled(bool(t.strip())))
    ok.setEnabled(bool(box.currentText().strip()))
    lay = QVBoxLayout(dialog)
    lay.setContentsMargins(*DIALOG_MARGINS)
    lay.setSpacing(12)
    for w in (head, text, box):
        lay.addWidget(w)
    lay.addSpacing(8)
    lay.addLayout(row)
    box.setFocus()
    chosen = dialog.exec()
    dialog.deleteLater()
    return box.currentText(), bool(chosen)


class _Likes(QStyledItemDelegate):
    """A word at the right of those the face looks like, and of those who are only in Immich."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        word = index.data(LIKE) or index.data(AWAY)
        if word:                                # a long name ends before it
            room = option.rect.width() - FACE - GAP - QFontMetrics(font(CAPTION)).horizontalAdvance(word) - 48
            option.text = QFontMetrics(option.font).elidedText(option.text, Qt.TextElideMode.ElideRight, max(40, room))

    def paint(self, p, option, index) -> None:
        super().paint(p, option, index)
        word = index.data(LIKE) or index.data(AWAY)
        if word:
            p.save()
            p.setFont(font(CAPTION))
            chosen, t = option.state & QStyle.StateFlag.State_Selected, theme()
            p.setPen(QColor(t.on_accent) if chosen else t.accent if index.data(LIKE) else t.muted)
            p.drawText(option.rect.adjusted(0, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, word)
            p.restore()


class PersonDialog(Dialog):
    """Pick someone, or type a new name. The answer is in `choice`: (person id or None, name)."""

    def __init__(self, parent, people: list[dict], thumbs):
        super().__init__(parent)
        self.thumbs = thumbs
        self.choice: tuple[str | None, str] | None = None
        self.setWindowTitle(tr("Hvem er dette?"))
        self.resize(380, 520)
        self.name = QLineEdit(placeholderText=tr("Søk, eller skriv et nytt navn"), clearButtonEnabled=True)
        self.name.setAccessibleName(tr("Navn"))
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Personer"))
        Glide(self.list)
        self.list.setIconSize(QSize(FACE + GAP, FACE))
        self.list.setItemDelegate(_Likes(self.list))
        away = [p.get("immich") and not p.get("count") for p in people]
        here = font()
        here.setBold(True)
        for p, only_there in zip(people, away):
            item = QListWidgetItem(p["name"], self.list)
            item.setData(PERSON, p["id"])
            if only_there:
                item.setData(AWAY, "Immich")
                item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{p['name']}, Immich")
            elif any(away):                     # nothing to tell apart when all are from the same place
                item.setFont(here)
        self.new = QListWidgetItem("", self.list)       # last: those who exist come first
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(QSize(0, FACE + 12))
        self.ok = QPushButton(tr("&Velg"), default=True)
        self.ok.setProperty("kind", "primary")
        signed(self.ok, "check")
        self.ok.clicked.connect(self._accept)
        cancel = signed(QPushButton(tr("&Avbryt")), "close")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        title = QLabel(tr("Hvem er dette?"))
        title.setProperty("title", True)
        for w in (title, self.name, self.list):
            lay.addWidget(w)
        lay.addLayout(row)
        self.name.textChanged.connect(self._filter)
        self.list.currentItemChanged.connect(lambda *_: self._choice_changed())
        self.list.itemDoubleClicked.connect(lambda _i: self._accept())
        thumbs.ready.connect(self._face_ready)
        thumbs.want([("person-" + p["id"], "person", p["id"]) for p in people], replace=False)
        self._items = {"person-" + p["id"]: self.list.item(i) for i, p in enumerate(people)}
        self.restyle()
        self._filter()

    def suggest(self, near: list[tuple[str, bool]]) -> None:
        """Everyone, those the face looks most like first, as (name, whether it may well be them). Those whose face is not known come after,
        as before. Nobody is chosen until the user does it."""
        rows, found = {}, []
        for n in range(self.list.count() - 1):
            rows.setdefault(key(self.list.item(n).text()), self.list.item(n))     # of two with the same name: the one with most pictures
        for name, likely in near:
            item = rows.get(key(name))
            if item in found:
                continue
            if item is None and likely:         # known from the pictures on the PC, and new here
                item = QListWidgetItem(_beside_faces("people"), name)
                item.setSizeHint(QSize(0, FACE + 12))
                rows[key(name)] = item
            if item is not None:
                item.setData(LIKE, tr("Ligner") if likely else None)
                found.append(item)
        chosen, typed = self.list.currentItem(), tidy(self.name.text())
        if self.list.verticalScrollBar().value() or chosen and not typed:
            return                              # the user was quicker: nothing moves away under the mouse
        self.list.blockSignals(True)
        for place, item in enumerate(found):
            if (row := self.list.row(item)) >= 0:
                self.list.takeItem(row)
            self.list.insertItem(place, item)
        self.list.blockSignals(False)
        self._filter()
        self.list.scrollToTop()
        if chosen and typed:                    # the one Enter would take is still the same
            self.list.setCurrentItem(chosen)

    def restyle(self) -> None:
        """Also when the theme changes while this is open."""
        nobody = _beside_faces("people")
        for key, item in self._items.items():
            item.setIcon(nobody)
            self._face_ready(key)
        self.new.setIcon(_beside_faces("add_person"))

    def keyPressEvent(self, e) -> None:
        """Up and down move in the list while the cursor stays in the name."""
        n = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(e.key())
        if n is None:
            return super().keyPressEvent(e)
        row = self.list.currentRow() + n if self.list.currentItem() else 0
        while 0 <= row < self.list.count() and self.list.item(row).isHidden():
            row += n
        if 0 <= row < self.list.count():
            self.list.setCurrentRow(row)

    def _face_ready(self, key: str) -> None:
        item, pm = self._items.get(key), self.thumbs.get(key)
        if item is not None and pm:
            item.setIcon(QIcon(round_pixmap(pm, FACE, GAP)))

    def _filter(self) -> None:
        text = tidy(self.name.text())
        best, first, exact = None, None, False
        for i in range(self.list.count() - 1):
            item = self.list.item(i)
            item.setHidden(key(text) not in key(item.text()))
            same = key(item.text()) == key(text)
            fits = rank(item.text(), text)      # "an" is Anna before it is Hans
            if fits is not None and (best is None or fits < best):
                best, first = fits, item
            exact = exact or same
        self.new.setText(tr("Ny person: {name}", name=text))
        self.new.setHidden(not text or exact)
        # Without text nothing is chosen, so that Enter cannot name someone by accident.
        self.list.setCurrentItem((first or self.new) if text else None)
        self._choice_changed()

    def _choice_changed(self) -> None:
        self.ok.setEnabled(self._picked() is not None)
        new = self.list.currentItem() is self.new
        self.ok.setText(tr("&Lag ny person") if new else tr("&Velg"))
        signed(self.ok, "add_person" if new else "check")

    def _picked(self) -> tuple[str | None, str] | None:
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return None
        return (None, tidy(self.name.text())) if item is self.new else (item.data(PERSON), item.text())

    def _accept(self) -> None:
        self.choice = self._picked()
        if self.choice:
            self.accept()


class JoinDialog(Dialog):
    """Which of these persons are the others too? The answer is in `stays`: a person id."""

    def __init__(self, parent, people: list[dict], counts: dict[str, int], thumbs):
        super().__init__(parent)
        self.thumbs, self.stays = thumbs, ""
        self.setWindowTitle(tr("Slå sammen"))
        self.resize(400, min(560, 262 + len(people) * (FACE + 12)))
        title, note = QLabel(tr("Hvem er de?")), QLabel(tr("Alle bildene samles på den du velger, og de andre navnene forsvinner. Det kan ikke angres."), wordWrap=True)
        title.setProperty("title", True)
        note.setProperty("muted", True)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Personer"))
        self.list.setIconSize(QSize(FACE + GAP, FACE))
        self.list.setItemDelegate(_Likes(self.list))
        Glide(self.list)
        self._items = {}
        for p in sorted(people, key=lambda p: (not p["name"], -(counts.get(p["id"]) or 0))):       # the likely one first
            item = QListWidgetItem(_beside_faces("people"), p["name"] or tr("Uten navn"), self.list)
            item.setData(PERSON, p["id"])
            if counts.get(p["id"]) is not None:
                item.setData(AWAY, pictures(counts[p["id"]]))
            item.setSizeHint(QSize(0, FACE + 12))
            self._items["person-" + p["id"]] = item
        ok, row = buttons(self, tr("&Slå sammen"), "people")
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        for w in (title, note, self.list):
            lay.addWidget(w)
        lay.addLayout(row)
        thumbs.ready.connect(self._face_ready)
        thumbs.want([(k, "person", i.data(PERSON)) for k, i in self._items.items()], replace=False)
        for k in self._items:
            self._face_ready(k)

    def _face_ready(self, key: str) -> None:
        item, pm = self._items.get(key), self.thumbs.get(key)
        if item is not None and pm:
            item.setIcon(QIcon(round_pixmap(pm, FACE, GAP)))

    def accept(self) -> None:
        self.stays = self.list.currentItem().data(PERSON)
        super().accept()


def tick(state: Qt.CheckState) -> QIcon:
    """A box that can be seen in both themes, on a plain row and on the chosen one."""
    t, side, out = theme(), 18, QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        pm = QPixmap((side + GAP) * 3, side * 3)
        pm.setDevicePixelRatio(3)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, chosen = state != Qt.CheckState.Unchecked, mode == QIcon.Mode.Selected
        line, mark = QColor(t.on_accent if chosen else t.accent if on else t.muted), QColor(t.accent if chosen else t.on_accent)
        p.setPen(QPen(line, 1.5))
        p.setBrush(line if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(2, 2, 14, 14), 3, 3)
        p.setPen(QPen(mark, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if state == Qt.CheckState.Checked:
            p.drawPolyline([QPointF(5.5, 9.2), QPointF(8, 11.7), QPointF(12.5, 6.5)])
        elif on:
            p.drawLine(QPointF(6, 9), QPointF(12, 9))
        p.end()
        out.addPixmap(pm, mode)
    return out


ON = {Qt.CheckState.Checked: tr("på"), Qt.CheckState.PartiallyChecked: tr("på noen av bildene"), Qt.CheckState.Unchecked: tr("ikke på")}


class ShapeDialog(Dialog):
    """An own shape for cropping. The answer is in `shape`: (width, height)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Eget format"))
        title = QLabel(tr("Eget format"))
        title.setProperty("title", True)
        note = QLabel(tr("Bare forholdet mellom tallene betyr noe, så du kan bruke centimeter, tommer eller piksler."), wordWrap=True)
        note.setProperty("muted", True)
        note.setFixedWidth(320)
        self.wide, self.high = (QDoubleSpinBox(minimum=0.1, maximum=9999, decimals=1, value=v) for v in (18, 24))
        row = QHBoxLayout()
        for box, name in ((self.wide, tr("&Bredde")), (self.high, tr("&Høyde"))):
            label = QLabel(name)
            label.setBuddy(box)
            box.setAccessibleName(name.replace("&", ""))
            box.setGroupSeparatorShown(False)
            box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)      # the arrow keys and the wheel do it
            col = QVBoxLayout()
            col.addWidget(label)
            col.addWidget(box)
            row.addLayout(col, 1)
        ok, cancel = QPushButton(tr("&Velg"), default=True), signed(QPushButton(tr("&Avbryt")), "close")
        ok.setProperty("kind", "primary")
        signed(ok, "check")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        lay.addWidget(title)
        lay.addWidget(note)
        lay.addLayout(row)
        lay.addLayout(buttons)
        self.wide.setFocus()
        self.wide.selectAll()

    @property
    def shape(self) -> tuple[float, float]:
        return round(self.wide.value(), 1), round(self.high.value(), 1)


class SetupDialog(Dialog):
    """A name for the light and effect of this picture. The answer is in `name`."""

    def __init__(self, parent, taken):
        super().__init__(parent)
        self.setWindowTitle(tr("Lagre oppsett"))
        self._taken = {name.casefold(): name for name in taken}
        title = QLabel(tr("Lagre oppsett"))
        title.setProperty("title", True)
        note = QLabel(tr("Lys, farge og effekt lagres under et navn, så du kan bruke dem på andre bilder."), wordWrap=True)
        self.words = QLineEdit(placeholderText=tr("Navn på oppsettet"), maxLength=SETUP_NAME)
        self.words.setAccessibleName(tr("Navn på oppsettet"))
        self.same = QLabel(" ", wordWrap=True)
        for w in (note, self.same):
            w.setProperty("muted", True)
            w.setFixedWidth(320)
        self.ok, cancel = QPushButton(tr("&Lagre"), default=True), signed(QPushButton(tr("&Avbryt")), "close")
        self.ok.setProperty("kind", "primary")
        signed(self.ok, "save")
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.words.textChanged.connect(self._typed)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        for w in (title, note, self.words, self.same):
            lay.addWidget(w)
        lay.addLayout(buttons)
        self._typed()
        self.words.setFocus()

    def _typed(self) -> None:
        name = self.words.text().strip().casefold()
        there, full = name in self._taken, len(self._taken) >= SETUPS_KEPT
        self.ok.setEnabled(bool(name) and (there or not full))
        self.same.setText(tr("Det finnes fra før, og blir erstattet.") if there else tr("Det er ikke plass til flere. Slett et oppsett først.") if full else " ")

    @property
    def name(self) -> str:
        name = self.words.text().strip()
        return self._taken.get(name.casefold(), name)


class LabelDialog(Dialog):
    """Labels for one or many pictures. A few letters and Enter puts one on, and Enter once more saves.
    The answer is in `add` and `remove`."""

    def __init__(self, parent, count: int, known: list[str], recent: list[str], note: str = "", waiting: bool = False):
        super().__init__(parent)
        self.count, self.known = count, list(dict.fromkeys([*recent, *sorted(known, key=str.casefold)]))
        self.waiting = waiting                  # for show_current
        self.had: dict[str, int] = {}
        self.state: dict[str, bool] = {}        # what the user has said here
        self.add, self.remove = [], []
        words = many(count, "Etiketter på bildet", "Etiketter på {n} bilder")
        self.setWindowTitle(words)
        self.resize(400, 540)
        title = QLabel(words)
        title.setProperty("title", True)
        self.name = QLineEdit(placeholderText=tr("Skriv noen bokstaver og trykk Enter"), clearButtonEnabled=True)
        self.name.setAccessibleName(tr("Etikett"))
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Etiketter"))
        Glide(self.list)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setUniformItemSizes(True)
        self.list.setIconSize(QSize(18 + GAP, 18))
        self.ticks = {state: tick(state) for state in ON}
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # the arrow keys reach it from the text field
        self.note = note or tr("Skråstrek gir nivåer: Ferie/Italia")
        self.hint = QLabel(self.note, wordWrap=True)
        self.hint.setProperty("muted", True)
        self.ok = QPushButton(tr("&Lagre"), autoDefault=False)
        self.ok.setProperty("kind", "primary")
        signed(self.ok, "save")
        self.ok.clicked.connect(self._accept)
        cancel = signed(QPushButton(tr("&Avbryt"), autoDefault=False), "close")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        for w in (title, self.name, self.list, self.hint):
            lay.addWidget(w)
        lay.addLayout(row)
        self.name.textChanged.connect(self._fill)
        self.list.itemClicked.connect(self._clicked)
        self._fill()

    def restyle(self) -> None:
        """The theme changed while this is open."""
        self.ticks, row = {state: tick(state) for state in ON}, self.list.currentRow()
        self._fill()
        self.list.setCurrentRow(row)

    def show_current(self, had: dict[str, int]) -> None:
        """What the pictures have already; it may come after the user has begun."""
        self.had, self.waiting = had, False
        item = self.list.currentItem()
        chosen = item.data(PERSON) if item else None
        self._fill()
        for i in range(self.list.count()):      # what Enter is about to do must not change
            if self.list.item(i).data(PERSON) == chosen:
                self.list.setCurrentRow(i)

    def _on(self, label: str) -> Qt.CheckState:
        if label in self.state:
            return Qt.CheckState.Checked if self.state[label] else Qt.CheckState.Unchecked
        n = self.had.get(label, 0)
        return (Qt.CheckState.Unchecked if not n else
                Qt.CheckState.Checked if n >= self.count else Qt.CheckState.PartiallyChecked)

    def _fill(self) -> None:
        text = settle(self.name.text(), [*self.known, *self.had, *self.state])
        everything = list(dict.fromkeys([*self.state, *sorted(self.had, key=str.casefold), *self.known]))
        if text:
            ranks = {label: rank(label, text) for label in everything}
            shown = sorted((x for x in everything if ranks[x] is not None), key=ranks.get)
        else:
            shown = sorted(everything, key=lambda x: self._on(x) == Qt.CheckState.Unchecked)
        self.hint.setText(tr("Viser {shown} av {total}. Skriv for å finne flere.", shown=LABELS_SHOWN, total=len(shown)) if len(shown) > LABELS_SHOWN else
                          self.note)
        self.list.clear()
        for label in shown[:LABELS_SHOWN]:
            item = QListWidgetItem(label, self.list)
            item.setData(PERSON, label)
            item.setToolTip(label)
            self._mark(item)
        if text and text not in everything:
            item = QListWidgetItem(icon("tag", size=18, gap=GAP), tr("Ny etikett: {name}", name=text), self.list)
            item.setData(PERSON, text)
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(QSize(0, 34))
        if text:
            self.list.setCurrentRow(0)

    def _mark(self, item: QListWidgetItem) -> None:
        on = self._on(item.data(PERSON))
        item.setIcon(self.ticks[on])
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{item.text()}, {ON[on]}")

    def _set(self, item: QListWidgetItem, on: bool) -> None:
        self.state[item.data(PERSON)] = on
        if self.name.text():
            self.name.clear()                   # fills the list again
        else:
            self._mark(item)
        self.name.setFocus()

    def _clicked(self, item: QListWidgetItem) -> None:
        self._set(item, self._on(item.data(PERSON)) != Qt.CheckState.Checked)

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        n = {K.Key_Up: -1, K.Key_Down: 1}.get(e.key())
        if n:
            at = self.list.currentRow()
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, at + n)))
        elif e.key() in (K.Key_Return, K.Key_Enter):
            item, button = self.list.currentItem(), self.focusWidget()
            if isinstance(button, QPushButton):
                button.click()
            elif item is not None and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                # After typing, Enter always means "this one", also when it is on already.
                self._set(item, True) if tidy(self.name.text()) else self._clicked(item)
                self.list.setCurrentItem(None)  # so that the next Enter saves
            else:
                self._accept()
        else:
            super().keyPressEvent(e)

    def _accept(self) -> None:
        if tidy(self.name.text()) and self.list.currentItem():      # typed, but not confirmed with Enter
            self.state[self.list.currentItem().data(PERSON)] = True
        self.add = [x for x, on in self.state.items() if on and self.had.get(x, 0) < self.count]
        self.remove = [x for x, on in self.state.items() if not on and (self.waiting or self.had.get(x))]
        self.accept()
