"""Searching the pictures on the PC by what is in them. Another process sees each picture once (core/look.py); this feeds it, writes
down what it says, and tells how far it has come. It gives way while faces are being found."""

from __future__ import annotations

import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from core import config, parts, settings
from core.catalog import cut_off
from core.config import COLOUR_BATCH, COLOUR_TELL_S, FACE_AHEAD, LIKE_MOST, LOOK_IDLE_S, LOOK_STRICT, LOOK_USUAL, LOOKS, SEEN_AGAIN_S
from core.engine import Engine, Stopped
from core.language import number, tr
from core.library import Asset, Section, View, asset_from_dto, file_size
from core.wanted import ANY, local_fields, told
from ui.colour_bar import AtHand, _give_way
from ui.dialogs import buttons
from ui.faces import CRASHES, DONE, FETCHING, OFF, PAUSED, WAITING, WORKING, bring
from ui.glass import Dialog
from ui.theme import icon, theme

def square(image: QImage, side: int = LOOKS[LOOK_USUAL][0]) -> bytes:
    """As the model wants it: the whole picture, pressed into a square."""
    image = image.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    data, line = bytes(image.constBits()), image.bytesPerLine()
    return b"".join(data[y * line:y * line + side * 3] for y in range(side))


class Seeing(QObject):
    changed = Signal()                          # `state` or `facts`
    failed = Signal(object)                     # why it stopped
    first = Signal()                            # the user wants this before the others
    key = "content"                             # its settings, and its folder
    go_first = tr("Ta dette først. Ansiktsgjenkjenningen fortsetter etterpå")
    _said = Signal(object, str, object)

    def __init__(self, conf: dict, parent=None):
        super().__init__(parent)
        self.conf, self.folder = conf, settings.data_dir() / self.key
        self.state, self.facts, self.fetched, self.size = OFF, {"left": 0, "seen": 0}, 0, 0
        self.engine: Engine | None = None
        self._catalog = self._thumbs = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._late, self._making, self._counted = False, threading.Lock(), 0.0
        self._said.connect(self._pass_on)

    @property
    def ready(self) -> bool:
        return parts.ready(self.folder, self.mark)

    @property
    def model(self) -> str:
        return self.conf["content_model"] if self.conf["content_model"] in parts.LOOKERS else LOOK_USUAL

    @property
    def wanted(self) -> tuple:
        return parts.looker(self.model)

    @property
    def mark(self) -> str:
        return parts.stamp(self.model)

    @property
    def on(self) -> bool:
        return self.conf[self.key]

    @property
    def held(self) -> bool:
        """The user has paused it, or something else was to go first."""
        return self.conf[self.key + "_paused"]

    def _facts(self, catalog) -> dict[str, int]:
        return catalog.seen_facts(self.model)

    def another_model(self) -> None:
        """Everything is gone through once more."""
        self.stop()
        with self._making:
            engine, self.engine = self.engine, None
        if engine:
            engine.close()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._cancel.is_set() and self.state not in (WAITING, PAUSED))

    def _keep(self, **values) -> None:
        """on, paused, after"""
        self.conf.update({self.key if k == "on" else f"{self.key}_{k}": v for k, v in values.items() if k != "after" or self.key == "content"})
        settings.save(self.conf)

    def _now(self, state: str) -> None:
        self.state = state
        self.changed.emit()

    # ---- what the user does
    def turn_on(self) -> None:
        self._keep(on=True, paused=False, after=False)
        self.start(self._catalog, self._thumbs)

    def turn_off(self, remove: bool) -> None:
        """What has been seen stays in the library, in case it is turned on again."""
        self._keep(on=False, paused=False, after=False)
        self.stop()
        with self._making:
            before, engine, self.engine = self._thread, self.engine, None

        def end() -> None:
            if engine:
                engine.close()
            if before:
                before.join()
            if remove:
                parts.remove(self.folder)
        self._thread = threading.Thread(target=end, daemon=True)
        self._thread.start()
        self._now(OFF)

    def go_on(self) -> None:
        self._keep(paused=False, after=False)
        self.first.emit()

    def pause(self, after: bool = False) -> None:
        """after: only until the other work is done, and then it goes on by itself."""
        self._keep(paused=True, after=after)
        self._hold(PAUSED)

    # ---- the work
    def wait(self, catalog, thumbs) -> None:
        """Something else goes first. How much is left is told meanwhile."""
        self._catalog, self._thumbs = catalog, thumbs
        if self.on:
            self._hold(PAUSED if self.held else WAITING)

    def rest(self) -> None:
        """The pictures on the PC are not shown any more, so nothing is waited for."""
        if self.state == WAITING:
            self.stop()
            self._now(OFF)

    def _hold(self, state: str) -> None:
        """Nothing is looked at. Now and then what is left is counted: there may be new pictures."""
        catalog, same = self._catalog, self.state == state
        if same and (self._thread and self._thread.is_alive() or time.monotonic() - self._counted < SEEN_AGAIN_S):
            return
        self.stop()
        before, cancel = self._thread, threading.Event()
        self._cancel, self._late, self._counted = cancel, False, time.monotonic()
        if not same:
            self._now(state)
        if catalog is None:
            return

        def count() -> None:
            try:
                if before:
                    before.join()
                self._say(cancel, "left", self._facts(catalog))
            except Exception:                   # it is only what is told: the work says what is wrong
                pass
            finally:
                catalog.leave()
        self._thread = threading.Thread(target=count, daemon=True)
        self._thread.start()

    def start(self, catalog, thumbs) -> None:
        self._catalog, self._thumbs = catalog, thumbs
        if catalog is None or self.running:
            self._late = self.running
            return
        self._late = False
        if not self.on:
            return self._now(OFF)
        if self.held:
            return self._hold(PAUSED)
        before, cancel = self._thread, threading.Event()
        self._cancel = cancel
        self._now(WORKING if self.ready else FETCHING)

        def work() -> None:
            try:
                if before:
                    before.join()
                if not self.ready:
                    wanted = self.wanted
                    self.size = parts.size(parts.missing(self.folder, wanted))
                    if not bring(self.folder, wanted, self.mark, cancel, lambda n: self._say(cancel, "fetched", n)):
                        return
                self._look_through(cancel, catalog, thumbs)
                self._say(cancel, "over", None)
            except Exception as exc:
                self._say(cancel, "failed", exc)
            finally:
                catalog.leave()
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._cancel.set()

    def close(self) -> None:
        self.stop()
        if self.engine:
            self.engine.close()
        if self._thread:
            self._thread.join(2)

    def _say(self, cancel, what: str, value) -> None:
        try:
            self._said.emit(cancel, what, value)
        except RuntimeError:                    # the window closed meanwhile
            pass

    def _pass_on(self, cancel, what: str, value) -> None:
        if cancel is not self._cancel or cancel.is_set():
            return
        if what == "fetched":
            self.fetched = value
            self.changed.emit()
        elif what == "left":
            self.facts = value
            self.changed.emit()
        elif what == "facts":
            self.facts = value
            self._now(WORKING)
        elif what == "over":
            cancel.set()
            self._now(DONE)
            if self._late:
                self.start(self._catalog, self._thumbs)
        else:
            cancel.set()
            self._keep(paused=True, after=False)     # not again and again: the user presses when it can be tried
            self._now(PAUSED)
            self.failed.emit(value)

    def _running_engine(self) -> Engine:
        with self._making:                      # the work and a search may both be the first to need it
            if not self.on:
                raise Stopped("turned off")
            if self.engine is None:
                self.engine = self._make()
            return self.engine

    def _make(self) -> Engine:
        return Engine(self.folder, self.folder / parts.LIBRARIES, "look", LOOK_IDLE_S)

    def _look_through(self, cancel, catalog, thumbs) -> None:
        model = self.model
        self._say(cancel, "facts", catalog.seen_facts(model))
        at_hand, passed, away = AtHand(catalog), set(), set()       # pictures that could not be opened now, and folders that are not there
        crashed, told, engine = 0, time.monotonic(), self._running_engine()      # the same one all the way: when it is closed, so is this

        def draw(row) -> bytes | None:
            """The pixels, nothing for one nobody can draw, or None when it could not be opened now."""
            path = ""
            try:
                if cancel.is_set():
                    return None
                path = catalog.path(row[0])
                image = thumbs.fetch(at_hand, Asset(row[0], "", thumbhash=row[3]).cache_key, "asset", row[0])
                if not image.isNull():
                    return square(image, LOOKS[model][0])
                with open(path, "rb") as fh:
                    return b"" if fh.read(1) else None
            except Exception:                   # not only OSError: it may have left the library
                if path and (folder := cut_off(path)):
                    away.add(folder)
                return None
        with ThreadPoolExecutor(2, thread_name_prefix="content", initializer=_give_way) as pool:
            while not cancel.is_set() and (rows := deque(catalog.without_sight(COLOUR_BATCH, passed, away, model))):
                engine.ask("ready")     # if that fails, no picture is to blame
                waiting: deque = deque()
                found = []
                while (rows or waiting) and not cancel.is_set():
                    while rows and len(waiting) < FACE_AHEAD:
                        row = rows.popleft()
                        waiting.append((row, pool.submit(draw, row)))
                    row, drawn = waiting.popleft()
                    data = drawn.result()
                    if data is None:
                        passed.add(row[0])
                        continue
                    try:
                        found.append((*row[:3], engine.ask("see", data) if data else b""))
                    except Stopped:
                        if cancel.is_set():
                            break
                        crashed += 1
                        if crashed >= CRASHES:
                            raise
                        passed.add(row[0])
                    except ValueError:
                        passed.add(row[0])
                    if time.monotonic() - told > COLOUR_TELL_S:
                        told = time.monotonic()
                        catalog.set_sight(found, model)
                        found = []
                        self._say(cancel, "facts", catalog.seen_facts(model))
                catalog.set_sight(found, model)
        self._say(cancel, "facts", catalog.seen_facts(model))

    # ---- searching. Not on the GUI thread
    def warm(self) -> None:
        if self.ready:
            self._running_engine().ask("warm")

    def like(self, catalog, asset_id: str) -> list[Asset]:
        """The pictures with something like it in them, the best first. Not while it is turned off or being fetched."""
        if not (self.conf["content"] and self.ready):
            return []
        ids = self._running_engine().ask("like", str(catalog.database), asset_id, LIKE_MOST, self.model, self.conf["content_like"])
        there = {d["id"]: asset_from_dto(d) for d in catalog.some(ids)}
        return [there[i] for i in ids if i in there]

    def view(self, catalog, text: str, wanted: dict, kind: str = "", colour: str = "", besides: bool = False, by: str = "") -> View:
        """The pictures that fit the words, the best first, as in Immich, or in the order the user has chosen. besides: without those that are found by name."""
        said = local_fields(wanted)
        hidden = () if said.pop("shots", False) else catalog.hidden
        filters = {k: v for k, v in ({"kind": kind, "colour": colour, "hidden": hidden} | said).items() if v}
        among = catalog.those(**filters) if filters else None       # the best of these, and not these of the best
        if besides:
            named = set(catalog.those(query=text, where=ANY, **filters))
            among = [i for i in (catalog.those() if among is None else among) if i not in named]
        best, near = self.conf["content_best"] or not by, self.conf["content_near"]
        if not best:                            # those that hardly fit would be among the others, and not at the end
            near += (1 - near) * LOOK_STRICT
        ids = self._running_engine().ask("search", str(catalog.database), text, self.conf["content_most"] * 100, among, self.model, near) if self.conf["content"] and self.ready else []
        if ids and not best:
            ids = catalog.in_order(ids, by)
        there = {d["id"]: asset_from_dto(d) for d in catalog.some(ids)}
        assets = [there[i] for i in ids if i in there]
        title = tr("Søk: {query}", query=", ".join(filter(None, (text, told(wanted)))))
        return View(title, [Section(title, len(assets), assets=assets)] if assets else [], ranked=True)


