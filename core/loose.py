"""One folder that is looked at without being in the library. What is known about it is thrown away afterwards. Qt-free."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event

from core import config
from core.catalog import ALWAYS, IN_CLOUD, Catalog, natural
from core.library import Asset, Section, View, asset_from_dto
from core.scanner import covers, passed_over

NAME = "immicasa-look-"


class Loose(Catalog):
    """It answers as the library does, about this folder only and not those below it."""
    is_loose = True

    _originals: set | None = None               # those the library knows

    def __init__(self, folder: str, draw, recycle, library: Path):
        self.room = Path(tempfile.mkdtemp(prefix=NAME))
        super().__init__(self.room / "look.db", draw, recycle)
        self.set_modes({folder: ALWAYS})
        self.folder, self.library, self.first = folder, library, ""
        rows = set()
        if library.exists():
            try:
                with closing(sqlite3.connect(library, timeout=config.LOOSE_WAIT_S)) as db:
                    rows = {tuple(r) for r in db.execute("SELECT * FROM originals")}
            except sqlite3.Error:               # busy or damaged. They can be shown, but not brought back now
                pass
        with self.write() as db:
            db.executemany("INSERT OR REPLACE INTO originals VALUES (?, ?, ?, ?, ?)", rows)
        self._originals = rows

    @contextmanager
    def write(self):
        """Where the original of an edited picture lies is told to the library too, before the picture is touched: this catalog
        is thrown away. If that fails, so does the saving."""
        with super().write() as db:
            yield db
            if self._originals is not None:
                rows = {tuple(r) for r in db.execute("SELECT * FROM originals")}
                if new := rows - self._originals:
                    if not self.library.exists():
                        Catalog(self.library, self._draw, self._recycle).close()
                    with closing(sqlite3.connect(self.library, timeout=config.LOOSE_WAIT_S)) as there:
                        there.execute("PRAGMA synchronous=FULL")
                        with there:
                            there.executemany("INSERT OR REPLACE INTO originals VALUES (?, ?, ?, ?, ?)", new)
                self._originals = rows

    def _shared(self, path: str, original: Path) -> bool:
        return True                             # a copy in another folder may need it, and only the library knows

    def take(self, path: str) -> None:
        """This one first: it is what the user is waiting for."""
        about, self.first = os.stat(path), os.path.normcase(path)
        self.store([self.describe(path, about.st_size, about.st_mtime, not about.st_file_attributes & IN_CLOUD)])

    def read(self, cancel: Event) -> None:
        """The folder as it is now."""
        known, there, wanted = self.known(self.folder), set(), []
        with os.scandir(self.folder) as entries:
            for e in entries:
                try:
                    e.name.encode()             # names that are not text cannot be stored
                    info = e.stat(follow_symlinks=False)
                except (OSError, UnicodeEncodeError):
                    continue
                if os.path.normcase(e.path) == self.first:      # whatever it is, the user asked for it
                    there.update(p for p in known if os.path.normcase(p) == self.first)
                    if next((k[:2] for p, k in known.items() if os.path.normcase(p) == self.first), None) == (info.st_size, info.st_mtime):
                        continue
                elif e.name.startswith(("$", ".")) or info.st_file_attributes & 0x10 or not info.st_size or os.path.splitext(e.name)[1].lower() not in config.PICKED:
                    continue
                elif passed_over(e.name, info) and e.path not in known:
                    continue
                there.add(e.path)
                if known.get(e.path, ())[:2] != (info.st_size, info.st_mtime):
                    wanted.append((e.path, info.st_size, info.st_mtime, not info.st_file_attributes & IN_CLOUD))

        def one(what):
            try:
                return None if cancel.is_set() else self.describe(*what)
            except Exception:                   # one odd file must not hide the others
                return None
        with ThreadPoolExecutor(config.SCAN_WORKERS, thread_name_prefix="look") as pool:
            rows = [r for r in pool.map(one, wanted) if r]
        if not cancel.is_set():
            self.store(rows, [p for p in known if p not in there])

    def end(self) -> None:
        self.close()
        shutil.rmtree(self.room, ignore_errors=True)


def tidy() -> None:
    """What was left behind when the app or the PC was stopped."""
    for old in Path(tempfile.gettempdir()).glob(NAME + "*"):
        try:
            if time.time() - old.stat().st_mtime > config.LOOSE_DAYS * 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def open_for(path: str, library: Path, draw, recycle) -> Catalog:
    """The library, if this file is in it, and otherwise the folder alone."""
    folder = os.path.dirname(path)
    if library.exists():
        c = None
        try:
            c = Catalog(library, draw, recycle)
            about, known = os.stat(path), c.known(folder)
            if covers(c, folder) and next((k[:2] for p, k in known.items() if os.path.normcase(p) == os.path.normcase(path)), None) == (about.st_size, about.st_mtime):
                return c
        except Exception:                       # it is busy or damaged: the picture can be shown anyway
            pass
        if c:
            c.close()
    c = Loose(folder, draw, recycle, library)
    try:
        c.take(path)
    except BaseException:
        c.end()
        raise
    return c


def folder_view(catalog: Catalog, folder: str) -> View:
    """The pictures in this folder and none below it, in the order Explorer has them."""
    ids = [r[0] for r in catalog.db.execute("SELECT id FROM files WHERE folder = ? COLLATE NOCASE", (folder,))]
    found: list[Asset] = [asset_from_dto(d) for d in sorted(catalog.some(ids), key=lambda d: natural(d["originalFileName"]))]
    title = os.path.basename(folder) or folder
    return View(title, [Section(title, len(found), "", found)] if found else [])
