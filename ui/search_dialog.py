"""All that can be searched in, in one window: one for Immich, and one for the PC."""

from __future__ import annotations

from PySide6.QtCore import QDate, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from core.config import DIALOG_MARGINS, LOCAL_SEARCH_WIDTH, PICK_HEIGHT, SEARCH_WIDTH
from core.labels import rank
from core.language import tr
from core.wanted import CAMERA, NO_STARS, PLACES
from ui.dialogs import GAP, buttons, tick
from ui.day import DayField
from ui.glass import Dialog
from ui.glide import Glide
from ui.theme import Check, Choice, signed

IDENT = Qt.ItemDataRole.UserRole
ASKED = dict(zip((*PLACES, *CAMERA), ("country", "state", "city", "camera-make", "camera-model", "camera-lens-model")))


class Pick(QWidget):
    """One or more of many names. A few letters show those that fit, and Enter takes the first."""

    def __init__(self, hint: str, name: str, chosen: dict[str, str]):
        super().__init__()
        self.names: dict[str, str] = {}
        self._moved = False                     # with the arrow keys: Enter is about the row, and not the whole window
        self.chosen = dict(chosen)
        self.field = QLineEdit(placeholderText=hint, clearButtonEnabled=True)
        self.field.setAccessibleName(name)
        self.list = QListWidget()
        self.list.setAccessibleName(name)
        self.list.setFixedHeight(PICK_HEIGHT)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # the arrow keys reach it from the field
        self.list.setIconSize(QSize(18 + GAP, 18))
        Glide(self.list)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.field)
        lay.addWidget(self.list)
        self.field.textChanged.connect(self._fill)
        self.list.itemClicked.connect(self._turn)
        self.field.installEventFilter(self)

    def offer(self, names: dict[str, str]) -> None:
        self.names = names
        self._fill()

    def _fill(self) -> None:
        text, every = self.field.text().strip(), self.chosen | self.names
        if text:
            ranks = {i: r for i, n in every.items() if (r := rank(n, text)) is not None}
            shown = sorted(ranks, key=ranks.get)
        else:
            shown = list(every)                 # the chosen ones first
        # As they are on a plain row: this list never has the strong colour behind the chosen one
        boxes = [QIcon(tick(state).pixmap(self.list.iconSize())) for state in (Qt.CheckState.Unchecked, Qt.CheckState.Checked)]
        self.list.clear()
        for i in shown:
            item = QListWidgetItem(boxes[i in self.chosen], every[i], self.list)
            item.setData(IDENT, i)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, every[i] + (", " + tr("valgt") if i in self.chosen else ""))
        self._moved = False
        if shown:
            self.list.setCurrentRow(0)

    def _turn(self, item: QListWidgetItem) -> None:
        i, row = item.data(IDENT), self.list.row(item)
        if i in self.chosen:
            del self.chosen[i]
        else:
            self.chosen[i] = item.text()
        if self.field.text():
            self.field.clear()                  # ready for the next one
        else:
            self._fill()
            self.list.setCurrentRow(row)

    def eventFilter(self, w, e) -> bool:
        if e.type() == e.Type.KeyPress:
            key, item = e.key(), self.list.currentItem()
            enter = key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            if item and enter and (self.field.text().strip() or self._moved):
                self._turn(item)
                return True
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.list.count():
                self._moved = True
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1))))
                return True
        return super().eventFilter(w, e)

    def reset(self) -> None:
        self.chosen = {}
        self.field.clear()
        self._fill()


def span(first: str, last: str, about: str) -> list[tuple[Check, DayField]]:
    """From and to, each only when it is ticked."""
    days = []
    for day, said in ((first, tr("Fra")), (last, tr("Til"))):
        on = Check(said, checked=bool(day))
        on.setAccessibleName(f"{about}: {said}")
        date = DayField(QDate.fromString(day, "yyyy-MM-dd") if day else QDate.currentDate())
        date.setAccessibleName(f"{about}: {said}")
        date.setEnabled(on.isChecked())
        on.toggled.connect(date.setEnabled)
        days.append((on, date))
    return days