def and_inside(view: View, found: View) -> View:
    """The hits by name, and below them those by what is in the pictures, the best first."""
    assets = [a for s in found.sections for a in s.assets or ()]
    if not assets:
        return view
    view.sections.append(Section(tr("Med dette i bildet"), len(assets), config.INSIDE, assets))
    view.ranked = len(view.sections) == 1
    return view


def words(s: Seeing) -> tuple[str, str]:
    """What is going on, and how far it has come."""
    left, seen = s.facts["left"], s.facts["seen"]
    if s.state == FETCHING:
        return tr("Laster ned smart søk"), tr("{part} av {all}", part=file_size(s.fetched), all=file_size(s.size))
    if s.state == WORKING:
        return tr("Ser på innholdet"), tr("{seen} av {all}", seen=number(seen), all=number(seen + left)) if seen or left else ""
    if s.state == WAITING:
        return tr("Innholdssøk venter"), tr("{seen} av {all}", seen=number(seen), all=number(seen + left)) if left else ""
    if s.state == PAUSED:
        return tr("Innholdssøk venter") if s.conf["content_after"] else tr("Innholdssøk på pause"), tr("{n} gjenstår", n=number(left)) if left else ""
    return "", ""


class AboutDialog(Dialog):
    """What it is, what is fetched and from where, before anything is done."""

    def __init__(self, parent, name: str, head_: str, lines: tuple, fetched: bool, size: int, source: str):
        super().__init__(parent)
        self.setWindowTitle(name)
        self.setFixedWidth(520)
        self._marks: list[tuple[QLabel, str]] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*config.DIALOG_MARGINS)
        lay.setSpacing(14)
        title = QLabel(head_)
        title.setProperty("title", True)
        lay.addWidget(title)
        for glyph, head, text in (*lines, *([] if fetched else [("download", tr("Laster ned {size}", size=file_size(size)), source)])):
            row = QHBoxLayout()
            row.setSpacing(16)
            mark = QLabel()
            self._marks.append((mark, glyph))
            name, more = QLabel(head), QLabel(text, wordWrap=True)
            name.setProperty("heading", True)
            more.setProperty("muted", True)
            both = QVBoxLayout()
            both.setSpacing(2)
            both.addWidget(name)
            both.addWidget(more)
            both.addStretch()
            row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            row.addLayout(both, 1)
            lay.addLayout(row)
        lay.addSpacing(4)
        self.ok, row = buttons(self, tr("&Start") if fetched else tr("&Last ned og start"), "play" if fetched else "download")
        lay.addLayout(row)
        self.restyle()

    def restyle(self) -> None:
        for mark, glyph in self._marks:
            mark.setPixmap(icon(glyph, theme().accent, 24).pixmap(QSize(24, 24)))


class ContentDialog(AboutDialog):
    def __init__(self, parent, fetched: bool, size: int):
        super().__init__(parent, tr("Smart søk"), tr("Søk etter det som er i bildene"), (
            ("search", tr("Skriv det du ser etter"), tr("For eksempel strand, fjell eller barn som bader. Du kan skrive på norsk og mange andre språk.")),
            ("pc", tr("Alt skjer på denne PC-en"), tr("Bildene og ordene sendes ikke til noen. Hvert bilde ses på én gang, og det tar en stund første gang. Du kan søke underveis."))),
            fetched, size, tr("Modellen SigLIP2 fra huggingface.co og biblioteker fra pypi.org. Du kan fjerne dem igjen i innstillingene."))
