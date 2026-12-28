"""Finding pictures on the PC by what is written in them. Another process reads each one once (core/read.py). It is the last in the line:
faces and what is in the pictures go first."""

from __future__ import annotations

import os
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtWidgets import QWidget

from core import parts
from core.catalog import cut_off
from core.config import COLOUR_TELL_S, FACE_AHEAD, LOOK_IDLE_S, READ_LINES, READ_NEXT, VIDEOS
from core.engine import Engine, Stopped
from core.language import number, tr
from core.library import file_size
from core.scanner import IN_CLOUD
from core.wanted import alike
from ui.colour_bar import _give_way
from ui.faces import CRASHES, FETCHING, PAUSED, WAITING, WORKING, along, pixels, pixels_of
from ui.seeing import AboutDialog, Seeing


class Reading(Seeing):
    key = "text"
    go_first = tr("Ta dette først. Resten fortsetter etterpå")

    @property
    def model(self) -> str:
        return self.conf["text_model"] if self.conf["text_model"] in parts.READERS else "small"

    @property
    def wanted(self) -> tuple:
        return parts.reader(self.model)

    @property
    def mark(self) -> str:
        return parts.stamp("ppocr6-" + self.model)

    def _facts(self, catalog) -> dict[str, int]:
        return catalog.written_facts(self.model, self.conf["text_film"])

    def another_model(self) -> None:
        """Everything is read once more. What the other one read can be searched for until then."""
        self.stop()
        with self._making:
            engine, self.engine = self.engine, None
        if engine:
            engine.close()

    def _make(self) -> Engine:
        return Engine(self.folder, self.folder / parts.LIBRARIES, "read", LOOK_IDLE_S)

    def _look_through(self, cancel, catalog, _thumbs) -> None:
        model = self.model
        self._say(cancel, "facts", self._facts(catalog))
        passed, away = set(), set()             # pictures that could not be opened now, and folders that are not there
        crashed, told, engine = 0, time.monotonic(), self._running_engine()

        def draw(row):
            """The pixels, or the path of a video. None for one nobody can draw, or False when it could not be opened now."""
            path = ""
            try:
                if cancel.is_set():
                    return False
                path = catalog.path(row[0])
                if any(path.startswith(f.rstrip("\\") + "\\") for f in list(away)) or os.stat(path).st_file_attributes & IN_CLOUD:
                    return False
                return path if Path(path).suffix.lower() in VIDEOS else pixels(path)
            except Exception:                   # not only OSError: it may have left the library
                if path and (folder := cut_off(path)):
                    away.add(folder)
                return False
        with ThreadPoolExecutor(2, thread_name_prefix="text", initializer=_give_way) as pool:
            while not cancel.is_set() and (rows := deque([r for r in catalog.unread(model, self.conf["text_film"]) if r[0] not in passed][:READ_NEXT])):
                engine.ask("ready")             # if that fails, no picture is to blame
                waiting: deque = deque()
                found = []
                while (rows or waiting) and not cancel.is_set():
                    while rows and len(waiting) < FACE_AHEAD:
                        row = rows.popleft()
                        waiting.append((row, pool.submit(draw, row)))
                    row, drawn = waiting.popleft()
                    data = drawn.result()
                    if data is False:
                        passed.add(row[0])
                        continue
                    if isinstance(data, str) and not self.conf["text_film"]:         # turned off meanwhile
                        continue
                    try:
                        lines = self._in_video(cancel, engine, data) if isinstance(data, str) else [line[:2] for line in engine.ask("read", *data)] if data else []
                        if cancel.is_set():
                            break               # only a part of the video, maybe
                        found.append((*row, lines))
                    except Stopped:
                        if cancel.is_set():
                            break
                        crashed += 1
                        if crashed >= CRASHES:
                            raise
                        passed.add(row[0])
                    except (ValueError, OSError):       # it is not there now, or too much for the memory
                        passed.add(row[0])
                    if time.monotonic() - told > COLOUR_TELL_S:
                        told = time.monotonic()
                        catalog.set_written(model, found)
                        found = []
                        self._say(cancel, "facts", self._facts(catalog))
                catalog.set_written(model, found)
        self._say(cancel, "facts", self._facts(catalog))

    def _in_video(self, cancel, engine: Engine, path: str) -> list[tuple[str, float, int]]:
        """Each line once, as (words, how sure, where), from where it was read best."""
        found: list[tuple[str, float, int]] = []
        for at, image in along(path, self.conf["text_film_every"], self.conf["text_film_most"], cancel):
            for said, sure, *_ in engine.ask("read", *pixels_of(image)):
                same = next((n for n, line in enumerate(found) if alike(line[0], said)), None)
                if same is None and len(found) < READ_LINES:
                    found.append((said, sure, at))
                elif same is not None and sure > found[same][1]:
                    found[same] = said, sure, at
        return sorted(found, key=lambda line: line[2])


def words(r: Reading) -> tuple[str, str]:
    """What is going on, and how far it has come."""
    left, seen = r.facts["left"], r.facts["seen"]
    so_far = tr("{seen} av {all}", seen=number(seen), all=number(seen + left)) if left else ""
    if r.state == FETCHING:
        return tr("Laster ned tekstlesing"), tr("{part} av {all}", part=file_size(r.fetched), all=file_size(r.size))
    if r.state == WORKING:
        return tr("Leser tekst"), so_far
    if r.state == WAITING:
        return tr("Tekstlesing venter"), so_far
    if r.state == PAUSED:
        return tr("Tekstlesing på pause"), tr("{n} gjenstår", n=number(left)) if left else ""
    return "", ""


class TextDialog(AboutDialog):
    def __init__(self, parent: QWidget, reading: Reading):
        super().__init__(parent, tr("Tekst i bilder"), tr("Søk etter det som står i bildene"), (
            ("letters", tr("Skilt, kvitteringer, brev og håndskrift"), tr("Trykt tekst leses best. Håndskrift leses også, men med flere feil. Søket tåler at en bokstav er lest feil.")),
            ("pc", tr("Alt skjer på denne PC-en"), tr("Bildene og teksten sendes ikke til noen. Hvert bilde leses én gang, og det tar en stund første gang. Du kan søke underveis."))),
            reading.ready, parts.size(reading.wanted), tr("Modellen PP-OCRv6 fra huggingface.co og biblioteker fra pypi.org. Du kan fjerne dem igjen i innstillingene."))