def chosen_span(days: list[tuple[Check, DayField]]) -> list[str]:
    said = [d.date().toString("yyyy-MM-dd") if on.isChecked() else "" for on, d in days]
    return sorted(said) if all(said) else said  # the other way round is only a slip


class LocalSearch(Dialog):
    """The same for the pictures on the PC. The answer is in `words`, `mode`, `kind` and `wanted`. hides: screenshots are out of sight."""

    def __init__(self, parent, words: str, modes: list[str], mode: int, kind: str, wanted: dict, hides: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("Søk i lokale filer"))
        self.setMinimumWidth(LOCAL_SEARCH_WIDTH)
        title = QLabel(tr("Søk i lokale filer"))
        title.setProperty("title", True)
        self.field = QLineEdit(words, clearButtonEnabled=True, placeholderText=tr("Kan stå tomt"))
        self.field.setAccessibleName(tr("Søk etter"))
        self.modes = Choice()
        self.modes.addItems(modes)
        self.modes.setCurrentIndex(mode)
        self.modes.setAccessibleName(tr("Søk i"))
        note = QLabel(tr("* står for hva som helst, og ? for ett tegn, som i IMG_2024*. Da må hele navnet passe."), wordWrap=True)
        note.setProperty("muted", True)
        self.taken = span(wanted.get("from", ""), wanted.get("to", ""), tr("Tatt"))
        self.changed = span(wanted.get("changed_from", ""), wanted.get("changed_to", ""), tr("Filen er endret"))
        self.kinds = SearchDialog._choice(((tr("Alle typer"), ""), (tr("Bare bilder"), "image"), (tr("Bare video"), "video")), kind, tr("Type"))
        self.star = Check(tr("Bare med stjerne"), checked=bool(wanted.get("favorite")))
        self.shots = Check(tr("Ta med skjermbilder"), checked=bool(wanted.get("shots"))) if hides else None
        self.ok, row = buttons(self, tr("&Søk"), "search")
        reset = signed(QPushButton(tr("&Nullstill"), autoDefault=False), "reset")
        reset.clicked.connect(self._reset)
        row.insertWidget(0, reset)
        first = QHBoxLayout()
        first.setSpacing(8)
        first.addWidget(self.field, 1)
        first.addWidget(self.modes)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(6)
        lay.addWidget(title)
        lay.addSpacing(6)
        lay.addLayout(first)
        lay.addWidget(note)
        for name, w in ((tr("Tatt"), SearchDialog._row(*(w for pair in self.taken for w in pair))),
                        (tr("Filen er endret"), SearchDialog._row(*(w for pair in self.changed for w in pair))),
                        (tr("Vis bare"), SearchDialog._row(self.kinds, self.star)),
                        *([(tr("Skjult"), self.shots)] if self.shots else [])):
            head = QLabel(name)
            head.setProperty("heading", True)
            lay.addSpacing(10)
            lay.addWidget(head)
            lay.addWidget(w)
        lay.addSpacing(14)
        lay.addLayout(row)
        self.field.setFocus()

    def _reset(self) -> None:
        self.field.clear()
        for on in (*(d[0] for d in self.taken + self.changed), self.star, *([self.shots] if self.shots else [])):
            on.setChecked(False)
        for box in (self.modes, self.kinds):
            box.setCurrentIndex(0)

    @property
    def words(self) -> str:
        return self.field.text().strip()

    @property
    def mode(self) -> int:
        return self.modes.currentIndex()

    @property
    def kind(self) -> str:
        return self.kinds.currentData()

    @property
    def wanted(self) -> dict:
        (first, last), (since, until) = chosen_span(self.taken), chosen_span(self.changed)
        said = {"from": first, "to": last, "changed_from": since, "changed_to": until, "favorite": self.star.isChecked(),
                "shots": bool(self.shots and self.shots.isChecked())}
        return {k: v for k, v in said.items() if v}


