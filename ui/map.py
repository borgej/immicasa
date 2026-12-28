"""The pictures on a map. The map comes from OpenStreetMap in square pieces, and only those that are seen are fetched."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QHBoxLayout, QLineEdit, QLabel, QVBoxLayout, QWidget

from core import config, language
from core.atlas import Atlas, Found
from core.language import number, tr
from core.library import pictures
from core.places import Group, around, columns, from_world, grouped, tiles, to_world
from ui import glass, prefs, render
from ui.glass import SHADOW, Glass, Menu, Over
from ui.info import Link
from ui.theme import Button, ShortLabel, dark, theme

TILE = 256


class Pieces(QWidget):
    """Pieces of map: memory, disk, OpenStreetMap. Each new look at the map replaces the queue, so nothing is fetched that is not seen."""
    _came = Signal(tuple, QImage)
    changed = Signal()

    def __init__(self, atlas: Atlas, parent: QWidget):
        super().__init__(parent)
        self.hide()
        self.atlas = atlas
        self._memory: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._queue: list[tuple] = []
        self._busy: set[tuple] = set()
        self._failed: dict[tuple, float] = {}
        self._wanted: list[tuple] = []
        self._again = QTimer(self, singleShot=True, interval=config.MAP_RETRY * 1000 + 100)
        self._again.timeout.connect(self.changed)       # draws the map, which asks for them again
        self._cond, self._stop, self._threads = threading.Condition(), False, []
        self._came.connect(self._store)

    def get(self, key: tuple) -> QPixmap | None:
        if (pm := self._memory.get(key)) is not None:
            self._memory.move_to_end(key)
        return pm

    @property
    def failing(self) -> bool:
        return any(k in self._failed and k not in self._memory for k in self._wanted)

    def want(self, keys: list[tuple]) -> None:
        if not self._threads:                   # not before somebody looks at the map
            self._threads = [threading.Thread(target=self._work, args=(n == 0,), daemon=True) for n in range(config.MAP_WORKERS)]
            for t in self._threads:
                t.start()
        now, self._wanted = time.monotonic(), keys
        with self._cond:
            self._queue = [k for k in keys if k not in self._memory and k not in self._busy and self._failed.get(k, 0) <= now]
            self._cond.notify_all()

    def stop(self) -> None:
        with self._cond:
            self._stop, self._queue = True, []
            self._cond.notify_all()
        for t in self._threads:
            t.join(0.3)

    def _work(self, first: bool) -> None:
        if first:
            self.atlas.tidy()
        while True:
            with self._cond:
                while not self._stop and not self._queue:
                    self._cond.wait()
                if self._stop:
                    return
                key = self._queue.pop(0)
                self._busy.add(key)
            image = QImage()
            try:
                image = render.unpacked(self.atlas.tile(*key))
            except Exception:                   # no network, or not a picture: worth another try later
                pass
            with self._cond:
                self._busy.discard(key)
            try:
                self._came.emit(key, image)
            except RuntimeError:
                return

    def _store(self, key: tuple, image: QImage) -> None:
        if image.isNull():
            self._failed[key] = time.monotonic() + config.MAP_RETRY
            self._again.start()
        else:
            self._failed.pop(key, None)
            self._memory[key] = QPixmap.fromImage(image)
            while len(self._memory) > config.MAP_IN_MEMORY:
                self._memory.popitem(last=False)
        self.changed.emit()


class MapView(QAbstractScrollArea):
    """Drag to move, the wheel to go nearer. A click on some pictures opens them."""
    opened = Signal(list)
    moved = Signal()

    def __init__(self, thumbs, pieces: Pieces):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName(tr("Kart med bildene"))
        self.viewport().setMouseTracking(True)
        self.thumbs, self.pieces = thumbs, pieces
        self.points: list[tuple[str, float, float]] = []
        self.keys: dict[str, str] = {}
        self.x, self.y, self.zoom = 0.5, 0.35, 2
        self.choosing, self.pin = False, None   # pin: the chosen place, in the world
        self.strayed = False                    # moved with the keys since the pin was put there
        self.groups: list[Group] = []
        self._cells: dict[tuple[int, int], Group] = {}
        self._where: dict[str, tuple[int, float, float]] = {}
        self._pads = 0, 0
        self._held: QPointF | None = None
        self._dragged, self._turned = False, 0
        self._over: Group | None = None
        thumbs.ready.connect(lambda key: key in self.keys.values() and self.viewport().update())
        pieces.changed.connect(self.viewport().update)

    # ---- where
    @property
    def size_now(self) -> float:
        return TILE * 2.0 ** self.zoom          # of the whole world, in pixels

    def set_pads(self, top: int, bottom: int) -> None:
        if (top, bottom) != self._pads:
            self._pads = top, bottom
            self.viewport().update()

    def middle(self) -> QPointF:
        """What is seen between the bars."""
        top, bottom = self._pads
        return QPointF(self.viewport().width() / 2, (top + self.viewport().height() - bottom) / 2)

    def show_points(self, points: list[tuple[str, float, float]], keys: dict[str, str]) -> None:
        self.points, self.keys = points, keys
        self._where = {i: (n, x, y) for n, (i, x, y) in enumerate(points)}
        self._group()

    def _group(self) -> None:
        self.groups = grouped(self.points, config.MAP_GROUP / self.size_now)
        self._cells = {g.cell: g for g in self.groups}
        self._over = None
        self._tell()

    def _tell(self) -> None:
        self.viewport().update()
        self.moved.emit()

    def look_at(self, places: list[tuple[float, float]], most: int = config.MAP_NEAR) -> None:
        room = self.viewport().size()
        self.x, self.y, self.zoom = around(places, max(200, room.width() - 160), max(200, room.height() - sum(self._pads) - 160), TILE, most)
        self._group()

    def nearer(self, steps: int, at: QPointF | None = None) -> None:
        zoom = min(config.MAP_MOST, max(config.MAP_LEAST, self.zoom + steps))
        if zoom == self.zoom:
            return
        off = (at or self.middle()) - self.middle()
        x, y = self.x + off.x() / self.size_now, self.y + off.y() / self.size_now       # stays under the mouse
        self.zoom = zoom
        self._go(x - off.x() / self.size_now, y - off.y() / self.size_now)
        self._group()

    def _go(self, x: float, y: float) -> None:
        self.x, self.y = x % 1.0, min(1.0, max(0.0, y))

    def move_by(self, dx: float, dy: float) -> None:
        self._go(self.x + dx / self.size_now, self.y + dy / self.size_now)
        self._tell()

    def spot(self, x: float, y: float) -> QPointF:
        """Where on the screen a place in the world is, the nearest way round it."""
        return self.middle() + QPointF(((x - self.x + 0.5) % 1.0 - 0.5) * self.size_now, (y - self.y) * self.size_now)

    def seen(self) -> list[str]:
        """The pictures on the part of the map that is seen, newest first."""
        top, bottom = self._pads
        room = QRectF(0, top, self.viewport().width(), self.viewport().height() - top - bottom)
        size, middle, where, mine = self.size_now, self.middle(), self._where, self.x - 0.5
        left, right = (room.left() - middle.x()) / size + 0.5, (room.right() - middle.x()) / size + 0.5         # there may be tens of thousands: only sums
        up, down = self.y + (room.top() - middle.y()) / size, self.y + (room.bottom() - middle.y()) / size
        found = [(at[0], i) for g in self._near(room) for i in g.ids if left <= ((at := where[i])[1] - mine) % 1.0 <= right and up <= at[2] <= down]
        return [i for _n, i in sorted(found)]

    def _near(self, room: QRectF) -> list[Group]:
        """Those that may be seen in this part of the window, the smallest first. There may be many thousands elsewhere."""
        cell, middle, size = config.MAP_GROUP / self.size_now, self.middle(), self.size_now
        edge = config.MAP_PICTURE
        left, right = (self.x + (v - middle.x()) / size for v in (room.left() - edge, room.right() + edge))
        top, bottom = (int(max(0.0, min(1.0, self.y + (v - middle.y()) / size)) / cell) for v in (room.top() - edge, room.bottom() + edge))
        across = columns(left, right, cell)
        if len(across) * (bottom - top + 1) > len(self.groups):
            return self.groups
        found = [g for c in across for r in range(top, bottom + 1) if (g := self._cells.get((c, r)))]
        return sorted(found, key=lambda g: (len(g.ids), g.cell))

    def _box(self, g: Group) -> QRectF:
        side, at = config.MAP_PICTURE, self.spot(g.x, g.y)
        return QRectF(round(at.x() - side / 2), round(at.y() - side / 2), side, side)

    def choose(self, on: bool) -> None:
        """Whether a click chooses a place, instead of opening pictures."""
        self.choosing, self.pin, self._over = on, None, None
        self.viewport().setToolTip("")
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.OpenHandCursor)
        self.moved.emit()
        self.viewport().update()

    def put_pin(self, x: float, y: float) -> None:
        self.pin, self.strayed = (x % 1.0, max(0.0, min(1.0, y))), False
        self.moved.emit()
        self.viewport().update()

    def group_at(self, pos: QPointF) -> Group | None:
        return next((g for g in reversed(self._near(QRectF(pos, pos))) if self._box(g).contains(pos)), None)

    # ---- drawing
    def _draw_map(self, p: QPainter, fetch: bool) -> None:
        w, h, middle = self.viewport().width(), self.viewport().height(), self.middle()
        p.fillRect(QRect(0, 0, w, h), QColor("#aad3df") if not dark() else QColor("#5d7379"))
        # what is behind the bars is seen through them, so the middle is not that of the whole
        y = self.y + (h / 2 - middle.y()) / self.size_now
        found = tiles(self.x, y, self.zoom, w, h, TILE)
        if fetch:
            self.pieces.want([(self.zoom, c, r) for c, r, _x, _y in found])
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for c, r, left, top in found:
            place = QRectF(round(left), round(top), TILE, TILE)
            for up in range(self.zoom + 1):     # a piece from further away until the right one is here
                if (pm := self.pieces.get((self.zoom - up, c >> up, r >> up))) is not None:
                    part = pm.width() / 2 ** up
                    p.drawPixmap(place, pm, QRectF((c % 2 ** up) * part, (r % 2 ** up) * part, part, part))
                    break
        if dark():
            p.fillRect(QRect(0, 0, w, h), QColor(0, 0, 0, config.MAP_DARK))

    def paintEvent(self, _e) -> None:
        p, t = QPainter(self.viewport()), theme()
        self._draw_map(p, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        room, asked = QRectF(self.viewport().rect()), []
        p.setOpacity(0.55 if self.choosing else 1.0)
        for g in self._near(room):
            box = self._box(g)
            if not box.intersects(room):
                continue
            first = g.ids[0]
            key = self.keys[first]
            asked.append((key, "map" if key.startswith("map-") else "asset", first))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 70))
            p.drawRoundedRect(box.translated(0, 2).adjusted(-1, -1, 1, 1), 9, 9)
            p.setBrush(t.accent if g is self._over else QColor("white"))
            p.drawRoundedRect(box, 8, 8)
            inner = box.adjusted(3, 3, -3, -3)
            path = QPainterPath()
            path.addRoundedRect(inner, 6, 6)
            p.fillPath(path, QColor("#8a8f94"))
            if (pm := self.thumbs.get(key)) is not None:
                side = min(pm.width(), pm.height())
                p.save()
                p.setClipPath(path)
                p.drawPixmap(inner, pm, QRectF((pm.width() - side) / 2, (pm.height() - side) / 2, side, side))
                p.restore()
            if len(g.ids) > 1:
                text, small = number(len(g.ids)), self.font()
                small.setPixelSize(12)
                small.setBold(True)
                p.setFont(small)
                wide = max(20, p.fontMetrics().horizontalAdvance(text) + 12)
                badge = QRectF(box.right() - wide + 8, box.top() - 8, wide, 20)
                p.setPen(QPen(QColor("white"), 1.5))
                p.setBrush(QColor("#1257c4"))
                p.drawRoundedRect(badge, 10, 10)
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        self.thumbs.want(asked)
        p.setOpacity(1.0)
        if self.pin:
            tip = self.spot(*self.pin)
            drop = QPainterPath(tip)            # a drop with its tip on the place
            drop.cubicTo(tip + QPointF(-4, -14), tip + QPointF(-14, -18), tip + QPointF(-14, -28))
            drop.arcTo(QRectF(tip.x() - 14, tip.y() - 42, 28, 28), 180, -180)
            drop.cubicTo(tip + QPointF(14, -18), tip + QPointF(4, -14), tip)
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QColor("#c62828"))
            p.drawPath(drop)
            p.setBrush(QColor("white"))
            p.drawEllipse(tip + QPointF(0, -28), 4, 4)
        if self.hasFocus():
            p.setPen(QPen(t.accent, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(room.adjusted(1, 1, -1, -1))

    def behind(self, area: QRect) -> QPixmap:
        """What lies under a bar, out of focus. area: on the screen."""
        r = QRect(self.viewport().mapFromGlobal(area.topLeft()), area.size())

        def draw(p: QPainter) -> None:
            p.translate(-r.topLeft())
            self._draw_map(p, False)
        return glass.out_of_focus(r.size(), draw)

    # ---- mouse and keys
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.moved.emit()

    def wheelEvent(self, e) -> None:
        self._turned += e.angleDelta().y()
        steps = int(self._turned / 120)
        if steps:
            self._turned -= steps * 120
            self.nearer(steps, e.position())
        e.accept()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._held, self._dragged = e.position(), False

    def mouseMoveEvent(self, e) -> None:
        if self._held is not None and e.buttons() & Qt.MouseButton.LeftButton:
            by = self._held - e.position()
            if self._dragged or by.manhattanLength() > 5:
                self._dragged, self._held = True, e.position()
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                self.move_by(by.x(), by.y())
            return
        if self.choosing:                       # the pictures are only there to find the way by
            self._held = None
            return
        self._held, over = None, self.group_at(e.position())
        if over is not self._over:
            self._over = over
            self.viewport().setToolTip(tr("Vis {pictures}", pictures=pictures(len(over.ids))) if over else "")
            self.viewport().update()
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, e) -> None:
        held, self._held = self._held, None
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if self.choosing else Qt.CursorShape.OpenHandCursor)
        if self.choosing:
            if held is not None and not self._dragged:
                off = e.position() - self.middle()
                self.put_pin(self.x + off.x() / self.size_now, self.y + off.y() / self.size_now)
        elif held is not None and not self._dragged and (g := self.group_at(e.position())):
            self.opened.emit(g.ids)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and (self.choosing or not self.group_at(e.position())):
            self.nearer(1, e.position())

    def keyPressEvent(self, e) -> None:
        step = config.MAP_STEP
        ways = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if e.modifiers() & ~(Qt.KeyboardModifier.KeypadModifier | Qt.KeyboardModifier.ShiftModifier):
            return super().keyPressEvent(e)
        if e.key() in ways:
            self.move_by(*ways[e.key()])
            self.strayed = True
        elif e.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Minus):
            self.nearer(1 if e.key() == Qt.Key.Key_Plus else -1)
        else:
            super().keyPressEvent(e)


class MapPage(QWidget):
    opened = Signal(list)                       # ids of pictures to look at
    placed = Signal(list, tuple)                # ids, and where the user says they were taken, in degrees
    notice = Signal(str)

    def __init__(self, thumbs, tasks, atlas: Atlas):
        super().__init__()
        self.setProperty("canvas", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.tasks, self.client, self.atlas = tasks, None, atlas
        self._turn, self._placed = 0, False     # placed: the user or the pictures have decided what is seen
        self._wanted: tuple[float, float] | None = None
        self.pieces = Pieces(atlas, self)
        self.wall = MapView(thumbs, self.pieces)
        self.wall.opened.connect(self.opened)
        self.leave = None                       # back to the picture whose place this is
        self.b_back = Button("back", tip=tr("Tilbake"), slot=lambda: self.leave and self.leave())
        self.b_back.hide()
        self._for: list[str] = []               # the pictures that are to get a place
        self._busy = False                      # the place is being stored
        self.title = title = QLabel(tr("Kart"))
        title.setProperty("title", True)
        self.count = ShortLabel()
        self.count.setProperty("muted", True)
        self.count.setContentsMargins(0, 7, 0, 0)
        self.search = QLineEdit(placeholderText=tr("Søk etter et sted"))
        self.search.setToolTip(tr("Trykk Enter for å søke hos OpenStreetMap"))
        self.search.setAccessibleName(tr("Søk etter et sted"))
        self.search.setFixedWidth(config.MAP_SEARCH_WIDTH)
        self.search.returnPressed.connect(self._search)
        self.b_out = Button("zoom_out", tip=tr("Lenger unna (minus)"), slot=lambda: self.wall.nearer(-1))
        self.b_in = Button("zoom_in", tip=tr("Nærmere (pluss)"), slot=lambda: self.wall.nearer(1))
        self.b_all = Button("whole", tip=tr("Vis alle bildene på kartet"), slot=self.show_all)
        head = QHBoxLayout()
        head.setContentsMargins(*(SHADOW + n for n in (20, 5, 8, 5)))
        head.addStrut(config.HEAD)
        head.setSpacing(10)
        head.addWidget(self.b_back)
        head.addWidget(title)
        head.addWidget(self.count)
        head.addStretch()
        for w in (self.search, self.b_out, self.b_in, self.b_all):
            head.addWidget(w)
        self.status = ShortLabel()
        source = Link("© OpenStreetMap contributors", lambda: QDesktopServices.openUrl(QUrl("https://www.openstreetmap.org/copyright")), width=230)
        self.b_here = Button("photos", tr("&Vis bildene her"), tr("Bildene på den delen av kartet du ser"), lambda: self.opened.emit(self.wall.seen()), "primary")
        self.b_cancel = Button("close", tr("&Avbryt"), tr("La stedet være som det er (Esc)"), self.cancel)
        self.b_set = Button("place", tr("&Sett stedet"), slot=self._set, kind="primary")
        foot = QHBoxLayout()
        foot.setContentsMargins(*(SHADOW + n for n in (20, 8, 10, 8)))
        foot.setSpacing(14)
        foot.addWidget(self.status)
        foot.addStretch()
        foot.addWidget(source)
        for w in (self.b_here, self.b_cancel, self.b_set):
            foot.addWidget(w)
        bar, self.foot = Glass(self, self.wall.behind), Glass(self, self.wall.behind)
        bar.setLayout(head)
        self.foot.setLayout(foot)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.wall)
        self.over = Over(self, self.wall, bar, self.foot)
        self._due = QTimer(self, singleShot=True, interval=config.MAP_REST)     # counting can wait until the map rests
        self._due.timeout.connect(self._refresh)
        for changed in (self.wall.moved, self.pieces.changed):
            changed.connect(self._due.start)
            changed.connect(bar.update)         # the glass shows what is behind it
            changed.connect(self.foot.update)
        self._refresh()

    def set_client(self, client) -> None:
        self._turn += 1
        self.client, self._placed = client, False
        self.wall.show_points([], {})

    def open(self, at: tuple[float, float] | None = None, leave=None, choose: list[str] = ()) -> None:
        """at: a place to look at, in degrees. leave: what the back button does.
        choose: pictures that are to get the place the user clicks."""
        self.leave, self._for, self._busy = leave, list(choose), False
        self.wall.choose(bool(choose))
        self.title.setText(tr("Velg stedet") if choose else tr("Kart"))
        for w, on in ((self.b_here, not choose), (self.b_cancel, choose), (self.b_set, choose)):
            w.setVisible(bool(on))
        self._refresh()
        self.b_back.setVisible(leave is not None)
        self.wall.setFocus()
        self._turn += 1
        turn, c = self._turn, self.client
        if at:
            self._placed = True
            self.wall.look_at([to_world(*at)])
        if not c:
            return

        def done(found) -> None:
            if turn != self._turn:
                return
            self.wall.show_points([(i, *to_world(lat, lon)) for i, lat, lon, _key in found], {i: key for i, _lat, _lon, key in found})
            now = [self.wall._where[i][1:] for i in self._for if i in self.wall._where]
            if now and not at and not self.wall.pin:        # where they are said to be now
                self._placed = True
                self.wall.look_at(now)
            elif not self._placed:
                self.show_all()
            self._refresh()

        def failed(exc) -> None:
            if turn == self._turn:
                self.notice.emit(tr("Fikk ikke hentet stedene til bildene."))
        self.tasks.run(c.located, done, failed)

    def show_all(self) -> None:
        if self.wall.points:
            self._placed = True
            self.wall.look_at([(x, y) for _i, x, y in self.wall.points])

    def _refresh(self) -> None:
        n, here = len(self.wall.points), len(self.wall.seen())
        self.count.setText(pictures(len(self._for)) if self._for else tr("{pictures} med sted", pictures=pictures(n)))
        self.b_set.setEnabled(self.wall.pin is not None and not self._busy)
        self.b_cancel.setEnabled(not self._busy)
        self.status.setText(tr("Kartet kan ikke hentes nå. Er du på nett?") if self.pieces.failing else
                            tr("Lagrer stedet …") if self._busy else
                            tr("Klikk på et annet sted for å flytte nålen.") if self._for and self.wall.pin else
                            tr("Klikk der bildet er tatt, eller søk etter stedet.") if len(self._for) == 1 else
                            tr("Klikk der bildene er tatt, eller søk etter stedet.") if self._for else
                            tr("{pictures} her", pictures=pictures(here)) if n else tr("Ingen bilder her har et sted ennå."))
        self.b_here.setEnabled(here > 0)
        self.b_all.setEnabled(n > 0)
        self.b_in.setEnabled(self.wall.zoom < config.MAP_MOST)
        self.b_out.setEnabled(self.wall.zoom > config.MAP_LEAST)

    def _search(self) -> None:
        words = self.search.text().strip()
        if not words:
            return
        self._turn_search = turn = object()

        def done(found: list[Found]) -> None:
            if turn is not self._turn_search or not self.isVisible():       # the user has gone on to something else
                return
            if not found:
                return self.notice.emit(tr("Fant ikke stedet «{words}».", words=words))
            if len(found) == 1:
                return self.go_to(found[0])
            menu = Menu(self)
            for f in found:
                menu.addAction(menu.fontMetrics().elidedText(f.name, Qt.TextElideMode.ElideRight, 420).replace("&", "&&"), lambda f=f: self.go_to(f))
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            menu.popup(self.search.mapToGlobal(self.search.rect().bottomLeft()))
        self.tasks.run(lambda: self.atlas.search(words, language.current()), done, lambda _exc: self.notice.emit(tr("Fikk ikke søkt etter steder nå. Er du på nett?")))

    def set_busy(self, on: bool) -> None:
        self._busy = on
        self._refresh()

    def replaced(self, moved: dict[str, str]) -> None:
        """Pictures that were saved over have become new ones."""
        self._for = [moved.get(i, i) for i in self._for]

    def cancel(self) -> None:
        if self.leave and not self._busy:
            self.leave()

    def _set(self) -> None:
        if self._for and self.wall.pin and not self._busy:
            self.placed.emit(self._for, from_world(*self.wall.pin))

    def keyPressEvent(self, e) -> None:
        if self._for and e.key() == Qt.Key.Key_Escape:
            self.cancel()
        elif self._for and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.window().focusWidget() is self.wall:
            if self.wall.pin and not self.wall.strayed:
                self._set()
            else:                               # without a mouse: move the map, and Enter puts the pin in the middle
                self.wall.put_pin(self.wall.x, self.wall.y)
        else:
            super().keyPressEvent(e)

    def go_to(self, f: Found) -> None:
        south, north, west, east = f.box
        self._placed = True
        if east - west >= 359:                  # a country on both sides of the date line
            self.wall.look_at([to_world(f.lat, f.lon)], config.MAP_LEAST + 1)
        else:
            self.wall.look_at([to_world(south, west), to_world(north, east)])
        if self._for:
            self.wall.put_pin(*to_world(f.lat, f.lon))
        self.wall.setFocus()
