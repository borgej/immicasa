"""What is chosen, in the row at the bottom: the facts about one picture, or how many there are and how large together."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.language import many, tr, number
from core.api import ImmichError
from core.config import CHOSEN_FEW, CHOSEN_LEAST, CHOSEN_MOST, KIND_PAGE
from core.library import Asset, day_title, file_size, clock, pictures
from ui.tasks import Tasks
from ui.theme import CAPTION, font, theme


class Sizes(QObject):
    """File sizes, fetched for what is chosen and remembered. Immich has them only one by one, or in pages by date."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks = Tasks(self)
        self.tasks.pool.setMaxThreadCount(1)
        self.set_client(None)

    def set_client(self, client) -> None:
        self._client, self._turn = client, getattr(self, "_turn", 0) + 1
        self._known: dict[str, int] = {}
        self._facts: tuple[str, dict] | None = None
        self._wanted: list[Asset] = []
        self._given_up: set[str] = set()
        self._years: dict[str, int | None] = {}         # the next page of each year, None when it has been gone through
        self._busy = False

    def forget(self) -> None:
        """Something has changed: new pictures, or one that has been edited."""
        self._turn += 1                                 # what is on its way is about how things were
        self._busy, self._facts = False, None
        self._years.clear()
        if self._client and self._client.is_local:      # those files may be other ones now, and are quickly asked for
            self._known.clear()

    def want(self, assets: list[Asset]) -> None:
        self._wanted, self._given_up = assets, set()
        self._go()

    def facts(self) -> dict | None:
        """Everything about the only one that is chosen."""
        if len(self._wanted) == 1 and self._facts and self._facts[0] == self._wanted[0].id:
            return self._facts[1]
        return None

    def total(self) -> tuple[int, int, int]:
        """Bytes so far, how many are still to come, and how many nobody could tell."""
        got = [self._known.get(a.id) for a in self._wanted]
        lost = sum(a.id in self._given_up for a in self._wanted) if self._given_up else 0
        return sum(x or 0 for x in got), sum(x is None for x in got) - lost, lost

    def _go(self) -> None:
        if self._busy or self._client is None:
            return
        c, one = self._client, len(self._wanted) == 1
        missing = [a for a in self._wanted if a.id not in self._known and a.id not in self._given_up]
        if one and self.facts() is None and self._wanted[0].id not in self._given_up:
            ident = self._wanted[0].id
            self._run(lambda: c.asset(ident), lambda info: self._one(ident, info), [ident])
        elif not missing:
            return
        elif c.is_local:
            ids = [a.id for a in missing]
            self._run(lambda: c.sizes(ids), lambda got: self._several(got, ids), ids)
        elif len(missing) <= CHOSEN_FEW:
            ids = [a.id for a in missing[:10]]          # a few at a time, so that a new choice is soon heard
            self._run(lambda: _each(c, ids), lambda got: self._several(got, ids), ids)
        else:
            self._page(missing)

    def _page(self, missing: list[Asset]) -> None:
        """Many: a thousand at a time, from the year most of them were taken. The last few are asked for one by one."""
        c, years = self._client, {}
        for a in missing:
            years.setdefault(a.taken[:4], []).append(a.id)
        gone = [i for year, ids in years.items() if self._years.get(year, 1) is None for i in ids]
        if gone:                                        # been through all of it, and they were not there
            self._given_up.update(gone)
            self.changed.emit()
            return self._go()
        year = max(years, key=lambda y: len(years[y]))
        page = self._years.get(year, 1)
        start, end = _moved(year + "-01-01", -2), _moved(year + "-12-31", 2)        # days differ between time zones

        def work():
            return c.search("", False, page, KIND_PAGE, withExif=True, withDeleted=True,
                            takenAfter=start + "T00:00:00.000Z", takenBefore=end + "T23:59:59.999Z")

        def done(result):
            following = result.get("nextPage")
            self._years[year] = int(following) if following else None
            self._several({d["id"]: _size(d) for d in result["items"]}, [])
        self._run(work, done, years[year])

    def _run(self, work, done, ids: list[str]) -> None:
        turn, self._busy = self._turn, True

        def finish(result):
            if turn == self._turn:
                self._busy = False
                done(result)
                self._go()

        def failed(_exc):
            if turn == self._turn:
                self._busy = False
                self._given_up.update(ids)
                self.changed.emit()
                self._go()
        self.tasks.run(work, finish, failed, quiet=True)

    def _one(self, ident: str, info: dict) -> None:
        self._facts, self._known[ident] = (ident, info), _size(info)
        self.changed.emit()

    def _several(self, got: dict, asked: list[str]) -> None:
        self._known.update(got)
        self._given_up.update(i for i in asked if i not in got)
        self.changed.emit()


