"""The list of sources, and the page with everyone's faces."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QEvent, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QHBoxLayout, QWidget)

from core.language import many, tr, number
from core.config import CHECK, HEAD
from core.library import pictures
from core.people import in_order
from ui.glass import SHADOW, Glass, Menu, Over
from ui.glide import Glide
from ui.info import LOCKED
from ui.theme import CAPTION, Button, Check, Choice, font, icon, mark, paint_icon, theme

SPEC = Qt.ItemDataRole.UserRole
COUNT, GLYPH, COLOR, HIDDEN, CHOSEN = SPEC + 1, SPEC + 2, SPEC + 3, SPEC + 4, SPEC + 5
ROW, INDENT, EDGE = 36, 18, 8
INVITE, NAME_SHOWN = 440, 22              # its width, and so many letters of a name that nobody has
LOOK_MS = 120                                   # after scrolling, before those on the screen are fetched
TREE_ALPHA, TREE_DOTS = 110, (1, 2)              # the lines between what belongs together. A row is a whole number of dots
ARROW = 20                                      # kept free on every row, so that the numbers stand in line


class Sidebar(QTreeWidget):
    menu_wanted = Signal(object, QPoint)        # what the source is, and where on the screen

    def __init__(self):
        super().__init__(headerHidden=True, indentation=INDENT)
        self.setAccessibleName(tr("Kilder"))
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(200)
        Glide(self)
        self.pressed_current = False           # the last press was on the source already chosen
        self.itemClicked.connect(self._clicked)

    def add(self, parent, text: str, spec=None, count: int | None = None, glyph: str = "", color: str = ""):
        item = QTreeWidgetItem(parent, [text])
        for role, value in ((SPEC, spec), (COUNT, count), (GLYPH, glyph), (COLOR, color)):
            item.setData(0, role, value)
        item.setSizeHint(0, QSize(0, ROW))
        if spec is None:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        return item

    def _all(self, parent: QTreeWidgetItem, path: tuple = ()):
        for i in range(parent.childCount()):
            item = parent.child(i)
            here = (*path, item.text(0))
            yield here, item
            yield from self._all(item, here)

    def everything(self):
        """(names from the top, item) for all there is."""
        return self._all(self.invisibleRootItem())

    def open_paths(self) -> set[tuple]:
        """What is unfolded, by name, so that it can be again after the list is made anew."""
        return {path for path, item in self._all(self.invisibleRootItem()) if item.isExpanded()}

    def unfold_only(self, paths: set[tuple]) -> None:
        for path, item in self._all(self.invisibleRootItem()):
            item.setExpanded(path in paths)

    def add_tags(self, parent: QTreeWidgetItem, tags: list[dict]) -> None:
        """«Ferie/Italia» goes under «Ferie». Immich shows the pictures below a tag as well."""
        nodes = {(): parent}
        parts = lambda tag: tuple(p for p in tag["value"].split("/") if p) or (tag["value"],)
        for tag in sorted(tags, key=lambda x: [p.casefold() for p in parts(x)]):
            path = parts(tag)
            for n in range(1, len(path)):       # a level that is not a tag itself
                if path[:n] not in nodes:
                    nodes[path[:n]] = self.add(nodes[path[:n - 1]], path[n - 1])
            nodes[path] = self.add(nodes[path[:-1]], path[-1], ("timeline", tag["value"], {"tagId": tag["id"]}))

    def add_folders(self, parent: QTreeWidgetItem, folders: list[dict]) -> None:
        """Parents come before what lies in them. Each shows the pictures below it as well."""
        nodes: dict[str | None, QTreeWidgetItem] = {None: parent}
        for f in folders:
            nodes[f["path"]] = self.add(nodes[f["parent"]], f["name"], ("timeline", f["name"], {"folder": f["path"]}),
                                        f["count"])

    def contextMenuEvent(self, e) -> None:
        by_key = e.reason() == e.Reason.Keyboard
        item = self.currentItem() if by_key else self.itemAt(e.pos())
        if item and item.data(0, SPEC):
            self.menu_wanted.emit(item.data(0, SPEC), self.viewport().mapToGlobal(self.visualItemRect(item).bottomLeft()) if by_key else e.globalPos())

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.RightButton:
            super().mouseReleaseEvent(e)

    def _clicked(self, item: QTreeWidgetItem) -> None:
        if item.data(0, SPEC) is None:              # a heading: the whole row opens it
            item.setExpanded(not item.isExpanded())

    def drawRow(self, p: QPainter, option, index) -> None:
        t, item = theme(), self.itemFromIndex(index)
        depth, parent = 0, item.parent()
        while parent:
            depth, parent = depth + 1, parent.parent()
        r = QRect(EDGE, option.rect.top() + 1, self.viewport().width() - 2 * EDGE, option.rect.height() - 2)
        current = item is self.currentItem()
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if current or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.line if current else t.hover)
            p.drawRoundedRect(r, 6, 6)
        if current:
            p.setBrush(t.accent)
            p.drawRoundedRect(QRectF(r.left(), r.top() + 9, 3, r.height() - 18), 1.5, 1.5)
            if self.hasFocus():
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(t.text, 1.5))
                p.drawRoundedRect(QRectF(r).adjusted(1, 1, -1, -1), 6, 6)
        self._draw_lines(p, option.rect, index, depth, r.left())
        x = r.left() + 12 + max(0, depth - 1) * INDENT
        glyph = item.data(0, GLYPH)
        if glyph:
            paint_icon(p, glyph, QRectF(x, r.center().y() - 7.5, 16, 16), getattr(t, item.data(0, COLOR) or "text"))
        x += 28
        right = r.right() - 10
        if item.childCount():
            paint_icon(p, "down" if item.isExpanded() else "right", QRectF(right - 10, r.center().y() - 4.5, 10, 10),
                       t.muted)
        right -= ARROW
        count = item.data(0, COUNT)
        if count is not None:
            p.setFont(font(CAPTION))
            p.setPen(t.text if current else t.muted)
            text = number(count)
            p.drawText(QRect(x, r.top(), right - x, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)
            right -= p.fontMetrics().horizontalAdvance(text) + 8
        p.setFont(font(strong=current))
        p.setPen(t.text)
        name = p.fontMetrics().elidedText(item.text(0), Qt.TextElideMode.ElideRight, right - x)
        p.drawText(QRect(x, r.top(), right - x, r.height()), Qt.AlignmentFlag.AlignVCenter, name)
        p.restore()

    def _draw_lines(self, p: QPainter, row: QRect, index, depth: int, left: int) -> None:
        """Dotted lines from what lies below something to what it lies below. From the icon of a heading, or the first letter."""
        color = QColor(theme().muted)
        color.setAlpha(TREE_ALPHA)
        pen = QPen(color, 1, c=Qt.PenCapStyle.FlatCap)
        pen.setDashPattern(TREE_DOTS)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(pen)
        middle, own = row.top() + row.height() // 2, True
        for level in range(depth, 0, -1):
            x = left + (20 if level == 1 else 44 + (level - 2) * INDENT)
            more = index.row() < index.model().rowCount(index.parent()) - 1
            if own:
                p.drawLine(x, middle, left + 34 + (level - 1) * INDENT, middle)
            if own or more:
                p.drawLine(x, row.top(), x, row.bottom() if more else middle)
            index, own = index.parent(), False
        p.restore()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.RightButton:        # its menu comes, and it is not opened
            return
        item = self.itemAt(e.position().toPoint())
        self.pressed_current = item is not None and item is self.currentItem()
        if item and item.data(0, SPEC) and item.childCount() and e.position().x() > self.viewport().width() - 40:
            item.setExpanded(not item.isExpanded())     # the arrow of a year, or of the people
            return
        super().mousePressEvent(e)


class _FaceDelegate(QStyledItemDelegate):
    SIZE = QSize(136, 174)
    FACE = 96

    def __init__(self, thumbs, parent):
        super().__init__(parent)
        self.thumbs = thumbs

    def sizeHint(self, _option, _index) -> QSize:
        return self.SIZE

    def paint(self, p: QPainter, option, index) -> None:
        t, r = theme(), option.rect
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        focus = option.state & QStyle.StateFlag.State_HasFocus
        over, chosen = option.state & QStyle.StateFlag.State_MouseOver, index.data(CHOSEN)
        if over or focus or chosen:
            p.setPen(QPen(t.accent, 2) if focus or chosen else Qt.PenStyle.NoPen)
            p.setBrush(t.hover)
            p.drawRoundedRect(r.adjusted(3, 3, -3, -3), 8, 8)
        circle = QRectF(r.center().x() - self.FACE / 2, r.top() + 14, self.FACE, self.FACE)
        path = QPainterPath()
        path.addEllipse(circle)
        if index.data(HIDDEN):
            p.setOpacity(.45)
        pm = self.thumbs.get(index.data(SPEC)[0])
        p.setClipPath(path)
        p.fillRect(circle, t.placeholder)
        if pm:
            side = min(pm.width(), pm.height())
            p.drawPixmap(circle, pm, QRectF((pm.width() - side) / 2, (pm.height() - side) / 2, side, side))
        p.setClipping(False)
        p.setFont(font())
        name = index.data()
        p.setPen(t.text if name else t.accent)
        box = QRect(r.left() + 8, int(circle.bottom()) + 8, r.width() - 16, 24)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter,
                   p.fontMetrics().elidedText(name or tr("Legg til navn"), Qt.TextElideMode.ElideRight, box.width()))
        count = index.data(COUNT)
        if count is not None:
            p.setFont(font(CAPTION))
            p.setPen(t.muted)
            p.drawText(box.translated(0, 20), Qt.AlignmentFlag.AlignCenter,
                       pictures(count))
        if over or focus or chosen or self.parent().choosing:
            tick = QRectF(self.tick(r))
            p.setOpacity(1)
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(t.accent if chosen else QColor(0, 0, 0, 90))
            p.drawEllipse(tick)
            if chosen:
                paint_icon(p, "check", tick.adjusted(5, 5, -5, -5), t.on_accent)
        p.restore()

    @staticmethod
    def tick(r: QRect) -> QRect:
        return QRect(r.left() + 11, r.top() + 11, CHECK, CHECK)


class Faces(QListWidget):
    """Qt cannot leave room before the first one, so these stop below the bar instead of passing under it."""
    glow = None                                     # what the bar shows then: the colours of the pictures last seen
    pressed, held = QPoint(), Qt.KeyboardModifier.NoModifier
    choosing = False                                # some are chosen: a click chooses one more, or lets it go
    chosen = Signal(QListWidgetItem)                # with the keyboard
    everyone, nobody = Signal(), Signal()

    def mousePressEvent(self, e) -> None:
        self.pressed, self.held = e.position().toPoint(), e.modifiers()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.mousePressEvent(e)                     # two quick clicks

    def on_tick(self, item) -> bool:
        return _FaceDelegate.tick(self.visualItemRect(item)).adjusted(-8, -8, 8, 8).contains(self.pressed)

    def _own(self, e):
        """What a key does here, before the window gets it."""
        plain = not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if e.key() == Qt.Key.Key_Space and plain and self.currentItem():
            return lambda: self.chosen.emit(self.currentItem())
        if e.key() == Qt.Key.Key_Escape and plain and self.choosing:
            return self.nobody.emit
        return self.everyone.emit if e.key() == Qt.Key.Key_A and e.modifiers() == Qt.KeyboardModifier.ControlModifier else None

    def event(self, e) -> bool:
        if e.type() == e.Type.ShortcutOverride and self._own(e):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        slot = self._own(e)
        slot() if slot else super().keyPressEvent(e)

    def on_name(self, item) -> bool:
        """Whether the mouse was last pressed on the words below the face."""
        area = self.visualItemRect(item)
        return area.contains(self.pressed) and self.pressed.y() > area.top() + 14 + _FaceDelegate.FACE

    def set_pads(self, top: int, bottom: int) -> None:
        self.setViewportMargins(0, top + 8, 0, bottom)

    def behind(self, _area: QRect):
        return self.glow


class _Invite(QWidget):
    """In the middle of the page while there are no faces to show."""

    def __init__(self, page: QWidget, glyph: str = "people"):
        super().__init__(page)
        self._glyph = glyph
        self.sign, self.title, self.text, self.act = QLabel(), QLabel(), QLabel(wordWrap=True), QPushButton()
        self.title.setProperty("title", True)
        self.text.setProperty("muted", True)
        self.act.setProperty("kind", "primary")
        self.setFixedWidth(INVITE)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        for w in (self.sign, self.title, self.text, self.act):
            if isinstance(w, QLabel):
                w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter if w is self.act else Qt.AlignmentFlag(0))
        lay.insertSpacing(3, 8)
        self.restyle()
        self.hide()

    def restyle(self) -> None:
        self.sign.setPixmap(icon(self._glyph, theme().muted, 40).pixmap(QSize(40, 40)))

    def tell(self, title: str, text: str, action: str) -> None:
        self.title.setText(title)
        self.text.setText(text)
        self.act.setText(action)
        self.act.setVisible(bool(action))

    def place(self) -> None:
        page = self.parentWidget()
        high = self.layout().totalHeightForWidth(self.width())
        self.setGeometry((page.width() - self.width()) // 2, max(HEAD + 40, (page.height() - high) // 2 - 20), self.width(), high)
        self.raise_()


class PeoplePage(QWidget):
    chosen = Signal(str, str)                       # person id, name
    counts_wanted = Signal(list)                    # person ids
    sorted_by = Signal(str)                         # "count" or "name"
    naming = Signal(str, str)                       # person id, and the name they have
    filming = Signal(str, str)                     # a person, and the name
    hiding = Signal(list, bool)                     # person ids
    joining = Signal(list)                          # person ids
    together = Signal(list, list)                   # person ids, names
    pressed = Signal()                              # the button that goes with what is said about the search for faces

    def __init__(self, thumbs, by: str):
        super().__init__()
        self.setProperty("canvas", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.thumbs = thumbs
        title = QLabel(tr("Personer"))
        title.setProperty("title", True)
        self.title, self.chosen_ones, self._from = title, {}, ""       # id -> name, and where a row of them starts
        self.b_show = Button("photos", tr("&Vis bildene"), slot=self._show_chosen, kind="primary")
        self.b_hide = Button("hide", tr("&Skjul"), slot=self._hide_chosen)
        self.b_name = Button("edit", tr("&Endre navn …"), slot=self._name_chosen)
        self.b_join = Button("people", tr("S&lå sammen …"), slot=lambda: self.joining.emit(list(self.chosen_ones)))
        self.b_none = Button("close", tip=tr("Fjern alle valg (Esc)"), slot=self._choose_nobody)
        self.count = QLabel("")
        self.count.setProperty("muted", True)
        self.count.setContentsMargins(0, 7, 0, 0)
        self.filter = QLineEdit(placeholderText=tr("Finn person"), clearButtonEnabled=True)
        self.filter.setFixedWidth(240)
        self.filter.setAccessibleName(tr("Finn person"))
        self.filter.textChanged.connect(self._filter)
        self.people: list[dict] = []                # as the server sorts them: most pictures first, after favourites
        self.counts: dict[str, int] = {}
        self._counts_old = True
        self.order = Choice()
        self.order.addItems([tr("Flest bilder"), tr("Navn")])
        self.order.set_glyphs("photos", "letters")
        self.order.setMinimumWidth(160)
        self.order.setAccessibleName(tr("Sorter etter"))
        self.order.setCurrentIndex(int(by == "name"))
        self.order.currentIndexChanged.connect(self._reorder)
        self.list = Faces()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        Glide(self.list)
        self.list.setItemDelegate(_FaceDelegate(thumbs, self.list))
        self.list.setAccessibleName(tr("Personer"))
        self.list.itemClicked.connect(self._clicked)
        self._look = QTimer(self, singleShot=True, interval=LOOK_MS)
        self._look.timeout.connect(self._fetch_seen)
        self.list.verticalScrollBar().valueChanged.connect(lambda _v: self._look.start())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.local = False                          # the names are kept on this PC
        self.locked = False                         # they are in Immich, and nothing is to be changed there
        self.hidden = Check("")
        self.hidden.toggled.connect(self._show_hidden)
        self.hidden.hide()
        self.note, self.act = QLabel(wordWrap=True), QPushButton()
        self.note.setProperty("muted", True)
        self.act.clicked.connect(self.pressed)
        self.invite = _Invite(self)
        self.invite.act.clicked.connect(self.pressed)
        self.nobody = _Invite(self, "search")       # nobody has the name that is typed
        self.nobody.title.setTextFormat(Qt.TextFormat.PlainText)
        self.nobody.title.setWordWrap(True)
        self.nobody.act.clicked.connect(self._show_others)
        self.list.itemActivated.connect(lambda item: self._show_chosen() if self.chosen_ones else self._choose(item))
        self.list.chosen.connect(self._turn)
        self.list.everyone.connect(self._choose_everyone)
        self.list.nobody.connect(self._choose_nobody)
        thumbs.ready.connect(lambda key: key.startswith("person-") and self.list.viewport().update())
        self._head = QHBoxLayout()
        self._head.setContentsMargins(20, 5, 12, 5)
        self._head.addStrut(HEAD)
        self._head.setSpacing(10)
        self._head.addWidget(title)
        self._head.addWidget(self.count)
        for b in (self.b_show, self.b_name, self.b_join, self.b_hide, self.b_none):
            self._head.addWidget(b)
        self._head.addStretch()
        for w in (self.hidden, self.order, self.filter):
            self._head.addWidget(w)                  # _arrange_head gives them a row of their own when the head is narrow
        self._head2 = QHBoxLayout()                   # the search, the sorting and «Vis skjulte» when the head is narrow
        self._head2.setContentsMargins(20, 0, 12, 6)
        self._head2.setSpacing(10)
        self._head2.addStretch()
        self._head2_on = False
        self.notice = QWidget()
        row = QHBoxLayout(self.notice)
        row.setContentsMargins(20, 0, 12, 10)
        row.setSpacing(12)
        row.addWidget(self.note, 1)
        row.addWidget(self.act)
        self.notice.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.list, 1)
        self.bar = Glass(self, self.list.behind)
        self.bar.installEventFilter(self)            # the bar is what decides how wide the head has to be
        inside = QVBoxLayout(self.bar)
        inside.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        inside.setSpacing(0)
        inside.addLayout(self._head)
        inside.addLayout(self._head2)
        inside.addWidget(self.notice)
        self.wall, self.over = self.list, Over(self, self.list, self.bar)

    def fill(self, people: list[dict], local: bool = False) -> None:
        """local: they come with their numbers, and some have no name yet or are hidden."""
        self.people, self._counts_old, self.local = people, not local, local
        self.chosen_ones = {p["id"]: p["name"] for p in people if p["id"] in self.chosen_ones}
        if local:
            self.counts = {p["id"]: p["count"] for p in people}
        away = sum(p["isHidden"] for p in people)
        self.hidden.setText(tr("Vis s&kjulte ({n})", n=number(away)))
        if not away:
            self.hidden.setChecked(False)
        self.count.setText(tr("{n} med navn", n=number(sum(bool(p["name"]) and not p["isHidden"] for p in people))))
        self._arrange()
        self._tell()
        if self.isVisible():
            self.fetch_faces()

    def set_counts(self, counts: dict[str, int]) -> None:
        before, self.counts = self.counts, counts
        if any(counts.get(p["id"]) != before.get(p["id"]) for p in self.people if not p["isHidden"]):
            return self._arrange()
        for item in map(self.list.item, range(self.list.count())):      # the order is the same, and everyone stays where they are
            if (n := counts.get(item.data(SPEC)[1])) != item.data(COUNT):
                item.setData(COUNT, n)

    def sort_by(self, by: str) -> None:
        """Chosen somewhere else."""
        self.order.setCurrentIndex(int(by == "name"))

    def _reorder(self, index: int) -> None:
        self.sorted_by.emit("name" if index else "count")
        self._arrange()
        self.list.scrollToTop()

    def _arrange(self) -> None:
        self._look.start()
        people = in_order(self.people, "name" if self.order.currentIndex() else "count", self.counts)
        place, now = self.list.verticalScrollBar().value(), self.list.currentItem()
        current = now.data(SPEC) if now else None
        self.list.clear()
        for person in people:
            if person["isHidden"] and not self.hidden.isChecked():
                continue
            item = QListWidgetItem(person["name"], self.list)
            item.setData(SPEC, ("person-" + person["id"], person["id"]))
            item.setData(COUNT, self.counts.get(person["id"]))
            item.setData(HIDDEN, person["isHidden"])
            self._mark(item)
            if item.data(SPEC) == current:
                self.list.setCurrentItem(item)
        self._filter()
        self.list.doItemsLayout()
        self.list.verticalScrollBar().setValue(place)

    def _show_hidden(self, on: bool) -> None:
        self._arrange()
        self._look.start()

    def lock(self, locked: bool) -> None:
        self.locked = locked
        for b in (self.b_name, self.b_join, self.b_hide):
            b.setEnabled(not locked)
            b.setToolTip(LOCKED if locked else "")

    def fetch_faces(self) -> None:
        self._look.start()
        if self._counts_old and self.people:
            self._counts_old = False
            self.counts_wanted.emit([p["id"] for p in self.people if not p["isHidden"]])

    def _fetch_seen(self) -> None:
        """There can be thousands of them: those on the screen, and then the ones a page further on."""
        if not self.isVisible():
            return
        seen = self.list.viewport().rect()
        near = [(i, box) for i in self._shown() if (box := self.list.visualItemRect(i)).intersects(seen.adjusted(0, 0, 0, seen.height()))]
        here = [i for i, box in near if box.intersects(seen)]
        self.thumbs.want([(key, "person", ident) for key, ident in (i.data(SPEC) for i in here + [i for i, _b in near if i not in here])],
                         replace=False)
        unknown = [i.data(SPEC)[1] for i in here if i.data(HIDDEN) and i.data(COUNT) is None]
        if unknown and not self.local:
            self.counts_wanted.emit(unknown)

    def _filter(self) -> None:
        self._look.start()                      # others are on the screen now
        text = self.filter.text().strip().casefold()
        for i in range(self.list.count()):
            self.list.item(i).setHidden(text not in self.list.item(i).text().casefold())
        self._tell_nobody()

    def _away_too(self) -> int:
        """How many of the hidden ones have the name that is typed, while they are not shown."""
        text = self.filter.text().strip().casefold()
        return 0 if self.hidden.isChecked() else sum(p["isHidden"] and text in p["name"].casefold() for p in self.people)

    def _tell_nobody(self) -> None:
        text = self.filter.text().strip()
        nobody = bool(self.people and text and not self._shown())
        if nobody:
            away, short = self._away_too(), text if len(text) <= NAME_SHOWN else text[:NAME_SHOWN].rstrip() + "…"
            self.nobody.tell(tr("Fant ingen med navnet «{name}»", name=short),
                             many(away, "1 skjult person har dette navnet.", "{n} skjulte personer har dette navnet.") if away else tr("Kanskje det er skrevet på en annen måte."),
                             tr("Vis &dem") if away > 1 else tr("Vis &personen") if away else tr("Vis &alle"))
            self.nobody.place()
        self.nobody.setVisible(nobody)

    def _show_others(self) -> None:
        """The hidden ones with this name, or everyone again."""
        if self._away_too():
            self.hidden.setChecked(True)
        else:
            self.filter.clear()
        self.filter.setFocus()

    # ---- names on this PC
    def tell(self, note: str, action: str, title: str = "") -> None:
        """How the search for faces is doing, and what the button does. title: over the note while there is nobody to show."""
        self._note = note, action, title
        self._tell()

    _note = "", "", ""

    def _tell(self) -> None:
        (note, action, title), empty = self._note, not self.people
        self.note.setText(note)
        self.act.setText(action)
        self.act.setVisible(bool(action))
        self.notice.setVisible(self.local and bool(note) and not empty)
        self._show_head()
        self.invite.tell(title, note, action)
        self.invite.setVisible(self.local and bool(title) and empty)
        self.invite.place()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._look.start()
        self.invite.place()
        self.nobody.place()
        self._arrange_head()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._arrange_head()

    def eventFilter(self, w, e) -> bool:
        if w is self.bar and e.type() == QEvent.Type.Resize:
            self._arrange_head()                     # the bar gets its width from the page, after the page has resized
        return False

    def _arrange_head(self) -> None:
        """The search, the sorting and «Vis skjulte» get a row of their own when the head is too narrow for them all."""
        wide = [w for w in (self.title, self.count, self.b_show, self.b_name, self.b_join, self.b_hide, self.b_none) if not w.isHidden()]
        narrow = [w for w in (self.hidden, self.order, self.filter) if not w.isHidden()]
        # a widget with a fixed width cannot give way, so it counts for all of it
        need = HEAD + 32 + 10 * max(len(wide) + len(narrow) - 1, 0) + sum(max(w.sizeHint().width(), w.minimumSize().width()) for w in wide + narrow)
        second = need + 2 * SHADOW > self.bar.width()      # the glass keeps SHADOW of its width for the shadow
        if second != self._head2_on:
            self._head2_on = second
            for w in (self.hidden, self.order, self.filter):
                (self._head2 if second else self._head).addWidget(w)

    def restyle(self) -> None:
        self.invite.restyle()
        self.nobody.restyle()

    # ---- choosing several
    def _show_head(self) -> None:
        """What can be done with the chosen ones takes the place of the rest while there are any. The search stays: it finds the next one."""
        n, some = len(self.chosen_ones), not (self.local and not self.people)       # some: something to count, sort or find
        self.title.setText(many(n, "1 valgt", "{n} valgt") if n else tr("Personer"))
        self.b_show.setText(tr("&Vis bilder med alle") if n > 1 else tr("&Vis bildene"))
        self.b_hide.setText(tr("Ikke &skjul lenger") if n and not self._to_hide() else tr("&Skjul"))
        for w, on in ((self.count, some and not n), (self.order, some and not n), (self.filter, some), (self.hidden, not n and any(p["isHidden"] for p in self.people)),
                      (self.b_show, n), (self.b_name, n == 1), (self.b_join, n > 1), (self.b_hide, n), (self.b_none, n)):
            w.setVisible(bool(on))
        if self.list.choosing != bool(n):
            self.list.choosing = bool(n)
            self.list.viewport().update()
        self._arrange_head()

    def _mark(self, item: QListWidgetItem) -> None:
        on, name = item.data(SPEC)[1] in self.chosen_ones, item.text() or tr("Uten navn")
        item.setData(CHOSEN, on)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, tr("{name}, valgt", name=name) if on else name)

    def _put(self, items, on: bool) -> None:
        for item in items:
            ident = item.data(SPEC)[1]
            if on:
                self.chosen_ones[ident] = item.text()
            else:
                self.chosen_ones.pop(ident, None)
            self._mark(item)
        self._show_head()

    def _shown(self) -> list[QListWidgetItem]:
        return [i for i in map(self.list.item, range(self.list.count())) if not i.isHidden()]

    def _turn(self, item: QListWidgetItem, row: bool = False) -> None:
        """row: everyone from the last one to this one."""
        shown = self._shown()
        start = next((n for n, i in enumerate(shown) if i.data(SPEC)[1] == self._from), None) if row and self.chosen_ones else None
        if start is None:
            self._from = item.data(SPEC)[1]
            return self._put([item], self._from not in self.chosen_ones)
        a, b = sorted((start, shown.index(item)))
        self._put(shown[a:b + 1], True)

    def _choose_everyone(self) -> None:
        self._put(self._shown(), True)

    def _choose_nobody(self) -> None:
        self.chosen_ones = {}
        for item in map(self.list.item, range(self.list.count())):
            self._mark(item)
        self._show_head()
        if self.list.isVisible():               # or the keys would stop working among the pictures
            self.list.setFocus()

    def _show_chosen(self) -> None:
        names = [name or tr("Uten navn") for name in self.chosen_ones.values()]
        if names[1:]:
            self.together.emit(list(self.chosen_ones), names)
        elif names:
            self.chosen.emit(next(iter(self.chosen_ones)), names[0])

    def _to_hide(self) -> list[str]:
        return [p["id"] for p in self.people if p["id"] in self.chosen_ones and not p["isHidden"]]

    def _name_chosen(self) -> None:
        [(ident, name)] = self.chosen_ones.items()
        self.naming.emit(ident, name)

    def _hide_chosen(self) -> None:
        """Those that are hidden already stay as they are, also when it is undone."""
        away = self._to_hide()
        idents = away or list(self.chosen_ones)
        self._choose_nobody()
        self.hiding.emit(idents, bool(away))

    def _clicked(self, item: QListWidgetItem) -> None:
        keys = self.list.held & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        if keys or self.chosen_ones or self.list.on_tick(item):
            return self._turn(item, bool(keys & Qt.KeyboardModifier.ShiftModifier))
        if self.local and not item.text() and self.list.on_name(item):
            return self.naming.emit(item.data(SPEC)[1], "")
        self._choose(item)

    def keyPressEvent(self, e) -> None:
        item = self.list.currentItem()
        if e.key() == Qt.Key.Key_F2 and item:
            return self.naming.emit(item.data(SPEC)[1], item.text())
        super().keyPressEvent(e)

    def _menu(self, at: QPoint) -> None:
        item = self.list.itemAt(at) or self.list.currentItem()
        if item is None:
            return
        if item.data(SPEC)[1] in self.chosen_ones:
            menu = Menu(self)
            mark(menu.addAction(self.b_show.text(), self._show_chosen), "photos")
            own = [mark(menu.addAction(self.b_join.text(), self.b_join.click), "people") if len(self.chosen_ones) > 1 else
                   mark(menu.addAction(self.b_name.text(), self._name_chosen), "edit"),
                   mark(menu.addAction(self.b_hide.text(), self._hide_chosen), "hide" if self._to_hide() else "people")]
            self._only_unlocked(menu, own)
            mark(menu.addAction(tr("&Fjern alle valg"), self._choose_nobody), "check")
            menu.exec(self.list.viewport().mapToGlobal(at))
            return menu.deleteLater()
        ident, name, away, menu = item.data(SPEC)[1], item.text(), item.data(HIDDEN), Menu(self)
        mark(menu.addAction(tr("&Vis bildene"), lambda: self._choose(item)), "photos")
        mark(menu.addAction(tr("Ve&lg flere"), lambda: self._turn(item)), "check")
        self._own_menu(menu, ident, name, away)
        menu.exec(self.list.viewport().mapToGlobal(at))
        menu.deleteLater()

    def _own_menu(self, menu: Menu, ident: str, name: str, away: bool) -> None:
        mark(menu.addAction(tr("Lag &ansiktsfilm …"), lambda: self.filming.emit(ident, name)), "movie")
        self._only_unlocked(menu, [
            mark(menu.addAction(tr("&Endre navn …") if name else tr("&Legg til navn …"), lambda: self.naming.emit(ident, name)), "edit" if name else "add_person"),
            mark(menu.addAction(tr("Ikke &skjul lenger") if away else tr("&Skjul"), lambda: self.hiding.emit([ident], not away)), "people" if away else "hide")])

    def _only_unlocked(self, menu: Menu, actions: list) -> None:
        menu.setToolTipsVisible(self.locked)
        for a in actions:
            a.setEnabled(not self.locked)
            if self.locked:
                a.setToolTip(LOCKED)

    def _choose(self, item: QListWidgetItem) -> None:
        self.chosen.emit(item.data(SPEC)[1], item.text() or tr("Uten navn"))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.fetch_faces()
