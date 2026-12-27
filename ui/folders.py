"""Choosing between this PC and Immich, and which folders on the PC to include."""

from __future__ import annotations

import ctypes
import os
import string
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, QStandardPaths, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QHeaderView, QSizePolicy, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QRadioButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core.language import tr
from core import scanner
from core.catalog import ALWAYS, NEVER, ONCE, Catalog
from core.library import pictures
from ui.glass import Dialog
from ui.activity import ActivityLine
from ui.glide import Glide
from ui.theme import Button, ShortLabel, font, icon, paint_icon, theme, signed

PATH, LISTED = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
MODES = ((ALWAYS, tr("Søk alltid"), tr("Nye bilder dukker opp av seg selv")),
         (ONCE, tr("Søk én gang"), tr("Bildene hentes inn nå, og mappen sjekkes ikke igjen")),
         (NEVER, tr("Ikke ta med"), tr("Mappen og alt under den holdes utenfor")))
WORDS = {m: words for m, words, _ in MODES}


class Whole(Button):
    """What it stands on does not get so narrow that the words are cut."""

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()


def paint_contact(p: QPainter, spot: QRectF, there: bool) -> None:
    """Whether the server answers. Told by its shape as well as its colour."""
    t = theme()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(t.green if there else t.yellow)
    p.drawEllipse(spot)
    if there:
        return paint_icon(p, "check", spot.adjusted(3, 3, -3, -3), t.panel)
    p.setPen(QPen(t.panel, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    x = spot.center().x()
    p.drawLine(QPointF(x, spot.top() + 3.5), QPointF(x, spot.top() + 7.5))
    p.drawPoint(QPointF(x, spot.bottom() - 3.3))


class Contact(Whole):
    """With a mark at the right: whether the server answers."""
    MARK, SIDE = 14, 12                         # SIDE: from the edge of the button to what is in it, as in the style
    there: bool | None = None                   # None: not known yet

    def __init__(self, *about):
        super().__init__(*about)
        self.setProperty("marked", True)        # room for the mark, also before it is known: nothing moves when it comes

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.there is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        spare = max(0, self.width() - self.sizeHint().width()) / 2         # the mark stays by the word in a wide button
        spot = QRectF(self.width() - spare - self.SIDE - self.MARK, (self.height() - self.MARK) / 2, self.MARK, self.MARK)
        paint_contact(p, spot, self.there)


class ContactLine(QWidget):
    """The same mark, and in words what is the matter."""
    MARK = 16

    def __init__(self, text: str):
        super().__init__()
        self.there: bool | None = None
        self.said = QLabel(text, wordWrap=True)
        self.said.setTextFormat(Qt.TextFormat.PlainText)        # the address is what somebody has written
        lay = QHBoxLayout(self)
        lay.setContentsMargins(self.MARK + 10, 4, 0, 4)
        lay.addWidget(self.said)

    def tell(self, there: bool | None, text: str) -> None:
        self.there = there
        self.said.setText(text)
        self.update()

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        spot = QRectF(1, self.said.y() + (self.fontMetrics().height() - self.MARK) / 2, self.MARK, self.MARK)
        if self.there is None:                  # not known yet
            p.setPen(QPen(t.edge, 2))
            p.drawEllipse(spot.adjusted(1, 1, -1, -1))
        else:
            paint_contact(p, spot, self.there)


class Switch(QWidget):
    """Which library is showing."""
    wanted = Signal(str)                        # "local" or "immich"

    def __init__(self):
        super().__init__()
        self.buttons = {}
        group = QButtonGroup(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for source, glyph, text, tip in (("local", "pc", tr("Lokale &filer"), tr("Bilder i mapper på denne PC-en")),
                                         ("immich", "server", tr("Immi&ch"), tr("Bilder på Immich-serveren"))):
            b = (Contact if source == "immich" else Whole)(glyph, text, tip)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, s=source: self.wanted.emit(s))
            group.addButton(b)
            lay.addWidget(b, 1)
            self.buttons[source] = b
        self.group = group

    def offer_immich(self, on: bool) -> None:
        self.buttons["immich"].setVisible(on)

    def tell_contact(self, there: bool | None) -> None:
        b = self.buttons["immich"]
        b.there = there
        said = tr("Bilder på Immich-serveren") if there is None else tr("Bilder på Immich-serveren. Den svarer.") if there else tr("Får ikke kontakt med Immich-serveren.")
        b.setToolTip(said)
        b.setAccessibleDescription(said)
        b.update()

    def show_source(self, source: str) -> None:
        """Without a signal: this is the answer, not a question."""
        self.group.setExclusive(False)
        for name, b in self.buttons.items():
            b.setChecked(name == source)
        self.group.setExclusive(True)


class Search(QObject):
    """Goes through the folders on a thread of its own. Never waits for it: a sleeping disk may take many seconds."""
    found = Signal(int, int, str)               # pictures seen, changes stored, folder
    ended = Signal(int, object)                 # changes stored, and what went wrong if anything did
    _said = Signal(object, tuple, bool)         # which search, what, and whether it is over

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self.running = False
        self._said.connect(self._pass_on)

    def start(self, catalog: Catalog, everything: bool = False) -> None:
        self.stop()                             # the folders may have changed
        before, cancel = self._thread, threading.Event()
        self._cancel, self.running = cancel, True

        def say(what: tuple, over: bool = False) -> None:
            try:
                self._said.emit(cancel, what, over)
            except RuntimeError:                # the window closed meanwhile
                pass

        def work() -> None:
            if before:
                before.join()
            changed, problem = 0, None
            try:
                if not cancel.is_set():
                    changed = scanner.scan(catalog, lambda *what: say(what), cancel, everything)
            except Exception as exc:            # shown to the user
                problem = exc
            catalog.leave()
            say((changed, problem), True)
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _pass_on(self, cancel, what: tuple, over: bool) -> None:
        if cancel is not self._cancel or cancel.is_set():
            return                              # said before it was stopped
        if over:
            self.running = False
            self.ended.emit(*what)
        else:
            self.found.emit(*what)

    def stop(self, wait: float = 0) -> None:
        """Nothing more is stored after this, even if the thread is still waiting for a disk."""
        self._cancel.set()
        self.running = False
        if wait and self._thread:
            self._thread.join(wait)


class SearchStrip(QWidget):
    """Below the list of sources while the folders are being searched."""

    def __init__(self, stop):
        super().__init__()
        self.text = ShortLabel()
        self.where = ShortLabel(mode=Qt.TextElideMode.ElideMiddle)
        self.where.setFont(font(12))
        for label in (self.text, self.where):   # from the left, and as wide as there is room for
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.line = ActivityLine(self)
        self.line.show()                        # inside this one; on its own it would be a window
        both = QVBoxLayout(self)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(0)
        both.addWidget(self.line)
        lay = QHBoxLayout()
        both.addLayout(lay)
        lay.setContentsMargins(16, 8, 8, 10)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(self.text)
        words.addWidget(self.where)
        lay.addLayout(words, 1)
        lay.addWidget(Button("close", tip=tr("Stopp søket"), slot=stop))
        self.hide()

    def tell(self, seen: int, folder: str) -> None:
        """No folder: it waits for another window, which is giving files new names."""
        self.text.setText(tr("Leter: {seen}", seen=pictures(seen)) if folder or seen else tr("Venter med å lete"))
        self.where.setText(folder or ("" if seen else tr("Et annet ImmiCasa-vindu gir filer nye navn")))
        self.show()


class Welcome(Dialog):
    """The first question the app asks. The answer is in `choice`."""

    def __init__(self, parent):
        super().__init__(parent)
        self.choice = ""
        self._marks: list[tuple[QLabel, str]] = []
        self.setWindowTitle(tr("Velkommen til ImmiCasa"))
        self.setMinimumWidth(520)
        logo = QLabel()
        logo.setPixmap(parent.windowIcon().pixmap(56, 56))
        title = QLabel(tr("Hvor er bildene dine?"))
        title.setProperty("title", True)
        note = QLabel(tr("Har du ikke Immich, velger du denne PC-en. En server kan legges til senere, i innstillingene."), wordWrap=True)
        note.setProperty("muted", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 28)
        lay.setSpacing(10)
        for w in (logo, title, note):
            lay.addWidget(w)
        lay.addSpacing(8)
        for source, glyph, name, words in (
                ("local", "pc", tr("På denne PC-en"), tr("Du velger mappene. Bildene blir liggende der de er.")),
                ("immich", "server", tr("På en Immich-server"), tr("Du trenger adressen til serveren og en API-nøkkel."))):
            b = QPushButton()
            b.setProperty("kind", "card")
            b.setAccessibleName(name)
            b.setAccessibleDescription(words)
            b.clicked.connect(lambda _c=False, s=source: self._choose(s))
            row = QHBoxLayout(b)
            row.setContentsMargins(18, 10, 18, 10)
            row.setSpacing(16)
            mark = QLabel()
            self._marks.append((mark, glyph))
            head, text = QLabel(name), QLabel(words)
            head.setProperty("heading", True)
            text.setProperty("muted", True)
            both = QVBoxLayout()
            both.setSpacing(2)
            both.addWidget(head)
            both.addWidget(text)
            row.addWidget(mark)
            row.addLayout(both, 1)
            for w in (mark, head, text):
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(b)
        self.restyle()

    def restyle(self) -> None:
        for mark, glyph in self._marks:
            mark.setPixmap(icon(glyph, theme().accent, 28).pixmap(QSize(28, 28)))

    def _choose(self, source: str) -> None:
        self.choice = source
        self.accept()


def disks() -> list[tuple[str, str]]:
    """(path, name) of the usual places for pictures, and then every disk."""
    S, found = QStandardPaths.StandardLocation, []
    for place, name in ((S.PicturesLocation, tr("Bilder")), (S.DesktopLocation, tr("Skrivebord")),
                        (S.DownloadLocation, tr("Nedlastinger")), (S.DocumentsLocation, tr("Dokumenter"))):
        path = os.path.normpath(QStandardPaths.writableLocation(place) or "")
        if path != "." and path not in [p for p, _ in found]:
            found.append((path, name))
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return found + [(f"{c}:\\", f"{c}:") for i, c in enumerate(string.ascii_uppercase) if mask >> i & 1]


def subfolders(path: str) -> list[str]:
    """Those the search would look in."""
    out = []
    with os.scandir(path) as entries:
        for e in entries:
            try:
                flags = e.stat(follow_symlinks=False).st_file_attributes
                if flags & 0x10 and not flags & (scanner.HIDDEN | scanner.SYSTEM) and not e.name.startswith(("$", ".")):
                    out.append(e.path)
            except OSError:
                continue
    return sorted(out, key=str.casefold)


class FolderDialog(Dialog):
    """Like the folder manager in Picasa: each folder is searched always, once or not at all, and those below
    do the same until they are told otherwise."""

    def __init__(self, parent, modes: dict[str, str], tasks):
        super().__init__(parent)
        self.tasks = tasks
        self.modes = dict(modes)
        self.setWindowTitle(tr("Mapper på PC-en"))
        self.resize(860, 620)
        title = QLabel(tr("Hvilke mapper skal være med?"))
        title.setProperty("title", True)
        note = QLabel(tr("Bildene flyttes ikke og endres ikke. Undermapper følger mappen de ligger i, til du velger noe annet."),
                      wordWrap=True)
        note.setProperty("muted", True)
        self.tree = QTreeWidget(columnCount=2)
        self.tree.setHeaderHidden(True)
        Glide(self.tree)
        self.tree.setProperty("framed", True)
        self.tree.setAccessibleName(tr("Mapper"))
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemExpanded.connect(self._list)
        self.tree.currentItemChanged.connect(lambda *_: self._chosen())
        self.name = ShortLabel(mode=Qt.TextElideMode.ElideMiddle)
        self.name.setProperty("heading", True)
        self.group, self.radios = QButtonGroup(self), {}
        side = QVBoxLayout()
        side.setSpacing(4)
        side.addWidget(self.name)
        side.addSpacing(6)
        for mode, words, more in MODES:
            r = QRadioButton({ONCE: tr("Søk é&n gang")}.get(mode, "&" + words))
            r.clicked.connect(lambda _c=False, m=mode: self._set(m))
            r.setAccessibleDescription(more)
            self.group.addButton(r)
            self.radios[mode] = r
            text = QLabel(more, wordWrap=True)
            text.setProperty("muted", True)
            text.setContentsMargins(24, 0, 0, 8)
            side.addWidget(r)
            side.addWidget(text)
        side.addSpacing(10)
        head = QLabel(tr("Disse er med"))
        head.setProperty("heading", True)
        side.addWidget(head)
        self.included = QListWidget()
        self.included.setProperty("framed", True)
        Glide(self.included)
        self.included.setIconSize(QSize(16, 16))
        self.included.setAccessibleName(tr("Mapper som er med"))
        self.included.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.included.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.included.itemClicked.connect(lambda i: self.show_folder(i.data(PATH)))
        self.b_remove = Button("close", tr("&Fjern fra listen"), kind="plain")
        self.b_remove.clicked.connect(self._remove)
        self.included.currentItemChanged.connect(lambda *_: self.b_remove.setEnabled(self.included.currentItem() is not None))
        side.addWidget(self.included, 1)
        side.addWidget(self.b_remove, 0, Qt.AlignmentFlag.AlignLeft)
        right = QWidget()
        right.setFixedWidth(300)
        right.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        middle = QHBoxLayout()
        middle.setSpacing(24)
        middle.addWidget(self.tree, 1)
        middle.addWidget(right)
        ok = QPushButton(tr("&Lagre og søk"), default=True)
        ok.setProperty("kind", "primary")
        signed(ok, "save")
        ok.clicked.connect(self.accept)
        cancel = signed(QPushButton(tr("&Avbryt")), "close")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(note)
        lay.addSpacing(8)
        lay.addLayout(middle, 1)
        lay.addSpacing(8)
        lay.addLayout(buttons)
        for path, text in disks():
            self._add(self.tree.invisibleRootItem(), path, text)
        self._changed()
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.setFocus()

    def _add(self, parent, path: str, text: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [text])
        item.setData(0, PATH, path)
        item.setToolTip(0, path)
        item.setIcon(0, icon("folder", theme().muted))
        item.setSizeHint(0, QSize(0, 32))
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _list(self, item: QTreeWidgetItem) -> None:
        """In the background: a sleeping disk or a network share can take many seconds."""
        if item.data(0, LISTED):
            return
        item.setData(0, LISTED, True)
        wait = QTreeWidgetItem(item, [tr("Henter …")])
        wait.setFlags(Qt.ItemFlag.NoItemFlags)
        path = item.data(0, PATH)

        def done(paths):
            try:
                item.takeChildren()
                for p in paths:
                    self._add(item, p, os.path.basename(p))
                if not paths:
                    item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
                self._mark(item)
            except RuntimeError:                # the window was closed meanwhile
                pass

        def failed(_exc):
            try:
                wait.setText(0, tr("Mappen kan ikke åpnes"))
                item.setData(0, LISTED, False)
            except RuntimeError:
                pass
        self.tasks.run(lambda: subfolders(path), done, failed, quiet=True)

    def _mark(self, parent: QTreeWidgetItem) -> None:
        """Says beside each folder what happens to it."""
        t = theme()
        for i in range(parent.childCount()):
            item = parent.child(i)
            path = item.data(0, PATH)
            if not path:
                continue
            mode = Catalog.mode_of(path, self.modes)
            above = Catalog.mode_of(os.path.dirname(path), self.modes) if item.parent() else NEVER
            item.setText(1, WORDS[mode] if mode != NEVER or above != NEVER else "")
            item.setForeground(1, t.muted if mode == NEVER else t.accent)
            item.setForeground(0, t.muted if mode == NEVER and above != NEVER else t.text)
            item.setIcon(0, icon("folder", t.muted if mode == NEVER else t.accent))
            self._mark(item)

    def restyle(self) -> None:
        """The theme changed while this is open."""
        self._mark(self.tree.invisibleRootItem())
        for i in range(self.included.count()):
            self.included.item(i).setIcon(icon("folder", theme().accent))

    def _changed(self) -> None:
        self._mark(self.tree.invisibleRootItem())
        self.included.clear()
        for path in sorted(self.modes, key=str.casefold):
            if self.modes[path] != NEVER:
                item = QListWidgetItem(icon("folder", theme().accent), path, self.included)
                item.setData(PATH, path)
                item.setToolTip(f"{path}\n{WORDS[self.modes[path]]}")
        self.b_remove.setEnabled(False)

    def _path(self) -> str:
        item = self.tree.currentItem()
        return item.data(0, PATH) or "" if item else ""

    def _chosen(self) -> None:
        path = self._path()
        self.name.setText(path or tr("Velg en mappe"))
        for mode, r in self.radios.items():
            r.setEnabled(bool(path))
            if path and mode == Catalog.mode_of(path, self.modes):
                r.setChecked(True)

    def _set(self, mode: str) -> None:
        self.choose(self._path(), mode)

    def choose(self, path: str, mode: str) -> None:
        """Answers for the folders below go away, as in Picasa: the folder and all in it do the same."""
        if not path:
            return
        self.modes = {p: m for p, m in self.modes.items() if not scanner.within(p, path)}
        if Catalog.mode_of(path, self.modes) != mode:
            self.modes[path] = mode
        self._changed()

    def _remove(self) -> None:
        item, row = self.included.currentItem(), self.included.currentRow()
        if item:
            path = item.data(PATH)
            self.modes = {p: m for p, m in self.modes.items() if p != path and not (m == NEVER and scanner.within(p, path))}
            self._changed()
            self._chosen()
            self.included.setCurrentRow(min(row, self.included.count() - 1))       # the next one, so that the keys go on from here
            (self.b_remove if self.included.count() else self.tree).setFocus()

    def show_folder(self, path: str) -> None:
        """Select it in the tree if it has been unfolded there; otherwise just say what it does."""
        def look(parent):
            for i in range(parent.childCount()):
                child = parent.child(i)
                if os.path.normcase(child.data(0, PATH) or "") == os.path.normcase(path):
                    return child
                found = look(child)
                if found:
                    return found
        item = look(self.tree.invisibleRootItem())
        if item:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
