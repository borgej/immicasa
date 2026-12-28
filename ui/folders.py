"""Choosing between this PC and Immich, and which folders on the PC to include."""

from __future__ import annotations

import ctypes
import os
import string
import threading

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, QStandardPaths, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core.language import many, tr
from core import scanner
from core.config import DIALOG_MARGINS
from core.catalog import ALWAYS, NEVER, ONCE, Catalog
from core.library import pictures
from ui.glass import Dialog
from ui.activity import ActivityLine
from ui.glide import Glide
from ui.theme import Button, ShortLabel, font, icon, paint_icon, theme, signed

PATH, LISTED, BOX = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2
KEPT_UP = tr("Nye bilder dukker opp av seg selv. Uten krysset hentes bildene inn nå, og mappen sjekkes ikke igjen. (Shift+Mellomrom)")
WORDS = {ALWAYS: tr("Er med, og nye bilder dukker opp av seg selv"), ONCE: tr("Er med, men sjekkes ikke for nye bilder"), NEVER: tr("Er ikke med")}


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


class FolderRows(QStyledItemDelegate):
    """A box to tick at the folder, for whether it is included, and one at the right, for whether new pictures turn up by themselves."""
    BOX = 18

    def boxes(self, rect: QRectF, column: int) -> QRectF:
        x = rect.x() + 4 if column == 0 else rect.center().x() - self.BOX / 2
        return QRectF(x, rect.center().y() - self.BOX / 2, self.BOX, self.BOX)

    def paint(self, p, option, index) -> None:
        state, t = index.data(BOX), theme()
        first = index.column() == 0
        self.initStyleOption(option, index)
        option.text, icon_ = "", QIcon(option.icon)
        option.icon = QIcon()
        option.features &= ~option.ViewItemFeature.HasDecoration
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, option.widget)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect)
        if state is not None:
            box, on = self.boxes(rect, index.column()), state != Qt.CheckState.Unchecked.value
            p.setPen(QPen(t.accent if on else t.edge, 1))
            p.setBrush(t.accent if on else t.canvas)
            p.drawRoundedRect(box, 4, 4)
            if on:
                paint_icon(p, "check" if state == Qt.CheckState.Checked.value else "minus", box.adjusted(3, 3, -3, -3), t.on_accent)
        if first:
            left = rect.x() + 4 + (self.BOX + 10 if state is not None else 0)
            if state is not None:
                icon_.paint(p, QRectF(left, rect.center().y() - 8, 16, 16).toRect())
                left += 26
            room = QRectF(left, rect.y(), rect.right() - left - 4, rect.height())
            p.setPen(index.data(Qt.ItemDataRole.ForegroundRole).color() if index.data(Qt.ItemDataRole.ForegroundRole) else t.muted)
            p.drawText(room, Qt.AlignmentFlag.AlignVCenter, option.fontMetrics.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideMiddle, int(room.width())))
        p.restore()


