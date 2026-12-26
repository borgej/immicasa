"""The list of sources, and the page with everyone's faces."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QHBoxLayout, QWidget)

from core.language import many, tr, number
from core.config import HEAD
from core.library import pictures
from core.people import in_order
from ui.glass import SHADOW, Glass, Menu, Over
from ui.glide import Glide
from ui.theme import CAPTION, Check, Choice, font, icon, mark, paint_icon, theme

SPEC = Qt.ItemDataRole.UserRole
COUNT, GLYPH, COLOR, HIDDEN = SPEC + 1, SPEC + 2, SPEC + 3, SPEC + 4
ROW, INDENT, EDGE = 36, 18, 8
INVITE = 440
TREE_ALPHA, TREE_DOTS = 110, (1, 2)              # the lines between what belongs together. A row is a whole number of dots
ARROW = 20                                      # kept free on every row, so that the numbers stand in line


class Sidebar(QTreeWidget):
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
        if option.state & QStyle.StateFlag.State_MouseOver or focus:
            p.setPen(QPen(t.accent, 2) if focus else Qt.PenStyle.NoPen)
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
        p.restore()


class Faces(QListWidget):
    """Qt cannot leave room before the first one, so these stop below the bar instead of passing under it."""
    glow = None                                     # what the bar shows then: the colours of the pictures last seen
    pressed = QPoint()

    def mousePressEvent(self, e) -> None:
        self.pressed = e.position().toPoint()
        super().mousePressEvent(e)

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

    def __init__(self, page: QWidget):
        super().__init__(page)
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
        self.sign.setPixmap(icon("people", theme().muted, 40).pixmap(QSize(40, 40)))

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
    hiding = Signal(str, bool)
    pressed = Signal()                              # the button that goes with what is said about the search for faces

    def __init__(self, thumbs, by: str):
        super().__init__()
        self.setProperty("canvas", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.thumbs = thumbs
        title = QLabel(tr("Personer"))
        title.setProperty("title", True)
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
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.local = False                          # the names are kept on this PC, and can be changed here
        self.hidden = Check("")
        self.hidden.toggled.connect(lambda _on: self._arrange())
        self.hidden.hide()
        self.note, self.act = QLabel(), QPushButton()
        self.note.setProperty("muted", True)
        self.act.clicked.connect(self.pressed)
        self.invite = _Invite(self)
        self.invite.act.clicked.connect(self.pressed)
        self.list.itemActivated.connect(self._choose)
        thumbs.ready.connect(lambda key: key.startswith("person-") and self.list.viewport().update())
        head = QHBoxLayout()
        head.setContentsMargins(20, 5, 12, 5)
        head.addStrut(HEAD)
        head.setSpacing(10)
        head.addWidget(title)
        head.addWidget(self.count)
        head.addStretch()
        head.addWidget(self.hidden)
        head.addWidget(self.order)
        head.addWidget(self.filter)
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
        bar = Glass(self, self.list.behind)
        inside = QVBoxLayout(bar)
        inside.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        inside.setSpacing(0)
        inside.addLayout(head)
        inside.addWidget(self.notice)
        self.wall, self.over = self.list, Over(self, self.list, bar)

    def fill(self, people: list[dict], local: bool = False) -> None:
        """local: they come with their numbers, and some have no name yet or are hidden."""
        self.people, self._counts_old, self.local = people, not local, local
        if local:
            self.counts = {p["id"]: p["count"] for p in people}
        away = sum(p["isHidden"] for p in people)
        self.hidden.setText(tr("Vis s&kjulte ({n})", n=number(away)))
        self.hidden.setVisible(bool(away))
        if not away:
            self.hidden.setChecked(False)
        self.count.setText(tr("{n} med navn", n=number(sum(bool(p["name"]) and not p["isHidden"] for p in people))))
        self._arrange()
        self._tell()
        if self.isVisible():
            self.fetch_faces()

    def set_counts(self, counts: dict[str, int]) -> None:
        self.counts = counts
        self._arrange()

    def sort_by(self, by: str) -> None:
        """Chosen somewhere else."""
        self.order.setCurrentIndex(int(by == "name"))

    def _reorder(self, index: int) -> None:
        self.sorted_by.emit("name" if index else "count")
        self._arrange()
        self.list.scrollToTop()

    def _arrange(self) -> None:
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
            if not person["name"]:
                item.setData(Qt.ItemDataRole.AccessibleTextRole, tr("Uten navn"))
            if item.data(SPEC) == current:
                self.list.setCurrentItem(item)
        self._filter()
        self.list.doItemsLayout()
        self.list.verticalScrollBar().setValue(place)

    def fetch_faces(self) -> None:
        specs = [self.list.item(i).data(SPEC) for i in range(self.list.count())]
        self.thumbs.want([(key, "person", ident) for key, ident in specs], replace=False)
        if self._counts_old and self.people:
            self._counts_old = False
            self.counts_wanted.emit([p["id"] for p in self.people])

    def _filter(self) -> None:
        text = self.filter.text().strip().casefold()
        for i in range(self.list.count()):
            self.list.item(i).setHidden(text not in self.list.item(i).text().casefold())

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
        for w in (self.count, self.order, self.filter):     # nothing to count, sort or find
            w.setVisible(not (self.local and empty))
        self.invite.tell(title, note, action)
        self.invite.setVisible(self.local and bool(title) and empty)
        self.invite.place()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.invite.place()

    def restyle(self) -> None:
        self.invite.restyle()

    def _clicked(self, item: QListWidgetItem) -> None:
        if self.local and not item.text() and self.list.on_name(item):
            return self.naming.emit(item.data(SPEC)[1], "")
        self._choose(item)

    def keyPressEvent(self, e) -> None:
        item = self.list.currentItem()
        if e.key() == Qt.Key.Key_F2 and self.local and item:
            return self.naming.emit(item.data(SPEC)[1], item.text())
        super().keyPressEvent(e)

    def _menu(self, at: QPoint) -> None:
        item = self.list.itemAt(at) or self.list.currentItem()
        if not self.local or item is None:
            return
        ident, name, away, menu = item.data(SPEC)[1], item.text(), item.data(HIDDEN), Menu(self)
        mark(menu.addAction(tr("&Vis bildene"), lambda: self._choose(item)), "photos")
        mark(menu.addAction(tr("&Endre navn …") if name else tr("&Legg til navn …"), lambda: self.naming.emit(ident, name)), "edit" if name else "add_person")
        mark(menu.addAction(tr("Ikke &skjul lenger") if away else tr("&Skjul"), lambda: self.hiding.emit(ident, not away)), "people" if away else "close")
        menu.exec(self.list.viewport().mapToGlobal(at))
        menu.deleteLater()

    def _choose(self, item: QListWidgetItem) -> None:
        self.chosen.emit(item.data(SPEC)[1], item.text() or tr("Uten navn"))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.fetch_faces()