def _each(client, ids: list[str]) -> dict[str, int]:
    """Without those that are gone."""
    got = {}
    for i in ids:
        try:
            got[i] = _size(client.asset(i))
        except ImmichError as exc:
            if not exc.status:                          # no answer at all: the others would only wait as long
                break
    return got


def _size(info: dict) -> int:
    return (info.get("exifInfo") or {}).get("fileSizeInByte") or 0


def _moved(day: str, n: int) -> str:
    try:
        return (date.fromisoformat(day) + timedelta(days=n)).isoformat()
    except (ValueError, OverflowError):                 # the camera's clock was never set
        return day


def in_words(images: int, videos: int) -> str:
    parts = [pictures(images)] * bool(images)
    parts += [many(videos, "1 video", "{n} videoer")] * bool(videos)
    return tr(" og ").join(parts)


class Chosen(QWidget):
    """Two lines. They are shortened, never cut, when there is little room."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.title, self.detail, self.beside = "", "", ""
        self._single = False                            # what is shown is about one picture
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setMinimumWidth(CHOSEN_LEAST)

    def show_text(self, title: str, detail: str, beside: str = "") -> None:
        """beside: after the title, when there is room for it. detail is then where the file is."""
        if (title, detail, beside) == (self.title, self.detail, self.beside):
            return
        self.title, self.detail, self.beside = title, detail, beside
        words = "\n".join(x for x in (title, beside, detail) if x)
        self.setToolTip(words)
        self.setAccessibleName(words.replace("\n", ", "))
        self.updateGeometry()
        self.update()

    def show_chosen(self, assets: list[Asset], held: int, sizes: Sizes) -> None:
        images = sum(a.is_image for a in assets)
        words = in_words(images, len(assets) - images)
        kept = tr(", {held} holdt", held=number(held)) if held else ""
        single, self._single = self._single, len(assets) == 1
        if self._single:
            info = sizes.facts()
            if info:
                when, wide, high = info["localDateTime"], info.get("width"), info.get("height")
                facts = [f"{day_title(when[:10])} {clock(when[11:16])}", f"{wide} × {high}" if wide and high else "",
                         file_size(sizes.total()[0]) if sizes.total()[0] else ""]
                about = ", ".join(x for x in facts if x) + kept
                self.show_text(info["originalFileName"], *((info["folder"], about) if info.get("folder") else (about,)))
            elif sizes.total()[2] or not single or not self.title or not self.isVisible():
                self.show_text(words + kept, "")        # until then the last one stays: no flicker
            return
        much, waiting, lost = sizes.total()
        if waiting:
            share = 100 * (len(assets) - waiting) // max(1, len(assets))
            detail = tr("Regner ut størrelsen …") + (f" {share} %" if share else "")
        else:
            detail = tr("Minst {size} til sammen" if lost else "{size} til sammen", size=file_size(much)) if much else ""
        self.show_text(words + kept, detail)

    def _beside_room(self) -> int:
        return QFontMetrics(font(CAPTION)).horizontalAdvance(self.beside) + 12 if self.beside else 0

    def sizeHint(self) -> QSize:
        wide = max(QFontMetrics(font(14, strong=True)).horizontalAdvance(self.title) + self._beside_room(),
                   QFontMetrics(font(CAPTION)).horizontalAdvance(self.detail))
        return QSize(min(CHOSEN_MOST, max(CHOSEN_LEAST, wide + 4)), 44)

    def paintEvent(self, _e) -> None:
        p, t, half = QPainter(self), theme(), self.height() // 2
        A = Qt.AlignmentFlag
        used = QFontMetrics(font(14, strong=True)).horizontalAdvance(self.title)
        if self.beside and used + self._beside_room() <= self.width():
            p.setFont(font(CAPTION))
            p.setPen(t.muted)
            p.drawText(self.rect().adjusted(used + 12, 0, 0, -half - 1), A.AlignBottom | A.AlignLeft, self.beside)
        for text, face, colour, where, how in (
                (self.title, font(14, strong=True), t.text, self.rect().adjusted(0, 0, 0, -half if self.detail else 0),
                 Qt.TextElideMode.ElideMiddle),
                (self.detail, font(CAPTION), t.muted, self.rect().adjusted(0, half, 0, 0),
                 Qt.TextElideMode.ElideMiddle if self.beside else Qt.TextElideMode.ElideRight)):
            p.setFont(face)
            p.setPen(colour)
            down = A.AlignVCenter if not self.detail else A.AlignBottom if text is self.title else A.AlignTop
            p.drawText(where, down | A.AlignLeft, p.fontMetrics().elidedText(text, how, self.width()))