class FolderTree(QTreeWidget):
    """The space bar ticks the first box, and with Shift the other one."""
    ticked = Signal(object, int)                # the folder, and which box

    def __init__(self):
        super().__init__(columnCount=2)
        self.rows = FolderRows(self)
        self.setItemDelegate(self.rows)

    def _box_at(self, pos) -> tuple[QTreeWidgetItem, int] | None:
        index = self.indexAt(pos)
        if not index.isValid() or index.data(BOX) is None:
            return None
        rect = QRectF(self.visualRect(index))
        hit = rect if index.column() else self.rows.boxes(rect, 0).adjusted(-4, -7, 5, 7)       # all of the narrow column
        return (self.itemFromIndex(index), index.column()) if hit.contains(QPointF(pos)) else None

    def mousePressEvent(self, e) -> None:
        self._pressed = self._box_at(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else None
        if self._pressed:
            return self.setCurrentItem(self._pressed[0])
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        was, self._pressed = getattr(self, "_pressed", None), None
        if was:
            if self._box_at(e.position().toPoint()) == was:
                self.ticked.emit(*was)
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.mousePressEvent(e) if self._box_at(e.position().toPoint()) else super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e) -> None:
        item = self.currentItem()
        if e.key() == Qt.Key.Key_Space and item:
            column = int(bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            if item.data(column, BOX) is not None:
                self.ticked.emit(item, column)
            return
        super().keyPressEvent(e)


class FolderDialog(Dialog):
    """Each folder has a box: it is included, and so are those below it until they are told otherwise. The tree is unfolded
    down to all that have been given an answer. The answer is in `modes`."""

    def __init__(self, parent, modes: dict[str, str], tasks):
        super().__init__(parent)
        self.tasks = tasks
        self.modes = dict(modes)
        self._kept: dict[str, dict[str, str]] = {}      # what was answered in a folder before its box was clicked
        self._shown = False                     # the first of those that are included has been found, or the user has gone elsewhere
        self.setWindowTitle(tr("Mapper på PC-en"))
        self.resize(720, 640)
        title = QLabel(tr("Hvilke mapper skal være med?"))
        title.setProperty("title", True)
        note = QLabel(tr("Kryss av mappene du vil ha med. Undermappene følger med, til du tar bort krysset på dem. Bildene flyttes ikke og endres ikke."),
                      wordWrap=True)
        note.setProperty("muted", True)
        self.tree = FolderTree()
        Glide(self.tree)
        self.tree.setProperty("framed", True)
        self.tree.setAccessibleName(tr("Mapper"))
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setHeaderLabels([tr("Mappe"), tr("Hold oppdatert")])
        head = self.tree.header()
        head.setSectionsClickable(False)
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        head.resizeSection(1, head.fontMetrics().horizontalAdvance(tr("Hold oppdatert")) + 36)
        self.tree.headerItem().setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
        self.tree.headerItem().setToolTip(1, KEPT_UP)
        self.tree.itemExpanded.connect(self._list)
        self.tree.ticked.connect(self._tick)
        self.said = QLabel(wordWrap=True)
        self.said.setProperty("muted", True)
        ok = QPushButton(tr("&Lagre og søk"), default=True)
        ok.setProperty("kind", "primary")
        signed(ok, "save")
        ok.clicked.connect(self.accept)
        cancel = signed(QPushButton(tr("&Avbryt")), "close")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.said, 1)
        buttons.addSpacing(16)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(note)
        lay.addSpacing(8)
        lay.addWidget(self.tree, 1)
        lay.addSpacing(8)
        lay.addLayout(buttons)
        root, places = self.tree.invisibleRootItem(), disks()
        for path, text in places:
            self._add(root, path, text)
        self._sought = {p: self._nearest(p, [q for q, _ in places]) for p in self.modes}       # which place each is unfolded in
        for path, place in self._sought.items():
            if place is None and self.modes[path] != NEVER:     # a disk or a network folder that is not there now
                self._add(root, path, path)
        self._changed()
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.itemPressed.connect(self._taken_over)
        self.tree.verticalScrollBar().sliderPressed.connect(self._taken_over)
        self.tree.installEventFilter(self)
        self.tree.viewport().installEventFilter(self)
        self._unfold(root)
        self.tree.setFocus()

    def _taken_over(self, *_args) -> None:
        self._shown = True

    def eventFilter(self, o, e) -> bool:
        if e.type() in (QEvent.Type.KeyPress, QEvent.Type.Wheel):       # not moved away from where the user has gone
            self._shown = True
        return super().eventFilter(o, e)

    def _lost(self, path: str, there: list[str]) -> list[str]:
        """Those that are included below here, but not in any of the folders that are there: moved, or hidden. So that they can be taken away."""
        known = {os.path.normcase(p) for p in there}
        gone = [p for p, m in self.modes.items() if m != NEVER and scanner.within(p, path) and not scanner.within(path, p)
                and os.path.normcase(os.path.join(path, os.path.relpath(p, path).split(os.sep)[0])) not in known]
        return [p for p in gone if not any(q != p and scanner.within(p, q) for q in gone)]

    @staticmethod
    def _nearest(path: str, places: list[str]) -> str | None:
        return max((q for q in places if scanner.within(path, q)), key=len, default=None)

    def _add(self, parent, path: str, text: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [text])
        item.setData(0, PATH, path)
        item.setToolTip(0, path)
        item.setSizeHint(0, QSize(0, 34))
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _unfold(self, parent: QTreeWidgetItem) -> None:
        """Down to those that have been given an answer, as the folders above them come."""
        for i in range(parent.childCount()):
            item = parent.child(i)
            path = item.data(0, PATH)
            if not path:
                continue
            top = item
            while top.parent():
                top = top.parent()
            here = [p for p, place in self._sought.items() if place == top.data(0, PATH) and scanner.within(p, path)]
            if any(not scanner.within(path, p) for p in here):
                item.setExpanded(True)
            if not self._shown and any(self.modes.get(p, NEVER) != NEVER and scanner.within(path, p) for p in here):
                self._shown = True
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item, QTreeWidget.ScrollHint.PositionAtCenter)

    def _list(self, item: QTreeWidgetItem) -> None:
        """In the background: a sleeping disk or a network share can take many seconds."""
        if item.data(0, LISTED):
            return
        item.setData(0, LISTED, True)
        item.takeChildren()                     # from a time it could not be opened
        wait = QTreeWidgetItem(item, [tr("Henter …")])
        wait.setFlags(Qt.ItemFlag.NoItemFlags)
        path = item.data(0, PATH)

        def done(paths):
            try:
                item.takeChildren()
                for p in sorted([*paths, *self._lost(path, paths)], key=str.casefold):
                    self._add(item, p, os.path.relpath(p, path))
                if not item.childCount():
                    item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
                self._mark(item)
                self._unfold(item)
            except RuntimeError:                # the window was closed meanwhile
                pass

        def failed(_exc):
            try:
                wait.setText(0, tr("Mappen kan ikke åpnes"))
                item.setData(0, LISTED, False)
                for p in self._lost(path, []):
                    self._add(item, p, os.path.relpath(p, path))
                self._mark(item)
                self._unfold(item)
            except RuntimeError:
                pass
        self.tasks.run(lambda: subfolders(path), done, failed, quiet=True)

    def _mark(self, parent: QTreeWidgetItem) -> None:
        """Ticks the boxes."""
        t, on = theme(), Qt.CheckState
        for i in range(parent.childCount()):
            item = parent.child(i)
            path = item.data(0, PATH)
            if not path:
                continue
            mode = Catalog.mode_of(path, self.modes)
            below = {m for p, m in self.modes.items() if m != NEVER and scanner.within(p, path)}
            state = on.Checked if mode != NEVER else on.PartiallyChecked if below else on.Unchecked
            item.setData(0, BOX, state.value)
            item.setData(1, BOX, None if mode == NEVER else (on.Checked if mode == ALWAYS else on.Unchecked).value)
            item.setData(0, Qt.ItemDataRole.AccessibleDescriptionRole, tr("Bare noe under mappen er med") if state == on.PartiallyChecked else WORDS[mode])
            item.setToolTip(1, "" if mode == NEVER else KEPT_UP)
            item.setData(1, Qt.ItemDataRole.AccessibleTextRole, "" if mode == NEVER else tr("Hold oppdatert"))
            item.setData(1, Qt.ItemDataRole.AccessibleDescriptionRole, "" if mode == NEVER else WORDS[mode])
            item.setForeground(0, t.text)
            item.setIcon(0, icon("folder", t.muted if state == on.Unchecked else t.accent))
            self._mark(item)

    def restyle(self) -> None:
        """The theme changed while this is open."""
        self._mark(self.tree.invisibleRootItem())

    def _changed(self) -> None:
        self._mark(self.tree.invisibleRootItem())
        tops = [m for m in self.modes.values() if m != NEVER]
        once = tops.count(ONCE)
        self.said.setText(" ".join(filter(None, (many(len(tops), "1 mappe er med.", "{n} mapper er med.") if tops else tr("Ingen mapper er med."),
                                                 many(once, "1 av dem sjekkes ikke for nye bilder.", "{n} av dem sjekkes ikke for nye bilder.") if once else ""))))

    def _tick(self, item: QTreeWidgetItem, column: int) -> None:
        self._shown = True
        path, mode = item.data(0, PATH), Catalog.mode_of(item.data(0, PATH), self.modes)
        if column:
            self.keep_up(path, mode == ONCE)
        else:
            self._turn(path, mode)

    def _turn(self, path: str, mode: str) -> None:
        """A click on the box. One too many is not to cost the answers below: when it is empty, the next one brings them back."""
        now = {p: m for p, m in self.modes.items() if scanner.within(p, path)}
        if mode != NEVER or any(m != NEVER for m in now.values()):
            if path not in self._kept or any(not scanner.within(path, p) for p in now):
                self._kept[path] = now
            return self.choose(path, ALWAYS if mode == NEVER else NEVER)
        was = self._kept.pop(path, {})
        self.choose(path, ALWAYS)
        if any(m != NEVER for m in was.values()):
            self.modes = {p: m for p, m in self.modes.items() if not scanner.within(p, path)}
        self.modes |= was
        self._changed()

    def choose(self, path: str, mode: str) -> None:
        """Answers for the folders below go away: the folder and all in it do the same."""
        if not path:
            return
        self.modes = {p: m for p, m in self.modes.items() if not scanner.within(p, path)}
        if Catalog.mode_of(path, self.modes) != mode:
            self.modes[path] = mode
        self._changed()

    def keep_up(self, path: str, on: bool) -> None:
        """Whether new pictures turn up by themselves. Those below that are left out stay so."""
        mode = ALWAYS if on else ONCE
        self.modes = {p: mode if m != NEVER and scanner.within(p, path) else m for p, m in self.modes.items()}
        if Catalog.mode_of(path, self.modes) != mode:
            self.modes[path] = mode
        self._changed()