class SearchDialog(Dialog):
    """The answer is in `words`, `mode`, `kind` and `wanted`."""

    def __init__(self, parent, client, tasks, words: str, modes: list[str], mode: int, kind: str, wanted: dict, people: list[dict]):
        super().__init__(parent)
        self.client, self.tasks, self._asked = client, tasks, 0
        self.setWindowTitle(tr("Søk i Immich"))
        self.setMinimumWidth(SEARCH_WIDTH)
        title = QLabel(tr("Søk i Immich"))
        title.setProperty("title", True)
        self.field = QLineEdit(words, clearButtonEnabled=True, placeholderText=tr("Kan stå tomt"))
        self.field.setAccessibleName(tr("Søk etter"))
        self.modes = Choice()
        self.modes.addItems(modes)
        self.modes.setCurrentIndex(mode)
        self.modes.setAccessibleName(tr("Søk i"))
        self.people = Pick(tr("Skriv et navn"), tr("Personer"), wanted.get("people") or {})
        self.people.offer({p["id"]: p["name"] for p in people if p["name"] and not p.get("isHidden")})
        self.labels = Pick(tr("Skriv en etikett"), tr("Etiketter"), wanted.get("labels") or {})
        self.no_label = Check(tr("Bare bilder uten etiketter"), checked=bool(wanted.get("no_label")))
        self.no_label.toggled.connect(lambda on: self.labels.setEnabled(not on))
        self.labels.setEnabled(not self.no_label.isChecked())
        self.lists: dict[str, Choice] = {}
        for name, said in zip((*PLACES, *CAMERA), (tr("Land"), tr("Fylke"), tr("By"), tr("Merke"), tr("Modell"), tr("Objektiv"))):
            box = self.lists[name] = Choice()
            box.setAccessibleName(said)
            box.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.said = said
            self._offer(name, [], wanted.get(name, ""))
            box.activated.connect(lambda _i, n=name: self._narrow(n))
        self.days = span(wanted.get("from", ""), wanted.get("to", ""), tr("Dato"))
        self.stars = self._choice(((tr("Alle"), 0), (tr("Uten stjerner"), NO_STARS), *(("★" * n, n) for n in range(1, 6))), wanted.get("stars", 0),
                                  tr("Stjerner"))
        self.kinds = self._choice(((tr("Alle typer"), ""), (tr("Bare bilder"), "image"), (tr("Bare video"), "video")), kind, tr("Type"))
        self.marks = {name: Check(said, checked=bool(wanted.get(name))) for name, said in (
            ("favorite", tr("Favoritter")), ("no_album", tr("Ikke i noe album")), ("archive", tr("I arkivet")))}
        self.ok, row = buttons(self, tr("&Søk"), "search")
        reset = signed(QPushButton(tr("&Nullstill"), autoDefault=False), "reset")
        reset.clicked.connect(self._reset)
        row.insertWidget(0, reset)

        first = QHBoxLayout()
        first.setSpacing(8)
        first.addWidget(self.field, 1)
        first.addWidget(self.modes)
        left, right = QVBoxLayout(), QVBoxLayout()
        for side, parts in ((left, ((tr("Personer"), [self.people]), (tr("Etiketter"), [self.labels, self.no_label]))),
                            (right, ((tr("Sted"), [self._row(*(self.lists[n] for n in PLACES))]),
                                     (tr("Kamera"), [self._row(*(self.lists[n] for n in CAMERA))]),
                                     (tr("Dato"), [self._row(*(w for pair in self.days for w in pair))]),
                                     (tr("Stjerner og type"), [self._row(self.stars, self.kinds)]),
                                     (tr("Vis bare"), list(self.marks.values()))))):
            side.setSpacing(6)
            for name, widgets in parts:
                head = QLabel(name)
                head.setProperty("heading", True)
                side.addWidget(head)
                for w in widgets:
                    side.addWidget(w)
                side.addSpacing(10)
            side.addStretch()
        both = QHBoxLayout()
        both.setSpacing(32)
        both.addLayout(left, 2)
        both.addLayout(right, 3)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(12)
        lay.addWidget(title)
        lay.addLayout(first)
        lay.addSpacing(4)
        lay.addLayout(both)
        lay.addLayout(row)
        self.field.setFocus()
        self.tasks.run(client.tags, lambda tags: self._alive(lambda: self.labels.offer({t["id"]: t["value"] for t in tags})), lambda _e: None, quiet=True)
        self._ask((*PLACES, *CAMERA))

    def _alive(self, then) -> None:
        if not self._gone:
            then()

    _gone = False

    def done(self, answer: int) -> None:
        self._gone = True                       # what comes from the server now has nobody to tell
        super().done(answer)

    @staticmethod
    def _row(*widgets) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for w in widgets:
            lay.addWidget(w, 0 if isinstance(w, Check) else 1)
        return box

    @staticmethod
    def _choice(options, value, name: str) -> Choice:
        box = Choice()
        for said, data in options:
            box.addItem(said, data)
        box.setCurrentIndex(max(0, box.findData(value)))
        box.setAccessibleName(name)
        return box

    # ---- places and cameras: those there are, below what is chosen above them
    def _offer(self, name: str, values: list[str], chosen: str) -> None:
        box = self.lists[name]
        box.clear()
        box.addItem(box.said, "")
        for v in dict.fromkeys([*([chosen] if chosen else []), *values]):
            box.addItem(v, v)
        box.setCurrentIndex(max(0, box.findData(chosen)))

    def _group(self, name: str) -> tuple[str, ...]:
        return PLACES if name in PLACES else CAMERA

    def _narrow(self, name: str) -> None:
        group = self._group(name)
        below = group[group.index(name) + 1:]
        for n in below:
            self._offer(n, [], "")
        self._ask(below)

    def _ask(self, names) -> None:
        self._asked += 1
        turn, about = self._asked, {}
        for n in names:
            group = self._group(n)
            above = {a: self.lists[a].currentData() for a in group[:group.index(n)]}
            about[n] = {a: v for a, v in above.items() if v}

        def ask(name: str) -> None:
            def show(values: list[str]) -> None:
                now = {a: self.lists[a].currentData() for a in about[name]}
                if now == about[name]:          # or something else was chosen meanwhile
                    self._offer(name, values, self.lists[name].currentData() or "")
            self.tasks.run(lambda: self.client.suggestions(ASKED[name], **about[name]),
                           lambda values: self._alive(lambda: show(values)), lambda _e: None, quiet=True)
        for n in names:
            ask(n)

    def _reset(self) -> None:
        self.field.clear()
        self.people.reset()
        self.labels.reset()
        for on in (self.no_label, *(d[0] for d in self.days), *self.marks.values()):
            on.setChecked(False)
        for box in (self.stars, self.kinds):
            box.setCurrentIndex(0)
        for n in self.lists:
            self._offer(n, [], "")
        self._ask((*PLACES, *CAMERA))

    # ---- the answer
    @property
    def words(self) -> str:
        return self.field.text().strip()

    @property
    def mode(self) -> int:
        return self.modes.currentIndex()

    @property
    def kind(self) -> str:
        return self.kinds.currentData()

    @property
    def wanted(self) -> dict:
        days = chosen_span(self.days)
        said = {"people": self.people.chosen, "labels": {} if self.no_label.isChecked() else self.labels.chosen, "no_label": self.no_label.isChecked(),
                "from": days[0], "to": days[1], "stars": self.stars.currentData(),
                **{n: b.currentData() for n, b in self.lists.items()}, **{n: b.isChecked() for n, b in self.marks.items()}}
        return {k: v for k, v in said.items() if v}
