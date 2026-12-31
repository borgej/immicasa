"""The lightbox: one continuous, virtual wall of pictures with a header per month.

Every full row fills the width and has the height set by the size slider, so all rows change with it.
To make that fit, a row is stretched or squeezed a little and its pictures are cropped to match.
Months that are not loaded yet are laid out from a guess and corrected later.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
from typing import NamedTuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractScrollArea, QApplication

from core.language import tr, number
from core.config import (ARRIVED_MS, CARD, CARD_ABOVE, CELL_DEFAULT, CHECK, CHOSEN_FRAME, CHOSEN_TINT, GAP, HEADER, MARGIN, RATIO_GUESS, RATIO_MAX, RATIO_MIN, ROW_FIT, SECTION_SPACE,
                         SCREENS_AHEAD, SCREENS_BEHIND, SETTLE_MS, TEXT_H, THUMBS_IN_MEMORY)
from core.library import Asset, Section, View, is_month
from ui import glass
from ui.glide import Glide
from ui.memories import Memories
from ui.theme import CAPTION, font, paint_icon, theme
from ui.tiles import Tiles


class Place(NamedTuple):
    """Where the user is, in words that also fit when the same pictures have been fetched anew: pixels do not."""
    bucket: str = ""                            # the month at the top
    part: float = 0.0                           # how far into it
    points: dict[str, tuple[str, str]] = {}     # the month and picture of the cursor, and of where a choice with Shift begins


class Lightbox(QAbstractScrollArea):
    selection_changed = Signal()
    opened = Signal(object)             # Asset
    section_wanted = Signal(object)     # Section
    section_shown = Signal(object)      # Section at the top of the view
    menu_wanted = Signal(QPoint)
    drag_wanted = Signal()              # those that are chosen are being pulled
    notice = Signal(str)
    section_ready = Signal()
    rested = Signal()                   # nobody scrolls, and the pictures here are the ones that stay

    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.view_data: View | None = None
        self.selected: OrderedDict[str, Asset] = OrderedDict()
        self._end: int | None = None            # where the bottom was when the newest were asked for and lay there
        self.message = ""
        self.cell = CELL_DEFAULT
        self.even = False                       # every picture in a square of the same size
        self.text = False                      # the file name, or the caption, under each picture
        self._words = False                    # some picture has words to show: then the room below is reserved
        self.pads = 0, 0                        # what lies above the pictures at the top and at the bottom
        self._tops: list[int] = []
        self._rows: dict[int, list[tuple[int, int, int, int, float]]] = {}      # see _rows_of
        self._ratios: dict[int, list[float]] = {}           # of each loaded section, as they are laid out
        self._hover: tuple[int, int | None] | None = None
        self._cursor: tuple[int, int] | None = None
        self._anchor: tuple[int, int] | None = None
        self._press: QPoint | None = None
        self._held: QPoint | None = None        # on a picture, which may be pulled from here
        self._alone = None                      # the one that is chosen alone if it was only a click
        self._band: QRect | None = None
        self._band_base: OrderedDict[str, Asset] = OrderedDict()
        self._top_section: Section | None = None
        self._awaiting = False                 # the cursor is on a picture that is still loading
        self._sought: dict[str, tuple[str, str]] = {}       # points of a Place that are set when their month has come
        self._stays: dict[str, str] = {}        # chosen pictures from before the view was fetched anew, and their months
        self.moved: set[str] = set()            # got new names, so they may come in another month than they were in
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.glide = Glide(self)
        self._tiles, self._small = Tiles(), glass.Small()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Bilder"))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self._settle.timeout.connect(self._request_visible)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self._asked_at, self._up = 0, False
        self._empty: set[str] = set()               # seen, but not here yet
        self._arrived = QTimer(self, singleShot=True, interval=ARRIVED_MS)
        self._arrived.timeout.connect(self.viewport().update)
        thumbs.ready.connect(self._thumb_came)
        self.memories = Memories(thumbs, self.viewport())       # scrolls with the pictures, above the first of them
        self.memories.reached.connect(lambda: self.verticalScrollBar().setValue(0))

    # ---- content
    def set_view(self, view: View | None, message: str = "", chosen: dict[str, Asset] | None = None) -> None:
        """chosen: what stays chosen, when these are the same pictures fetched anew. Those that are gone from their month
        leave when it has come."""
        chosen = dict(chosen or {})
        self._stays = {i: b for i, b in self._stays.items() if i in chosen} | {
            a.id: s.bucket for s in self._sections() if chosen for a in s.assets or () if a.id in chosen}
        if chosen:
            self._stays = {i: b for i, b in self._stays.items() if i not in self.moved}
            self.moved = set()
        self.view_data, self.message = view, message
        self._cursor = self._anchor = self._top_section = None
        self._awaiting, self._sought = False, {}
        self._end = None
        self.selected.clear()
        self.selected.update(chosen)
        months = {s.bucket for s in self._sections()}
        for i in [i for i, month in self._stays.items() if month not in months]:
            del self._stays[i], self.selected[i]
        for s in self._sections():
            if s.assets is not None:
                self._renew(s)
        self._ratios.clear()
        self.memories.fill(view)
        self._relayout()
        self.verticalScrollBar().setValue(0)
        self._asked_at, self._up = 0, False
        self._scrolled()
        self._want_chosen()
        self.selection_changed.emit()

    def section_loaded(self, section: Section) -> None:
        bar = self.verticalScrollBar()
        at_end = self._end is not None and bar.value() == self._end
        self._ratios.clear() if not section.count else self._ratios.pop(self._index(section), None)
        self._keep_place(self._relayout)
        if at_end:                              # the last months turned out taller or lower than guessed
            bar.setValue(bar.maximum())
            self._end = bar.value()
        if self._cursor and self._sections()[self._cursor[0]] is section and section.assets is not None:
            si, i = self._cursor
            self._cursor = (si, min(i, len(section.assets) - 1)) if section.assets else None
            self._anchor = self._anchor and self._cursor
            if self._awaiting and self._cursor and not self.selected:
                a = self._asset(*self._cursor)
                self.selected[a.id] = a
                self._anchor = self._cursor
                self._changed()
            self._awaiting = False
        self._seek(section)
        if section.assets is not None and self._renew(section):
            self._changed()
        self._want_chosen()
        self._settle.start()
        self.section_ready.emit()

    def _renew(self, section: Section) -> bool:
        """What stayed chosen becomes the pictures as they are now, without those that have left. True if anything changed."""
        mine = {i for i, month in self._stays.items() if month == section.bucket}
        now = {a.id: a for a in section.assets if a.id in mine} if mine else {}
        before = {i: self.selected[i] for i in mine if i in self.selected}
        for i in mine:
            del self._stays[i]
        for i in before:
            if i in now:
                self.selected[i] = now[i]
            else:
                del self.selected[i]
        return any(now.get(i) != a for i, a in before.items())

    def _want(self, section: Section) -> None:
        if section.assets is None and not section.loading:
            section.loading = True
            self.section_wanted.emit(section)

    def _want_chosen(self) -> None:
        """The months of what is chosen, one at a time, so that those the user scrolls to need not wait for them."""
        months = set(self._stays.values())
        missing = [s for s in self._sections() if s.bucket in months and s.assets is None] if months else ()
        if missing and not any(s.loading for s in missing):
            self._want(missing[0])

    def _index(self, section: Section) -> int | None:
        return next((i for i, s in enumerate(self._sections()) if s is section), None)

    def _seek(self, *sections: Section) -> None:
        """Put the cursor and the like back on the pictures they were on, without choosing any."""
        for name, (_month, ident) in list(self._sought.items()):
            pos = next(((self._index(s), i) for s in sections for i, a in enumerate(s.assets or ()) if a.id == ident), None)
            if getattr(self, name) is not None:         # the user has gone somewhere else meanwhile
                del self._sought[name]
            elif pos:
                setattr(self, name, pos)
                del self._sought[name]

    def remove_assets(self, ids: set[str]) -> None:
        if not self.view_data:
            return
        after = self._cursor and self._next_left(self._cursor, ids)
        for s in self.view_data.sections:
            if s.assets:
                s.assets = [a for a in s.assets if a.id not in ids]
                s.count = len(s.assets)
        self.view_data.sections = [s for s in self.view_data.sections if s.count]
        self._ratios.clear()
        self._cursor = self._anchor = None
        if after:                               # the arrow keys go on from here
            section, i = after
            self._cursor = self._anchor = self._index(section), i
        for i in ids:
            self.selected.pop(i, None)
        first, at = self._tops[0], self.verticalScrollBar().value()
        self.memories.fill(self.view_data)
        self._relayout()
        if at and self._tops[0] != first:       # the last of the cards went, above what is seen
            self.verticalScrollBar().setValue(at + self._tops[0] - first)
        self._scrolled()
        self.selection_changed.emit()

    def _next_left(self, pos: tuple[int, int], ids: set[str]) -> tuple[Section, int] | None:
        """Where the picture that takes this one's place will be when those in ids are gone: the next one, or else the last."""
        sections, last = self._sections(), None
        for si, s in enumerate(sections):
            left = 0
            for i in range(s.count):
                a = s.assets[i] if s.assets is not None else None
                if a is None or a.id not in ids:
                    last = s, left
                    if (si, i) >= pos:
                        return last
                    left += 1
                if s.assets is None and si < pos[0]:            # all of it stays, and lies before
                    last = s, s.count - 1
                    break
        return last

    def set_cell(self, size: int) -> None:
        self.cell = size
        self._keep_place(self._relayout)
        self._settle.start()

    def set_even(self, on: bool) -> None:
        if on != self.even:
            self.even = on
            self._keep_place(self._relayout)
            self._settle.start()

    def set_text(self, on: bool) -> None:
        if on != self.text:
            self.text = on
            self._keep_place(self._relayout)
            self._settle.start()

    def set_pads(self, top: int, bottom: int) -> None:
        """Bars that lie over the wall. The pictures pass under them, and nothing ends up behind them for good."""
        if self.pads == (top, bottom):
            return
        at_top = self.verticalScrollBar().value() == 0

        def change():
            self.pads = top, bottom
            self._relayout()
        self._keep_place(change)
        if at_top:
            self.verticalScrollBar().setValue(0)

    def _y(self) -> int:
        """The first line that no bar covers."""
        return self.verticalScrollBar().value() + self.pads[0]

    def _keep_place(self, change) -> None:
        """Run a layout change without the pictures jumping away."""
        y, was, old = self._y(), self.verticalScrollBar().value(), self._tops
        if len(old) < 2 or y < old[0]:          # at the memories, whose height is always the same
            return change()
        i = min(len(old) - 2, max(0, bisect_right(old, y) - 1))
        part = (y - old[i]) / max(1, old[i + 1] - old[i])
        change()
        if i + 1 < len(self._tops):
            self.verticalScrollBar().setValue(round(self._tops[i] + part * (self._tops[i + 1] - self._tops[i])) - self.pads[0])
            self.glide.shifted(self.verticalScrollBar().value() - was)
            self._asked_at += self.verticalScrollBar().value() - was    # nobody scrolled

    def place(self) -> Place:
        y, sections, points = self._y(), self._sections(), dict(self._sought)
        if not sections:
            return Place()
        i = min(len(sections) - 1, max(0, bisect_right(self._tops, y) - 1))
        for name in ("_cursor", "_anchor"):
            pos = getattr(self, name)
            if at := pos and self._asset(*pos):
                points[name] = sections[pos[0]].bucket, at.id
        return Place(sections[i].bucket, (y - self._tops[i]) / max(1, self._tops[i + 1] - self._tops[i]), points)

    def return_to(self, place: Place) -> None:
        self._sought = dict(place.points)
        self._seek(*self._sections())
        months = {month for month, _ident in self._sought.values()}
        for i, s in enumerate(self._sections()):
            if s.bucket in months:
                self._want(s)
            if s.bucket == place.bucket and place.part < 0:         # at the memories
                self.verticalScrollBar().setValue(0)
            elif s.bucket == place.bucket:
                self.verticalScrollBar().setValue(round(self._tops[i] + place.part * (self._tops[i + 1] - self._tops[i])) - self.pads[0])

    def top_section(self) -> Section | None:
        return self._top_section

    def scroll_to_bucket(self, bucket: str) -> bool:
        """False if there is nothing from then."""
        for i, s in enumerate(self._sections()):
            if s.bucket[:len(bucket)] == bucket:
                self.verticalScrollBar().setValue(self._tops[i] - self.pads[0])
                return True
        return False

    def by_date(self) -> bool:
        sections = self._sections()
        return bool(sections) and is_month(sections[0].bucket)

    def _newest(self) -> int | None:
        """Scroll position of the newest pictures; None for a search, which is not sorted by date."""
        sections = self._sections()
        if not self.by_date():
            return None
        first, last = sections[0].bucket, next(s.bucket for s in reversed(sections) if is_month(s.bucket))
        if len(sections) == 1 and sections[0].assets:
            first, last = sections[0].assets[0].taken, sections[0].assets[-1].taken
        if first >= last:
            return 0
        end = self.verticalScrollBar().maximum()        # those below the months are not sorted by date
        return end if is_month(sections[-1].bucket) else max(0, min(end, self._tops[len(sections) - 1] - self.viewport().height()))

    def go_newest(self) -> None:
        place = self._newest()
        if place is not None:
            self.verticalScrollBar().setValue(place)
            self._end = place or None

    def at_newest(self) -> bool:
        return self._newest() in (None, self.verticalScrollBar().value())

    def loaded_assets(self) -> list[Asset]:
        return [a for s in self._sections() for a in s.assets or ()]

    # ---- walking through the pictures, for the viewer
    def position(self) -> tuple[int, int] | None:
        return self._cursor

    def find(self, asset_id: str) -> tuple[int, int] | None:
        for si, s in enumerate(self._sections()):
            for i, a in enumerate(s.assets or ()):
                if a.id == asset_id:
                    return si, i
        return None

    def go_to(self, pos: tuple[int, int]) -> None:
        """Move the cursor and selection there, so the library opens where the viewer left."""
        a = self._asset(*pos)
        if a:
            self._cursor = self._anchor = pos
            self.selected.clear()
            self.selected[a.id] = a
            self._reveal(pos)
            self._changed()

    def step(self, pos: tuple[int, int], n: int) -> tuple[int, int] | None:
        sections = self._sections()
        if pos[0] >= len(sections):                 # from another view
            return None
        si, i = pos[0], pos[1] + n
        while si < len(sections) and i >= sections[si].count:
            i -= sections[si].count
            si += 1
        while i < 0:
            si -= 1
            if si < 0:
                return None
            i += sections[si].count
        return (si, i) if si < len(sections) else None

    def asset_at(self, pos: tuple[int, int]) -> Asset | None:
        """None while that month is loading; section_ready tells when to ask again."""
        self._want(self._sections()[pos[0]])
        return self._asset(*pos)

    def all_selected(self) -> bool:
        return bool(self.selected) and len(self.selected) >= self.view_data.total

    def select_all(self) -> None:
        """Everything that is loaded; see Window.select_all."""
        self._awaiting = False
        self.selected = OrderedDict((a.id, a) for s in self._sections() for a in s.assets or ())
        self._changed()

    def clear_selection(self) -> None:
        self._awaiting = False
        self.selected.clear()
        self._changed()

    # ---- geometry
    def _sections(self) -> list[Section]:
        return self.view_data.sections if self.view_data else []

    def _relayout(self) -> None:
        self._rows.clear()
        self._words = self.text and any(a.name or a.note for s in self._sections() for a in s.assets or ())   # Immich's own timeline has no names
        self._tops = [self.pads[0] + (CARD_ABOVE + CARD[1] if self.memories.cards else 0)]
        for i, s in enumerate(self._sections()):
            if s.assets is None:
                columns, _each, height = self._grid()
                body = -(-s.count // columns) * (height + (TEXT_H if self._words else 0) + GAP)
            else:
                rows = self._rows_of(i)
                body = (rows[-1][0] + rows[-1][1] + GAP + (TEXT_H if self._words else 0)) if rows else 0
            self._tops.append(self._tops[-1] + HEADER + body + SECTION_SPACE)
        self._set_range()
        self._put_memories()
        self.verticalScrollBar().setSingleStep(max(20, self.cell // 3))
        self.viewport().update()

    def _put_memories(self) -> None:
        self.memories.setGeometry(MARGIN, self.pads[0] + CARD_ABOVE - self.verticalScrollBar().value(), self._width(), CARD[1])

    def _set_range(self) -> None:
        bar, h = self.verticalScrollBar(), self.viewport().height()
        bar.setRange(0, max(0, (self._tops or [0])[-1] + self.pads[1] - h))
        bar.setPageStep(max(1, h - sum(self.pads)))

    def _width(self) -> int:
        # Always leave room for the scroll bar. If the rows widened when it hides, a view that almost
        # fits would switch it on and off for ever.
        return max(1, self.width() - self.verticalScrollBar().sizeHint().width() - 2 * MARGIN)

    def _grid(self) -> tuple[int, int, int]:
        """(columns, width, height) where all are the same size: when that is chosen, and for months that have not come yet.
        They fill the width, so the size is the nearest one that does."""
        columns = max(1, round((self._width() + GAP) / (self.cell * (1 if self.even else RATIO_GUESS) + GAP)))
        each = max(1, (self._width() - (columns - 1) * GAP) // columns)
        return columns, each, each if self.even else self.cell

    def _rows_of(self, si: int) -> list[tuple[int, int, int, int, float]]:
        """Rows of a section as (top, height, first picture, how many, stretch); top is below the header. See _cells_of.
        Runs through every loaded picture each time the size changes, so it does as little as possible for each."""
        rows = self._rows.get(si)
        if rows is not None:
            return rows
        s, width, cell = self._sections()[si], self._width(), self.cell
        rows, y = [], 0
        below = TEXT_H if self._words else 0        # the words under the pictures belong to the row
        if s.assets is None or self.even:
            n, _each, height = self._grid()
            for first in range(0, s.count, n):
                rows.append((y, height, first, min(n, s.count - first), 0.0))
                y += height + below + GAP
        else:
            ratios = self._ratios.get(si)
            if ratios is None:
                ratios = self._ratios[si] = [max(RATIO_MIN, min(RATIO_MAX, a.ratio)) for a in s.assets]
            first, total, room = 0, 0.0, width + GAP        # room: what is left for the pictures themselves

            def close(end: int, scale: float) -> None:
                nonlocal first, y
                height = round(cell * scale / min(ROW_FIT, max(1 / ROW_FIT, scale)))
                rows.append((y, height, first, end - first, scale))
                y += height + below + GAP
                first = end
            for i, ratio in enumerate(ratios):
                total += ratio
                room -= GAP
                while total * cell >= (room if room > 1 else 1):
                    end, scale = i + 1, max(1, room) / (total * cell)       # how much they must be stretched to fill the width
                    if end - first > 1:
                        shorter = max(1, room + GAP) / ((total - ratio) * cell)
                        if shorter * scale < 1:                 # closer to the right size without the last one
                            end, scale = i, shorter
                    close(end, scale)
                    total, room = (ratio, width) if end == i else (0.0, width + GAP)
                    if end > i:
                        break
            if first < len(ratios):
                close(len(ratios), 1.0)
        self._rows[si] = rows
        return rows

    def _cells_of(self, si: int, row: tuple[int, int, int, int, float]) -> list[tuple[int, int]]:
        """(left, width) of each picture in the row."""
        _y, _h, first, n, scale = row
        if self._sections()[si].assets is None or self.even:
            each = self._grid()[1]
            return [(MARGIN + k * (each + GAP), each) for k in range(n)]
        x, cells = float(MARGIN), []
        for ratio in self._ratios[si][first:first + n]:
            w = ratio * self.cell * scale
            cells.append((round(x), max(1, round(x + w) - round(x))))
            x += w + GAP
        return cells

    def _place(self, si: int, i: int) -> tuple[int, int]:
        """(row, place in the row) of picture i."""
        rows = self._rows_of(si)
        n = bisect_right(rows, i, key=lambda r: r[2]) - 1
        if n < 0 or i >= rows[n][2] + rows[n][3]:
            raise IndexError(i)
        return n, i - rows[n][2]

    def _cell_rect(self, si: int, i: int) -> QRect:
        n, k = self._place(si, i)
        row = self._rows_of(si)[n]
        x, w = self._cells_of(si, row)[k]
        return QRect(x, self._tops[si] + HEADER + row[0], w, row[1])

    def _cells(self, y0: int, y1: int):
        """(section, picture, rectangle) for everything touching y0..y1."""
        below = TEXT_H if self._words else 0        # a row whose words are seen counts as seen
        for si in self._sections_between(y0, y1):
            top, rows = self._tops[si] + HEADER, self._rows_of(si)
            for n in range(max(0, bisect_right(rows, y0 - top, key=lambda r: r[0]) - 1), len(rows)):
                y, h, first, _n, _scale = rows[n]
                if top + y >= y1:
                    break
                if top + y + h + below > y0:
                    for k, (x, w) in enumerate(self._cells_of(si, rows[n])):
                        yield si, first + k, QRect(x, top + y, w, h)

    def _sections_between(self, y0: int, y1: int) -> range:
        first = max(0, bisect_right(self._tops, y0) - 1)
        last = first
        while last < len(self._sections()) and self._tops[last] < y1:
            last += 1
        return range(first, last)

    def _hit(self, pos: QPoint):
        y = pos.y() + self.verticalScrollBar().value()
        si = bisect_right(self._tops, y) - 1
        if not 0 <= si < len(self._sections()):
            return None, None
        if y < self._tops[si] + HEADER:
            return si, None
        words = TEXT_H - 1 if self._words else 0    # the words under a picture belong to it
        for cs, i, r in self._cells(y, y + 1):
            if r.contains(pos.x(), y) or (words and QRect(r.left(), r.bottom() + 1, r.width(), words).contains(pos.x(), y)):
                return cs, i
        return None, None

    def _on_check(self, si: int, i: int, pos: QPoint) -> bool:
        r = self._cell_rect(si, i).translated(0, -self.verticalScrollBar().value())
        return QRect(r.left(), r.top(), CHECK + 14, CHECK + 14).contains(pos)

    def _asset(self, si: int, i: int) -> Asset | None:
        assets = self._sections()[si].assets
        return assets[i] if assets is not None and 0 <= i < len(assets) else None

    # ---- loading
    def _scrolled(self) -> None:
        self.viewport().update()
        self._put_memories()
        if not (self.glide.moving and self._settle.isActive()):     # gliding: fetch along the way
            self._settle.start()
        sections = self._sections()
        if sections:
            si = min(len(sections) - 1, max(0, bisect_right(self._tops, self._y() + 4) - 1))
            if sections[si] is not self._top_section:
                self._top_section = sections[si]
                self.section_shown.emit(sections[si])

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._settle.start()                        # the small pictures may have been let go of meanwhile

    def _thumb_came(self, key: str) -> None:
        if key in self._empty and not self._arrived.isActive():     # not for each of them, nor for those fetched ahead
            self._arrived.start()

    def refresh_thumbs(self) -> None:
        if self.isVisible():                    # otherwise they are asked for when the wall is shown again
            self._request_visible()
        self.viewport().update()

    def glow(self) -> QPixmap | None:
        """Only the colours of what is seen."""
        return glass.glow(self.behind(QRect(self.viewport().mapToGlobal(QPoint(0, 0)), self.viewport().size())).toImage(), calm=False)

    def _request_visible(self) -> None:
        if self.glide.moving:
            self._settle.start()                # the colours at the side wait until the pictures are at rest
        else:
            self.rested.emit()
        y, h = self.verticalScrollBar().value(), self.viewport().height()
        near: list[tuple[str, str, str]] = self.memories.keys()
        if y != self._asked_at:
            self._asked_at, self._up = y, y < self._asked_at
        up = self._up
        above, below = (SCREENS_AHEAD, SCREENS_BEHIND) if up else (SCREENS_BEHIND, SCREENS_AHEAD)
        over, under = (max(0, y - int(h * above)), y), (y + h, y + h + int(h * below))
        for y0, y1 in ((y, y + h), over, under) if up else ((y, y + h), under, over):
            for si in self._sections_between(y0, y1):
                self._want(self._sections()[si])
            for si, i, _r in self._cells(y0, y1):
                a = self._asset(si, i)
                if a:
                    near.append((a.cache_key, "asset", a.id))
        self.thumbs.want(near[:THUMBS_IN_MEMORY * 2 // 3])          # or the last ones would push out the first

    # ---- painting
    def paintEvent(self, _e) -> None:
        self._empty.clear()
        t = theme()
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), t.canvas)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        sections = self._sections()
        if not sections:
            box = self.viewport().rect().adjusted(0, self.pads[0], 0, -self.pads[1])
            paint_icon(p, "photos", QRectF(box.center().x() - 20, box.center().y() - 56, 40, 40), t.muted)
            p.setFont(font())
            p.setPen(t.muted)
            p.drawText(box.adjusted(40, 30, -40, 30), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.message)
            return
        off, h = self.verticalScrollBar().value(), self.viewport().height()
        for si in self._sections_between(off, off + h):
            self._paint_header(p, si, self._tops[si] - off)
        for si, i, r in self._cells(off, off + h):
            self._paint_cell(p, r.translated(0, -off), self._asset(si, i), (si, i))
        if self._band:
            band = self._band.normalized().translated(0, -off)
            fill = QColor(t.accent)
            fill.setAlpha(40)
            p.setPen(QPen(t.accent, 1))
            p.setBrush(fill)
            p.drawRoundedRect(band, 3, 3)

    def behind(self, area: QRect) -> QPixmap:
        """What lies under a bar, out of focus. area: on the screen."""
        r, t = QRect(self.viewport().mapFromGlobal(area.topLeft()), area.size()), theme()
        off = self.verticalScrollBar().value()

        def draw(p: QPainter) -> None:
            for card, a in self.memories.seen():
                pm = self.thumbs.get(a.cache_key)
                if pm and not card.isEmpty():
                    tiny = self._small.get(pm)
                    p.drawPixmap(QRectF(card.translated(self.memories.pos() - r.topLeft())), tiny, QRectF(tiny.rect()))
            p.translate(-r.x(), -r.y() - off)
            for si, i, cell in self._cells(max(0, off + r.top() - glass.BLUR), off + r.bottom() + glass.BLUR):
                a = self._asset(si, i)
                pm = self.thumbs.get(a.cache_key) if a else None
                if pm:
                    tiny = self._small.get(pm)
                    p.drawPixmap(QRectF(cell), tiny, QRectF(tiny.rect()))
                else:
                    p.fillRect(cell, glass.calm(t.placeholder))
        return glass.out_of_focus(r.size(), draw)

    def _paint_header(self, p: QPainter, si: int, y: int) -> None:
        t, s = theme(), self._sections()[si]
        p.setFont(font(16, strong=True))
        p.setPen(t.text)
        box = QRect(MARGIN, y, self._width(), HEADER)
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter, s.title)
        x = p.fontMetrics().horizontalAdvance(s.title) + 10
        p.setFont(font(CAPTION))
        p.setPen(t.muted)
        text = tr("Velg alle") if self._hover == (si, None) and s.assets else number(s.count)
        p.drawText(box.adjusted(x, 2, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)

    def _paint_cell(self, p: QPainter, r: QRect, a: Asset | None, pos: tuple[int, int]) -> None:
        t, box = theme(), QRectF(r)
        chosen = bool(a) and a.id in self.selected
        pm = self.thumbs.get(a.cache_key) if a else None
        if pm is None:
            if a:
                self._empty.add(a.cache_key)
            path = QPainterPath()
            path.addRoundedRect(box, 4, 4)
            p.fillPath(path, t.placeholder)
        else:
            shape, w, h = box.width() / box.height(), float(pm.width()), float(pm.height())
            if w / h > shape:                           # fill the cell; at most a sliver is cut off
                source = QRectF((w - h * shape) / 2, 0, h * shape, h)
            else:
                source = QRectF(0, (h - w / shape) / 3, w, w / shape)       # faces are mostly above the middle
            p.drawPixmap(box.topLeft(), self._tiles.get(pm, box.size().toSize(), source, 4, p.device().devicePixelRatio()))
        if a is None:
            return
        here = self._cursor == pos and self.hasFocus()
        if chosen:                                      # on top: the picture itself stays as it was
            tint = QColor(t.accent)
            tint.setAlpha(CHOSEN_TINT)
            p.setBrush(tint)
            self._frame(p, box, t.accent, 0, CHOSEN_FRAME)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if here:                                        # inside the frame of a chosen one, to tell it from the others
            self._frame(p, box, QColor("white") if chosen else t.accent, CHOSEN_FRAME if chosen else 0, 1 if chosen else 2)
        if a.favorite:
            self._shade(p, QRectF(box.right() - 30, box.bottom() - 30, 24, 24))
            paint_icon(p, "star_fill", QRectF(box.right() - 25, box.bottom() - 25, 14, 14), t.star)
        if not a.is_image:
            secs = (a.duration or 0) // 1000
            pill = QRectF(box.left() + 6, box.bottom() - 30, 62 if a.duration else 26, 24)
            self._shade(p, pill)
            paint_icon(p, "play", QRectF(pill.left() + 8, pill.top() + 7, 10, 10), QColor("white"))
            p.setFont(font(CAPTION))
            p.setPen(QColor("white"))
            if a.duration:                              # not every kind of file says how long it is
                p.drawText(pill.adjusted(22, 0, -6, 0), Qt.AlignmentFlag.AlignCenter, f"{secs // 60}:{secs % 60:02}")
        if chosen or self._hover == pos:
            tick = QRectF(r.left() + 7, r.top() + 7, CHECK, CHECK)
            p.setPen(QPen(QColor("white"), 1.5))
            p.setBrush(t.accent if chosen else QColor(0, 0, 0, 90))
            p.drawEllipse(tick)
            if chosen:
                paint_icon(p, "check", tick.adjusted(5, 5, -5, -5), t.on_accent)
        if self.text and (a.name or a.note):          # the words under a picture belong to it
            p.setFont(font(CAPTION))
            p.setPen(t.muted)
            strip = QRect(r.left(), r.bottom() + 1, r.width(), TEXT_H - 1)
            p.drawText(strip, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(a.name or a.note, Qt.TextElideMode.ElideRight, strip.width()))

    @staticmethod
    def _frame(p: QPainter, box: QRectF, colour: QColor, inset: float, width: float) -> None:
        d = inset + width / 2
        p.setPen(QPen(colour, width))
        p.drawRoundedRect(box.adjusted(d, d, -d, -d), max(1, 5 - d), max(1, 5 - d))

    @staticmethod
    def _shade(p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)

    # ---- selection
    def _changed(self) -> None:
        self.viewport().update()
        self.selection_changed.emit()

    def _select_range(self, a: tuple[int, int], b: tuple[int, int], add: bool = False) -> None:
        """add: with Ctrl as well, what is chosen from before stays."""
        lo, hi = sorted((a, b))
        missing = False
        if not add:
            self.selected.clear()
        for si in range(lo[0], hi[0] + 1):
            s = self._sections()[si]
            if s.assets is None:
                missing = True
                continue
            start = lo[1] if si == lo[0] else 0
            end = hi[1] + 1 if si == hi[0] else len(s.assets)
            self.selected.update((x.id, x) for x in s.assets[start:end])
        if missing:
            self.notice.emit(tr("Noen måneder i utvalget er ikke lastet ennå og ble ikke med. Bla gjennom dem først."))

    def _select_section(self, si: int, add: bool) -> None:
        s = self._sections()[si]
        if s.assets is None:
            return
        whole = all(a.id in self.selected for a in s.assets)
        if not add:
            self.selected.clear()
        if whole:                               # a second click takes them away again
            for a in s.assets:
                self.selected.pop(a.id, None)
        else:
            self.selected.update((a.id, a) for a in s.assets)
        self._changed()

    def mousePressEvent(self, e) -> None:
        pos = e.position().toPoint()
        si, i = self._hit(pos)
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._held = self._alone = None
        a = self._asset(si, i) if i is not None else None
        if e.button() == Qt.MouseButton.RightButton:
            if a:
                if a.id not in self.selected:
                    self.selected.clear()
                    self.selected[a.id] = a
                    self._cursor = self._anchor = (si, i)
                    self._changed()
                self.menu_wanted.emit(e.globalPosition().toPoint())
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if a:
            self._cursor = (si, i)
            if shift and self._anchor:
                self._select_range(self._anchor, self._cursor, ctrl or self._on_check(si, i, pos))
            elif ctrl or self._on_check(si, i, pos):
                if self.selected.pop(a.id, None) is None:
                    self.selected[a.id] = a
                self._anchor = self._cursor
            else:
                self._held, self._anchor = pos, self._cursor
                if a.id in self.selected and len(self.selected) > 1:
                    self._alone = a             # not yet: all of them may be pulled
                else:
                    self.selected.clear()
                    self.selected[a.id] = a
            self._changed()
        elif si is not None and i is None:
            self._select_section(si, ctrl)
        else:
            if not ctrl:
                self.selected.clear()
            self._band_base = OrderedDict(self.selected)
            self._press = pos + QPoint(0, self.verticalScrollBar().value())
            self._changed()

    def mouseMoveEvent(self, e) -> None:
        pos = e.position().toPoint()
        if self._held is not None and e.buttons() & Qt.MouseButton.LeftButton:
            if (pos - self._held).manhattanLength() >= QApplication.startDragDistance():
                self._held = self._alone = self._hover = None
                self.drag_wanted.emit()
            return
        if self._press is None:
            si, i = self._hit(pos)
            hover = None if si is None else (si, i)
            if hover != self._hover:
                self._hover = hover
                self.viewport().update()
            return
        bar = self.verticalScrollBar()
        if pos.y() < self.pads[0] + 20:
            bar.setValue(bar.value() - 30)
        elif pos.y() > self.viewport().height() - self.pads[1] - 20:
            bar.setValue(bar.value() + 30)
        self._band = QRect(self._press, pos + QPoint(0, bar.value()))
        band = self._band.normalized()
        self.selected = OrderedDict(self._band_base)
        for si, i, r in self._cells(band.top(), band.bottom()):
            a = self._asset(si, i)
            if a and r.intersects(band):
                self.selected[a.id] = a
        self._changed()

    def leaveEvent(self, _e) -> None:
        self._hover = None
        self.viewport().update()

    def mouseReleaseEvent(self, _e) -> None:
        self._press = self._band = self._held = None
        alone, self._alone = self._alone, None
        if alone and (alone := self.selected.get(alone.id)):        # as it is now
            self.selected.clear()
            self.selected[alone.id] = alone
            self._changed()
        self.viewport().update()

    def grip(self) -> QPixmap:
        """The picture the mouse took hold of, as it is shown."""
        here = self._cell_rect(*self._cursor).translated(0, -self.verticalScrollBar().value()) if self._cursor else QRect()
        return self.viewport().grab(here.intersected(self.viewport().rect()))

    def mouseDoubleClickEvent(self, e) -> None:
        pos = e.position().toPoint()
        si, i = self._hit(pos)
        a = self._asset(si, i) if i is not None else None
        if a and e.button() == Qt.MouseButton.LeftButton:
            if self._on_check(si, i, pos):
                self.mousePressEvent(e)             # two quick ticks, not "open"
            else:
                self.opened.emit(a)

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        step = {K.Key_Left: -1, K.Key_Right: 1, K.Key_Up: "up", K.Key_Down: "down"}.get(e.key())
        if step is not None and self._sections():
            self._move(step, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier), bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))
        elif e.key() in (K.Key_Return, K.Key_Enter) and self._cursor:
            a = self._asset(*self._cursor)
            if a:
                self.opened.emit(a)
        elif e.key() in (K.Key_Home, K.Key_End):
            bar = self.verticalScrollBar()
            bar.setValue(0 if e.key() == K.Key_Home else bar.maximum())
        else:
            super().keyPressEvent(e)

    def _move(self, step: int | str, extend: bool, add: bool = False) -> None:
        if self._cursor is None:
            y = self._y()
            seen = list(self._cells(y, y + self.viewport().height() - sum(self.pads)))
            target = next(((si, i) for si, i, r in seen if r.top() >= y), seen[0][:2] if seen else (0, 0))
        elif isinstance(step, str):
            target = self._vertical(self._cursor, step == "down")
        else:
            target = self.step(self._cursor, step)
        if target is None:
            return
        self._cursor = si, i = target
        self._reveal(self._cursor)
        a = self._asset(si, i)
        if extend and self._anchor:
            self._select_range(self._anchor, self._cursor, add)
        elif a:
            self.selected.clear()
            self.selected[a.id] = a
            self._anchor = self._cursor
        else:                                   # never leave the previous picture selected behind the cursor
            self.selected.clear()
        self._awaiting = a is None and not extend
        self._changed()

    def _vertical(self, pos: tuple[int, int], down: bool) -> tuple[int, int] | None:
        """The picture nearest straight above or below."""
        si, middle = pos[0], self._cell_rect(*pos).center().x()
        row = self._place(*pos)[0] + (1 if down else -1)
        if row < 0 or row >= len(self._rows_of(si)):
            si += 1 if down else -1
            while 0 <= si < len(self._sections()) and not self._rows_of(si):
                si += 1 if down else -1
            if not 0 <= si < len(self._sections()):
                return None
            row = 0 if down else len(self._rows_of(si)) - 1
        there = self._rows_of(si)[row]
        cells = self._cells_of(si, there)
        return si, there[2] + min(range(len(cells)), key=lambda n: abs(cells[n][0] + cells[n][1] / 2 - middle))

    def _reveal(self, pos: tuple[int, int]) -> None:
        r, bar = self._cell_rect(*pos), self.verticalScrollBar()
        free = self.viewport().height() - self.pads[1]
        if r.top() - HEADER == self._tops[0] and r.bottom() + GAP <= free:
            bar.setValue(0)                     # the first row, with what lies above it
        elif r.top() - HEADER < self._y():
            bar.setValue(r.top() - HEADER - self.pads[0])
        elif r.bottom() + GAP > bar.value() + free:
            bar.setValue(r.bottom() + GAP - free)

    def resizeEvent(self, e) -> None:
        if e.oldSize().width() != e.size().width():
            self._keep_place(self._relayout)
        else:
            self._set_range()
        self._settle.start()
