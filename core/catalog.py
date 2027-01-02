"""The library on this PC. It answers the same questions as the Immich client, from a small database, so every page
of the app works for both. Stars, albums, labels and captions live in the database. A picture file is only changed when an
edit is saved on it (`replace`), or when the user has asked for the words to be in it too (`write_words`). Deleting goes
through the Windows recycle bin. Qt-free."""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO

from core.language import many, tr
from core import colours, config, inscribe, metadata, rename, tags as every_tag
from core.faces import KEPT, SCHEMA as FACES, Faces
from core.library import NAME, NAME_DOWN, NEWEST, OLDEST, SIZE, SIZES, cache_key
from core.shared import Shared
from core.transfer import free_path, safe_name
from core.wanted import ANY, CAPTION, FOLDER, LABEL, NAME as BY_NAME, PERSON, WRITTEN, fits, below, foldered, named, nearly, plain, wild

ALWAYS, ONCE, NEVER = "always", "once", "never"
IN_CLOUD = 0x400000 | 0x1000                    # a file attribute in Windows: reading the file would download it
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, path TEXT NOT NULL, folder TEXT NOT NULL, name TEXT NOT NULL, size INTEGER, mtime REAL,
  image INTEGER, width INTEGER, height INTEGER, taken TEXT, month TEXT, make TEXT, model TEXT, aperture REAL,
  exposure TEXT, iso INTEGER, focal REAL, lat REAL, lon REAL, caption TEXT, duration INTEGER, words TEXT,
  shot TEXT, whole INTEGER, fresh INTEGER, colours INTEGER, place TEXT);
CREATE INDEX IF NOT EXISTS by_month ON files (month, taken);
CREATE INDEX IF NOT EXISTS by_folder ON files (folder);
CREATE TABLE IF NOT EXISTS tags (file TEXT, tag TEXT, PRIMARY KEY (file, tag)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_tag ON tags (tag);
CREATE TABLE IF NOT EXISTS labels (
  file TEXT, tag TEXT, added INTEGER, PRIMARY KEY (file, tag)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS auto (file TEXT, tag TEXT, PRIMARY KEY (file, tag)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS marks (file TEXT PRIMARY KEY, star INTEGER DEFAULT 0, note TEXT, at_lat REAL, at_lon REAL, at_time TEXT, was_time TEXT);
CREATE TABLE IF NOT EXISTS albums (id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS album_files (album TEXT, file TEXT, PRIMARY KEY (album, file)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_file ON album_files (file);
CREATE TABLE IF NOT EXISTS lost (
  path TEXT, name TEXT, size INTEGER, mtime REAL, star INTEGER, note TEXT, albums TEXT, just_now INTEGER);
CREATE TABLE IF NOT EXISTS folders (path TEXT PRIMARY KEY, mode TEXT, searched INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS moving (
  n INTEGER PRIMARY KEY, job TEXT, picture TEXT, kind INTEGER, goal TEXT, other TEXT, now TEXT, disk TEXT, inode TEXT,
  size INTEGER, mtime INTEGER, waits INTEGER);
CREATE TABLE IF NOT EXISTS originals (path TEXT, size INTEGER, mtime REAL, was_size INTEGER, was_mtime REAL, PRIMARY KEY (size, mtime));
CREATE TABLE IF NOT EXISTS prints (file TEXT PRIMARY KEY, version TEXT, print BLOB) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS seen (file TEXT PRIMARY KEY, size INTEGER, mtime REAL, v BLOB, model TEXT);
CREATE TABLE IF NOT EXISTS written (file TEXT PRIMARY KEY, size INTEGER, mtime REAL, model TEXT, lines TEXT, words TEXT);
CREATE TABLE IF NOT EXISTS apart (a TEXT, b TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sums (file TEXT PRIMARY KEY, version TEXT, sum TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS unwritten (file TEXT, what TEXT, PRIMARY KEY (file, what)) WITHOUT ROWID;
"""
# unwritten: what is to be put in the files themselves, when the user has asked for that. what: a label that was put on or taken
# off, or empty for the caption. Nothing else is written, since another program may have changed the rest after us.
# originals: where the file as it was before it was edited lies. Found by the size and time of the edited one, which it keeps
# when it is moved or gets another name.
# id: the same for as long as the picture is in the library, also when the app gives the file a new name. place: from the path.
# tags: what each picture has now. labels: what the user has added to (1) or taken from (0) those in the file itself.
# shot: the time the camera wrote; whole: the file could be read; fresh: found since the last completed search.
# colours: see core/colours.py; empty until it has been worked out, and again when the file has changed.
# moving: files that are getting new names right now. picture: its id; kind: empty for the picture itself, and for the notes
# beside it which of `rename.notes` it is; goal: the name it should have if anything goes wrong; other: the new one; now: where
# it was last seen; waits: 1 for a file that will get its goal later, since it is in use or its disk is away.
# lost: stars, captions and albums of files that are gone, until the same file turns up again. looked: only in those that came from a
# file with persons (core/backup.py): 1 when the picture has been searched for faces. proof: see `same_picture`.
COLUMNS = ("id path folder name size mtime image width height taken month make model aperture exposure iso focal lat lon "
           "caption duration words shot whole fresh place").split()


def ident(path: str) -> str:
    """The same for the same path, however it is written. A new file gets this as its id, unless a picture has it already."""
    return hashlib.sha1(os.path.normcase(path).encode("utf-8", "surrogatepass")).hexdigest()[:32]


def inside(folder: str) -> tuple[str, list[str]]:
    """SQL for everything in a folder and below it."""
    start = folder.rstrip("\\") + "\\"
    return "(folder = ? OR (folder >= ? AND folder < ?))", [folder, start, start[:-1] + "]"]    # ] comes after \


def proof(row) -> str:
    """What tells that a file with another size and time still is the same picture."""
    return json.dumps([row["width"], row["height"], row["shot"]])


def same_picture(known: str | None, size: int, row) -> bool:
    """A caption or labels may have been written in the file since."""
    return known == proof(row) and (bool(row["shot"]) or abs(row["size"] - size) < config.WORDS_ROOM)


class Refused(ValueError):
    """Some of it could not be done. ids: the pictures that are as they were."""

    def __init__(self, text: str, ids: list[str]):
        super().__init__(text)
        self.ids = ids


class Halted(Refused):
    """The user stopped it."""


MARKED = ("(id IN (SELECT file FROM marks) OR id IN (SELECT file FROM album_files) "
          f"OR id IN (SELECT file FROM labels) OR id IN (SELECT file FROM faces WHERE {KEPT}))")


class Catalog(Faces):
    read_only = False                           # nothing here touches the user's own files
    is_local = True
    is_loose = False                            # see core/loose.py
    in_files = False                            # captions and labels are to be put in the files as well

    def __init__(self, database: Path, draw: Callable[[str, str], bytes], recycle: Callable[[str], bool]):
        """draw(path, "thumbnail" | "preview" | "fullsize") gives the bytes of a picture."""
        self.database, self._draw, self._recycle = database, draw, recycle
        self._writing, self._opening = threading.RLock(), threading.Lock()
        self._moving = Shared(database)         # files get new names, in any window; always taken before _writing
        self.damaged: Path | None = None        # where the old library is, if this is a new one because of that, and nobody has been told
        self._untold = Path(database).with_suffix(".untold")
        with contextlib.suppress(OSError, ValueError):         # also when there was no room to write the name
            self.damaged = self._untold.with_name(Path(self._untold.read_text("utf-8")).name)
        self._open: dict[int, sqlite3.Connection] = {}      # by thread; threading.local starts anew for each job in Qt
        try:
            self._prepare()
        except sqlite3.DatabaseError as exc:    # damaged: keep it aside, and start over
            self.close()
            if type(exc) is not sqlite3.DatabaseError:          # in use, the disk is full, or a mistake of ours: nothing wrong with it
                raise
            self.damaged = database.with_name(f"{database.stem}-{datetime.now():%Y%m%d-%H%M%S}.damaged")
            os.replace(database, self.damaged)
            with contextlib.suppress(OSError):  # a window with one picture has nowhere to say it: the next one does
                self._untold.write_text(self.damaged.name, "utf-8")
            for extra in ("-wal", "-shm"):
                Path(str(database) + extra).unlink(missing_ok=True)
            self._prepare()

    def told_damaged(self) -> None:
        self.damaged = None
        with contextlib.suppress(OSError):
            self._untold.unlink(missing_ok=True)

    def _prepare(self) -> None:
        with self.write() as db:
            for statement in (SCHEMA + FACES).split(";"):      # not executescript: it ends the transaction, and all this is one step
                db.execute(statement)
            if "labels" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:     # made before 0.6
                db.execute("ALTER TABLE lost ADD COLUMN labels TEXT DEFAULT '[]'")
                rows = db.execute("SELECT id, path, caption, make, model FROM files").fetchall()    # without the labels
                db.executemany("UPDATE files SET words = ? WHERE id = ?", [(_words(*r[1:]), r["id"]) for r in rows])
            if "waiting" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:    # made before 0.12.1
                db.execute("ALTER TABLE lost ADD COLUMN waiting TEXT DEFAULT '[]'")
            if "faces" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:      # made before 0.14
                db.execute("ALTER TABLE lost ADD COLUMN faces TEXT DEFAULT '[]'")
            if "at_lat" not in [c["name"] for c in db.execute("PRAGMA table_info(marks)")]:    # made before 0.26
                db.execute("ALTER TABLE marks ADD COLUMN at_lat REAL")
                db.execute("ALTER TABLE marks ADD COLUMN at_lon REAL")
            if "spot" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:
                db.execute("ALTER TABLE lost ADD COLUMN spot TEXT")
            if "at_time" not in [c["name"] for c in db.execute("PRAGMA table_info(marks)")]:   # made before 0.36
                db.execute("ALTER TABLE marks ADD COLUMN at_time TEXT")
                db.execute("ALTER TABLE marks ADD COLUMN was_time TEXT")
            if "moment" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:
                db.execute("ALTER TABLE lost ADD COLUMN moment TEXT")
            if "looked" not in [c["name"] for c in db.execute("PRAGMA table_info(lost)")]:    # made before 0.55
                db.execute("ALTER TABLE lost ADD COLUMN looked INTEGER")
                db.execute("ALTER TABLE lost ADD COLUMN proof TEXT")
            if "face" not in [c["name"] for c in db.execute("PRAGMA table_info(persons)")]:   # made before 0.18
                db.execute("ALTER TABLE persons ADD COLUMN face BLOB")
            if "cover" not in [c["name"] for c in db.execute("PRAGMA table_info(faces)")]:    # made before 0.27
                db.execute("ALTER TABLE faces ADD COLUMN cover INTEGER DEFAULT 0")
                db.execute("ALTER TABLE looked ADD COLUMN closely INTEGER DEFAULT 0")
            if "at" not in [c["name"] for c in db.execute("PRAGMA table_info(faces)")]:       # made before 0.17
                db.execute("ALTER TABLE faces ADD COLUMN at INTEGER")
            if "home" not in [c["name"] for c in db.execute("PRAGMA table_info(faces)")]:     # made before 0.24
                db.execute("ALTER TABLE faces ADD COLUMN home TEXT")
            if "model" not in [c["name"] for c in db.execute("PRAGMA table_info(seen)")]:     # made before 0.48, when there was only the usual one
                db.execute("ALTER TABLE seen ADD COLUMN model TEXT")
            columns = [c["name"] for c in db.execute("PRAGMA table_info(files)")]
            if "colours" not in columns:        # made before 0.9
                db.execute("ALTER TABLE files ADD COLUMN colours INTEGER")
            if "place" not in columns:
                db.execute("ALTER TABLE files ADD COLUMN place TEXT")
                db.execute("UPDATE files SET place = id")
                self._find_words(db, [r[0] for r in db.execute("SELECT file FROM marks WHERE note IS NOT NULL")])
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS by_place ON files (place)")
            db.execute("UPDATE OR REPLACE files SET place = id WHERE place IS NULL")     # stored by an older version meanwhile
            # Videos read before 0.10.2, which knew fewer kinds. Those nobody can tell the length of have 0, and are left alone.
            old = [r[0] for r in db.execute("SELECT DISTINCT folder FROM files WHERE NOT image AND duration IS NULL AND whole")]
            if old:
                db.execute("UPDATE files SET whole = 0 WHERE NOT image AND duration IS NULL AND whole")
                for r in db.execute("SELECT path FROM folders WHERE mode = 'once' AND searched").fetchall():
                    if any(_below(f, r["path"]) for f in old):
                        db.execute("UPDATE folders SET searched = 0 WHERE path = ?", (r["path"],))
            db.execute("SELECT COUNT(*) FROM files").fetchone()

    @property
    def db(self) -> sqlite3.Connection:
        """One connection per thread, so that reading never waits for the search through the folders.
        Only `leave()` and `close()` release a connection: a sweep of threads that died without `leave()`
        is not safe, because the Qt threads of a QThreadPool are invisible to `threading.enumerate()`."""
        thread = threading.get_ident()
        db = self._open.get(thread)
        if db is None:
            db = sqlite3.connect(self.database, check_same_thread=False, timeout=30, isolation_level=None)
            with self._opening:
                self._open[thread] = db
            db.row_factory = sqlite3.Row
            db.create_function("natural", 1, _natural_kept, deterministic=True)
            db.create_function("initial", 1, initial, deterministic=True)
            for how in (named, foldered, below, fits, nearly):
                db.create_function(how.__name__, 2, how, deterministic=True)
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
        return db

    @contextmanager
    def write(self):
        with self._writing:
            db = self.db
            nested = db.in_transaction
            if not nested:
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if not nested and db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            if not nested and db.in_transaction:
                db.execute("COMMIT")

    def close(self) -> None:
        with self._writing, self._opening:
            for db in self._open.values():
                db.close()
            self._open.clear()

    def leave(self) -> None:
        """This thread is done with the catalog for good."""
        with self._opening:
            db = self._open.pop(threading.get_ident(), None)
        if db:
            db.close()

    # ---- which folders
    def modes(self) -> dict[str, str]:
        return {r["path"]: r["mode"] for r in self.db.execute("SELECT path, mode FROM folders ORDER BY path")}

    def set_modes(self, modes: dict[str, str]) -> None:
        """What is no longer included leaves the library at once. Stars and albums are remembered."""
        with self._moving, self.write() as db:
            before = {r["path"]: r["searched"] for r in db.execute("SELECT * FROM folders WHERE mode = 'once'")}
            db.execute("DELETE FROM folders")
            db.executemany("INSERT INTO folders VALUES (?, ?, ?)",
                           [(p, m, before.get(p, 0) if m == ONCE else 0) for p, m in modes.items()])
            gone = [r["folder"] for r in db.execute("SELECT DISTINCT folder FROM files") if self.mode_of(r["folder"], modes) == NEVER]
            marked = [r[0] for g in gone for r in db.execute(
                f"SELECT id FROM files WHERE folder = ? AND {MARKED}", (g,)).fetchall()]
            self._put_aside(db, marked)
            for table in ("tags", "faces", "looked"):
                db.executemany(f"DELETE FROM {table} WHERE file IN (SELECT id FROM files WHERE folder = ?)", [(g,) for g in gone])
            db.executemany("DELETE FROM files WHERE folder = ?", [(g,) for g in gone])

    @staticmethod
    def mode_of(folder: str, modes: dict[str, str]) -> str:
        """A folder does as the nearest one above it that has been given an answer."""
        known = {os.path.normcase(p).rstrip("\\"): m for p, m in modes.items()}
        here = os.path.normcase(folder).rstrip("\\")
        while True:
            if here in known:
                return known[here]
            above = os.path.dirname(here).rstrip("\\")
            if above == here:
                return NEVER
            here = above

    def folder_tree(self) -> list[dict]:
        """Every folder with pictures in or below it: path, name, parent, and how many. Parents come first."""
        own = {r[0]: r[1] for r in self.db.execute("SELECT folder, COUNT(*) FROM files GROUP BY folder")}
        tops = [p for p, m in self.modes().items() if m != NEVER]
        tops = [p for p in tops if not any(q != p and _below(p, q) for q in tops)]
        totals: dict[str, int] = {}
        parents: dict[str, str | None] = {}
        for folder, n in own.items():
            top = next((t for t in tops if _below(folder, t)), None)
            here = folder
            while True:
                totals[here] = totals.get(here, 0) + n
                above = os.path.dirname(here)
                last = top is None or os.path.normcase(here) == os.path.normcase(top) or above == here
                parents.setdefault(here, None if last else above)
                if last:
                    break
                here = above
        return [{"path": p, "name": os.path.basename(p) or p, "parent": parents[p], "count": totals[p]}
                for p in sorted(totals, key=lambda p: [x.casefold() for x in p.split("\\")])]

    # ---- keeping the files up to date, used by the scanner
    def known(self, folder: str) -> dict[str, tuple[int, float, bool]]:
        """path: size, time, and whether the file could be read."""
        return {r["path"]: (r["size"], r["mtime"], bool(r["whole"])) for r in self.db.execute(
            "SELECT path, size, mtime, whole FROM files WHERE folder = ?", (folder,))}

    def folders_known(self) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT DISTINCT folder FROM files")]

    @staticmethod
    def describe(path: str, size: int, mtime: float, here: bool = True) -> tuple[dict, list[str]]:
        """The row for a file. here=False: it lies in the cloud, and reading it would download it."""
        p = Path(path)
        try:
            f, whole = metadata.read(p) if here else metadata.Facts(), here
        except OSError:                         # in use, or no access: the name and the date are still true
            f, whole = metadata.Facts(), False
        for name in ("width", "height", "iso", "duration"):     # nonsense the database cannot hold
            if not 0 <= (getattr(f, name) or 0) < 2 ** 40:
                setattr(f, name, None if name in ("iso", "duration") else 0)
        if whole and p.suffix.lower() in config.VIDEOS:
            f.duration = f.duration or 0
        taken = f.taken or metadata.from_name(p.name) or metadata.from_clock(mtime)
        words = _words(path, f.caption, f.make, f.model)
        return ({"id": ident(path), "place": ident(path), "path": path, "folder": str(p.parent), "name": p.name, "size": size, "mtime": mtime,
                 "image": int(p.suffix.lower() not in config.VIDEOS), "width": f.width, "height": f.height, "taken": taken,
                 "month": taken[:7] + "-01", "make": f.make, "model": f.model, "aperture": f.aperture,
                 "exposure": f.exposure, "iso": f.iso, "focal": f.focal, "lat": f.lat, "lon": f.lon, "caption": f.caption,
                 "duration": f.duration, "words": words, "shot": f.taken, "whole": int(whole), "fresh": 1}, f.tags)

    def store(self, rows: list[tuple[dict, list[str]]], gone: list[str] = (), cancel=None, same: bool = False) -> bool:
        """gone: paths that no longer exist. same: the app wrote these itself, so they are the pictures they were. False if it was cancelled first; then nothing is stored."""
        with self._moving, self.write() as db:
            if cancel and cancel.is_set():      # asked in here: the folders or the names may have been changed just before
                return False
            if cancel:                          # read a while ago
                rows = [r for r in rows if not self._outdated(db, r[0])]
            for row, _tags in rows:
                old = db.execute("SELECT * FROM files WHERE place = ?", (row["place"],)).fetchone()
                taken = not old and db.execute("SELECT 1 FROM files WHERE id = ?", (row["place"],)).fetchone()
                row["id"] = old["id"] if old else uuid.uuid4().hex if taken else row["place"]
                # Another picture under the same name, as when a camera starts over?
                if old and not same and row["shot"] and old["shot"] and old["shot"] != row["shot"] and not _same_picture(old, row):
                    self._put_aside(db, [row["id"]], just_now=True)
            if cancel:                          # another window may have given it a name back since it was looked for
                gone = [p for p in gone if not os.path.exists(p)]
            ids = [(i,) for p in gone if (i := self.at(p))]
            self._put_aside(db, [i for i, in ids], just_now=True)
            db.executemany("DELETE FROM files WHERE id = ?", ids)
            db.executemany("DELETE FROM tags WHERE file = ?", ids)
            self._faces_leave(db, ids)
            db.executemany(f"INSERT OR REPLACE INTO files ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                           [tuple(row[c] for c in COLUMNS) for row, _ in rows])
            db.executemany("DELETE FROM tags WHERE file = ?", [(row["id"],) for row, _ in rows])
            db.executemany("INSERT OR IGNORE INTO tags VALUES (?, ?)", [(row["id"], t) for row, tags in rows for t in tags])
            self._apply_labels(db, [row["id"] for row, _ in rows])
            self._label_new(db, [row["id"] for row, _ in rows])
            self._apply_moments(db, [row["id"] for row, _ in rows])
            self._find_words(db, [row["id"] for row, _ in rows])
        return True

    @staticmethod
    def _find_words(db, ids: list[str]) -> None:
        """What a search looks through, for pictures with a caption written here. It goes before the one in the file."""
        for i in ids:
            r = db.execute("SELECT path, note, make, model FROM marks JOIN files ON id = file WHERE file = ? AND note IS NOT NULL",
                           (i,)).fetchone()
            if r:
                db.execute("UPDATE files SET words = ? WHERE id = ?", (_words(*r), i))

    def _marks_back(self, db, file: str, star: int | None, note: str | None, spot: list, moment: str | None, albums: list[str], labels: list, fill: bool = True) -> None:
        """What the user has said about a picture. What has been said since stays. fill: what it does not mention comes from here."""
        if star is not None and not fill:
            db.execute("INSERT OR IGNORE INTO marks (file, star, note, at_lat, at_lon, at_time) VALUES (?, ?, ?, ?, ?, ?)", (file, star, note, *spot, moment))
        elif star is not None:
            db.execute("INSERT OR IGNORE INTO marks (file) VALUES (?)", (file,))
            db.execute("UPDATE marks SET star = MAX(COALESCE(star, 0), ?), note = COALESCE(note, ?), at_lon = CASE WHEN at_lat IS NULL THEN ? ELSE at_lon END, "
                       "at_lat = COALESCE(at_lat, ?), at_time = COALESCE(at_time, ?) WHERE file = ?", (star, note, spot[1], spot[0], moment, file))
        db.executemany("INSERT OR IGNORE INTO album_files VALUES (?, ?)", [(a, file) for a in albums])
        for label, _added in labels:            # goes before one that was just put on by itself
            if db.execute("DELETE FROM auto WHERE file = ? AND tag = ?", (file, label)).rowcount:
                db.execute("DELETE FROM labels WHERE file = ? AND tag = ?", (file, label))
        db.executemany("INSERT OR IGNORE INTO labels VALUES (?, ?, ?)", [(file, *label) for label in labels])
        self._apply_labels(db, [file])
        self._apply_moments(db, [file])
        self._find_words(db, [file])

    @staticmethod
    def _apply_labels(db, ids: list[str]) -> None:
        """What the user has said goes before what the file says."""
        one = [(i,) for i in ids]
        db.executemany("DELETE FROM tags WHERE file = ? AND tag IN "
                       "(SELECT tag FROM labels WHERE labels.file = tags.file AND NOT added)", one)
        db.executemany("INSERT OR IGNORE INTO tags SELECT file, tag FROM labels WHERE file = ? AND added", one)

    @staticmethod
    def _apply_moments(db, ids: list[str]) -> None:
        """The time the user has given goes before the one in the file, which has just been read and is remembered."""
        db.executemany("UPDATE marks SET was_time = taken FROM files WHERE id = file AND at_time IS NOT NULL AND taken != at_time "
                       "AND file = ?", [(i,) for i in ids])
        db.executemany("UPDATE files SET taken = at_time, month = substr(at_time, 1, 7) || '-01' FROM marks "
                       "WHERE file = id AND at_time IS NOT NULL AND id = ?", [(i,) for i in ids])

    @staticmethod
    def _put_aside(db, ids: list[str], just_now: bool = False) -> None:
        """Keep what the user has said about these files for when they turn up again."""
        for i in ids:
            r = db.execute(f"SELECT * FROM files LEFT JOIN marks ON file = id WHERE id = ? AND {MARKED}", (i,)).fetchone()
            if r is None:
                continue
            albums = [a[0] for a in db.execute("SELECT album FROM album_files WHERE file = ?", (i,))]
            labels = [tuple(x) for x in db.execute(
                "SELECT tag, added FROM labels WHERE file = ? AND NOT (added AND tag IN (SELECT tag FROM auto WHERE auto.file = labels.file))", (i,))]
            waiting = [w[0] for w in db.execute("SELECT what FROM unwritten WHERE file = ?", (i,))]
            db.execute("INSERT INTO lost (path, name, size, mtime, star, note, albums, just_now, labels, waiting, faces, spot, moment) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                rename.plain(r["path"]), rename.plain(r["name"]), r["size"], r["mtime"], r["star"], r["note"], json.dumps(albums), int(just_now),
                json.dumps(labels), json.dumps(waiting), Faces._faces_aside(db, i),
                None if r["at_lat"] is None else json.dumps([r["at_lat"], r["at_lon"]]), r["at_time"]))
            Faces._faces_leave(db, [(i,)])
            db.execute("DELETE FROM unwritten WHERE file = ?", (i,))
            db.execute("DELETE FROM labels WHERE file = ?", (i,))
            db.execute("DELETE FROM auto WHERE file = ?", (i,))
            db.execute("DELETE FROM marks WHERE file = ?", (i,))
            db.execute("DELETE FROM album_files WHERE file = ?", (i,))

    @staticmethod
    def _outdated(db, row: dict) -> bool:
        """The app has changed the file since this was read, and knows better already."""
        r = db.execute("SELECT size, mtime FROM files WHERE place = ? AND whole", (row["place"],)).fetchone()
        if r is None or tuple(r) == (row["size"], row["mtime"]):
            return False
        try:
            now = os.stat(row["path"])
        except OSError:
            return False
        return (now.st_size, now.st_mtime) == tuple(r)

    def finish(self, gone: list[str], cancel=None) -> bool:
        """The end of a search through all folders: what is gone leaves, and what only moved gets its marks back."""
        with self._moving, self.write() as db:
            if not self.store([], gone, cancel):
                return False
            lost = db.execute("SELECT rowid, path, name, size, mtime, star, note, albums, just_now, labels, waiting, spot, moment, looked, proof FROM lost").fetchall()     # the faces may be many
            if lost:
                places: dict[tuple, list] = {}
                for r in db.execute("SELECT id, path, name, size, mtime, width, height, shot FROM files WHERE fresh"):
                    places.setdefault((r["size"], r["mtime"]), []).append(r)
                paths = {os.path.normcase(r["path"]): r for here in places.values() for r in here}
                alike: dict[tuple, int] = {}
                for _path, *key in {(x["path"], x["size"], x["mtime"]) for x in lost}:
                    alike[tuple(key)] = alike.get(tuple(key), 0) + 1
                claimed: set[str] = set()
                back: dict[tuple, sqlite3.Row] = {}         # a folder can have been taken out more than once
                # The last word first. Of those from a file with persons, the ones that are where they were go before all others: a copy may lie elsewhere
                exact = {(r["path"], *key) for key, here in places.items() for r in here}
                for x in sorted(reversed(lost), key=lambda x: 1 if x["looked"] is None else 0 if (x["path"], x["size"], x["mtime"]) in exact else 2):
                    key = x["size"], x["mtime"]
                    here = places.get(key, [])
                    again = back.get((x["path"], *key))
                    new = again or next((r for r in here if r["path"] == x["path"]), None) or next(
                        (r for r in here if r["name"].casefold() == x["name"].casefold()), None)
                    if (new is None and x["just_now"] and len(here) == alike[key] == 1      # a new name, and no doubt
                            and Path(here[0]["name"]).suffix.lower() == Path(x["name"]).suffix.lower()):
                        new = here[0]
                    if new is None and x["looked"] is not None:         # it has got a caption or something else since
                        new = paths.get(os.path.normcase(x["path"]))
                        if new is not None and (new["id"] in claimed or not same_picture(x["proof"], x["size"], new)):
                            new = None
                    if new is None:
                        continue
                    if not again and new in here:
                        here.remove(new)
                    claimed.add(new["id"])
                    if not again:
                        back[x["path"], *key] = new
                    if x["looked"] is None or x["star"] is not None or x["albums"] != "[]" or x["labels"] not in (None, "[]"):
                        self._marks_back(db, new["id"], x["star"], x["note"], json.loads(x["spot"] or "[null, null]"), x["moment"],
                                         json.loads(x["albums"]), json.loads(x["labels"] or "[]"), fill=x["looked"] is not None)
                    self._faces_back(db, new["id"], db.execute("SELECT faces FROM lost WHERE rowid = ?", (x["rowid"],)).fetchone()[0])
                    if x["looked"] is not None:
                        if x["looked"] and (new["size"], new["mtime"]) == key:
                            db.execute("INSERT OR IGNORE INTO looked (file, size, mtime) VALUES (?, ?, ?)", (new["id"], *key))
                    self._to_write(db, [new["id"]], json.loads(x["waiting"] or "[]"))
                    db.execute("DELETE FROM lost WHERE rowid = ?", (x["rowid"],))
                db.execute("UPDATE lost SET just_now = 0 WHERE just_now")
            db.execute("UPDATE files SET fresh = 0 WHERE fresh")
        return True

    def searched(self, folder: str) -> None:
        with self.write() as db:
            db.execute("UPDATE folders SET searched = 1 WHERE path = ?", (folder,))

    def to_search(self, everything: bool = False) -> list[str]:
        """The folders to go through now: those that are watched, and new ones that are searched once."""
        rows = self.db.execute("SELECT * FROM folders WHERE mode = 'always' OR (mode = 'once' AND (searched = 0 OR ?))",
                               (everything,)).fetchall()
        paths = [r["path"] for r in rows]
        return [p for p in paths if not any(q != p and _below(p, q) for q in paths)]

    # ---- the questions Immich answers
    def me(self) -> dict: return {"id": ""}
    def edits(self, asset_id: str) -> list[dict]: return []
    def media_types(self) -> set[str]: return set(config.PICKED)

    def total(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM files").fetchone()[0]

    def albums(self) -> list[dict]:
        return [{"id": r["id"], "albumName": r["name"], "assetCount": r["n"]} for r in self.db.execute(
            "SELECT a.id, a.name, COUNT(f.id) n FROM albums a LEFT JOIN album_files x ON x.album = a.id "
            "LEFT JOIN files f ON f.id = x.file GROUP BY a.id")]

    def tags(self) -> list[dict]:
        return [{"id": r[0], "value": r[0]} for r in self.db.execute("SELECT DISTINCT tag FROM tags")]

    def _where(self, f: dict) -> tuple[str, list]:
        """The filters the app uses, as SQL. Those that mean nothing here are left out."""
        sql, values = ["1"], []
        for name, value in f.items():
            if name == "isFavorite" and value:
                sql.append("id IN (SELECT file FROM marks WHERE star)")
            elif name == "albumId":
                sql.append("id IN (SELECT file FROM album_files WHERE album = ?)")
                values.append(value)
            elif name == "tagId":
                sql.append("id IN (SELECT file FROM tags WHERE tag = ? OR (tag > ? AND tag < ?))")
                values += [value, value + "/", value + "0"]     # 0 comes after /
            elif name == "tagIds":              # all of them
                for label in value:
                    sql.append("id IN (SELECT file FROM tags WHERE tag = ? OR (tag > ? AND tag < ?))")
                    values += [label, label + "/", label + "0"]
            elif name == "no_label" and value:
                sql.append("id NOT IN (SELECT file FROM tags)")
            elif name == "folder":
                part, more = inside(value)
                sql.append(part)
                values += more
            elif name == "kind" and value:
                sql.append("image" if value == "image" else "NOT image")
            elif name == "colour" and value:
                sql.append("colours & ?")
                values.append(colours.BITS[value])
            elif name == "day":
                sql.append("substr(taken, 1, 10) = ?")
                values.append(value)
            elif name == "between":             # days, both included
                sql.append("substr(taken, 1, 10) BETWEEN ? AND ?")
                values += value
            elif name == "changed":             # the file, in seconds
                sql.append("mtime >= ? AND mtime < ?")
                values += value
            elif name == "yearly":              # '12-26', whatever the year
                sql.append("substr(taken, 6, 5) = ?")
                values.append(value)
            elif name in ("make", "model"):
                sql.append(f"COALESCE({name}, '') = ?")
                values.append(value)
            elif name == "personIds":           # all of them
                for who in value:
                    sql.append("id IN (SELECT file FROM faces WHERE person = ? AND NOT gone)")
                    values.append(who)
            elif name == "personId":
                sql.append("id IN (SELECT file FROM faces WHERE person = ? AND NOT gone)")
                values.append(value)
            elif name == "isTrashed":
                sql.append("0")
            elif name == "query" and value.split():         # every word, in the file's own words or in a label
                known = [t["value"] for t in self.tags()]
                where = f.get("where") or ANY
                for word in value.casefold().split():
                    if where or wild(word):
                        part, more = self._word_in(word, where, known)
                        sql.append(part)
                        values += more
                        continue
                    if bit := colours.word(word):
                        sql.append("colours & ?")
                        values.append(bit)
                        continue
                    labels = [t for t in known if word in t.casefold()]
                    marks = ", ".join("?" * len(labels))
                    faces, who = self._faces_named(word)
                    sql.append(f"(instr(words, ?) OR id IN (SELECT file FROM tags WHERE tag IN ({marks})) OR {faces} "
                               "OR id IN (SELECT file FROM written WHERE instr(written.words, ?)))")
                    values += [word, *labels, *who, plain(word) or word]
        for label in f.get("hidden") or ():
            sql.append("id NOT IN (SELECT file FROM tags WHERE tag = ?)")
            values.append(label)
        return " AND ".join(sql), values

    hidden: tuple[str, ...] = ()                # labels that are left out of the timeline: see core/library.py
    shots: tuple[tuple[str, ...], str, tuple[str, ...]] = (), "", ()    # the names of screenshots, the label they get, and folders with nothing else

    # ---- a label on the screenshots
    def label_shots(self, names: tuple[str, ...], label: str, folders: tuple[str, ...] = ()) -> int:
        """From now on those with one of these names, or in a folder with one, or anywhere in one of `folders`, have the label. How many were changed.
        Labels put on by this are taken off again when they no longer fit. What the user does by hand always goes first."""
        self.shots = (names, label, folders) if label else ((), "", ())
        with self.write() as db:
            part, values = self._shot()
            stale = [tuple(r) for r in db.execute(f"SELECT file, tag FROM auto LEFT JOIN files ON id = file WHERE tag != ? OR id IS NULL OR NOT {part}",
                                                  (label, *values))]
            db.executemany("DELETE FROM tags WHERE file = ? AND tag = ? AND EXISTS (SELECT 1 FROM labels WHERE labels.file = tags.file AND labels.tag = tags.tag AND added)", stale)
            db.executemany("DELETE FROM labels WHERE file = ? AND tag = ? AND added", stale)
            db.executemany("DELETE FROM auto WHERE file = ? AND tag = ?", stale)
            return len(stale) + self._label_new(db)

    def _shot(self) -> tuple[str, list]:
        names, _label, places = self.shots
        return (f"({' OR '.join(['0', *['named(?, name) OR foldered(?, folder)'] * len(names), *['below(?, folder)'] * len(places)])})",
                [*(n for n in names for _ in range(2)), *places])

    def _label_new(self, db, ids: list[str] | None = None) -> int:
        """ids: only these, which have just been read."""
        label = self.shots[1]
        if not label:
            return 0
        part, values = self._shot()
        among = "" if ids is None else "id IN (SELECT value FROM json_each(?)) AND "
        found = [(r[0], label) for r in db.execute(
            f"SELECT id FROM files WHERE {among}{part} AND NOT EXISTS (SELECT 1 FROM labels WHERE file = id AND tag = ?) "
            "AND NOT EXISTS (SELECT 1 FROM tags WHERE file = id AND tag = ?)", ([] if ids is None else [json.dumps(ids)]) + [*values, label, label])]
        for table in ("labels (file, tag, added) VALUES (?, ?, 1)", "tags VALUES (?, ?)", "auto VALUES (?, ?)"):
            db.executemany(f"INSERT OR IGNORE INTO {table}", found)
        return len(found)

    def labelled(self, label: str) -> int:
        return self.db.execute("SELECT COUNT(*) FROM tags WHERE tag = ?", (label,)).fetchone()[0]

    def _word_in(self, word: str, where: str, known: list[str]) -> tuple[str, list]:
        """The word in one kind of place, or, with * or ?, in any of them."""
        sql, values = [], []
        if where in (ANY, BY_NAME):
            sql.append("named(?, name)")
            values.append(word)
        if where in (ANY, FOLDER):
            sql.append("foldered(?, folder)")
            values.append(word)
        if where in (ANY, CAPTION):
            sql.append("fits(?, COALESCE((SELECT note FROM marks WHERE marks.file = files.id), caption))")
            values.append(word)
        if where in (ANY, LABEL):
            labels = [t for t in known if fits(word, t, *(t.split("/") if wild(word) else ()))]
            sql.append(f"id IN (SELECT file FROM tags WHERE tag IN ({', '.join('?' * len(labels))}))")
            values += labels
        if where in (ANY, PERSON):
            faces, who = self._faces_named(word)
            sql.append(faces)
            values += who
        if (where == WRITTEN or where == ANY and not wild(word)) and (read := plain(word)):
            sql.append("id IN (SELECT file FROM written WHERE words != '' AND nearly(?, words))")
            values.append(read)
        return f"({' OR '.join(sql)})", values

    def buckets(self, by: str = NEWEST, **filters) -> list[dict]:
        where, values = self._where(filters)
        # Most of the filters must read every row, and that is ten times as fast straight through as by way of the months.
        straight = "NOT INDEXED" if any(filters.get(f) for f in ("hidden", "query", "colour", "kind", "folder", "between", "changed")) else ""
        rows = self.db.execute(f"SELECT {PARTS[by]} part, COUNT(*) FROM files {straight} WHERE {where} GROUP BY part",
                               values).fetchall()
        rows.sort(key=lambda r: natural(r[0]), reverse=by in (NEWEST, NAME_DOWN))
        return [{"timeBucket": r[0], "count": r[1]} for r in rows]

    def bucket(self, time_bucket: str, by: str = NEWEST, **filters) -> dict:
        where, values = self._where(filters)
        rows = self.db.execute(
            f"SELECT id, name, taken, image, width, height, duration, size, mtime, star FROM files LEFT JOIN marks ON file = id "
            f"WHERE {PARTS[by]} = ? AND {where} ORDER BY {ORDERS[by]}", [time_bucket, *values]).fetchall()
        return {"id": [r["id"] for r in rows], "fileCreatedAt": [r["taken"] for r in rows],
                "isImage": [bool(r["image"]) for r in rows], "isFavorite": [bool(r["star"]) for r in rows],
                "ratio": [_ratio(r) for r in rows], "duration": [r["duration"] for r in rows],
                "thumbhash": [_version(r) for r in rows], "ownerId": [""] * len(rows),
                "originalFileName": [r["name"] for r in rows]}

    def search(self, query: str, smart: bool = False, page: int = 1, size: int = config.SEARCH_PAGE, by: str = NEWEST,
               **filters) -> dict:
        where, values = self._where(filters | {"query": query})
        rows = self.db.execute(f"SELECT * FROM files LEFT JOIN marks ON file = id WHERE {where} "
                               f"ORDER BY {ORDERS[by]} LIMIT ? OFFSET ?",
                               [*values, size + 1, (page - 1) * size]).fetchall()
        return {"items": [self._dto(r) for r in rows[:size]], "nextPage": page + 1 if len(rows) > size else None}

    # ---- colours
    def without_colours(self, most: int, but: set[str] = frozenset(), away: set[str] = frozenset()) -> tuple[list[tuple[str, str]], int]:
        """Some pictures nobody has looked at yet, as (id, version), newest first, and how many there are.
        but: pictures to leave out. away: folders that cannot be reached; nothing below them is included either."""
        rest = "FROM files WHERE whole AND colours IS NULL"     # a file in the cloud is not fetched for this
        values = []
        if but:
            rest += " AND id NOT IN (SELECT value FROM json_each(?))"
            values.append(json.dumps(list(but)))
        if away:
            rest += (" AND NOT EXISTS (SELECT 1 FROM json_each(?) WHERE folder = value OR "
                     "substr(folder, 1, length(value) + 1) = value || '\\')")
            values.append(json.dumps([a.rstrip("\\") for a in away]))
        rows = self.db.execute(f"SELECT id, size, mtime {rest} ORDER BY month DESC LIMIT ?", (*values, most)).fetchall()
        return [(r["id"], _version(r)) for r in rows], self.db.execute(f"SELECT COUNT(*) {rest}", values).fetchone()[0]

    def set_colours(self, found: list[tuple[int, str, str]]) -> None:
        """(bits, id, version) for each. A file that has changed since it was looked at is left for the next time."""
        with self.write() as db:
            now = {i: _version(r) for _bits, i, _v in found
                   if (r := db.execute("SELECT size, mtime FROM files WHERE id = ?", (i,)).fetchone())}
            db.executemany("UPDATE files SET colours = ? WHERE id = ?", [(bits, i) for bits, i, v in found if now.get(i) == v])

    # ---- what is in the pictures (core/look.py)
    _UNSEEN = "FROM files LEFT JOIN seen ON file = id AND seen.size = files.size AND seen.mtime = files.mtime AND COALESCE(seen.model, '" + config.LOOK_USUAL + "') = ? WHERE whole AND v IS NULL"

    def seen_facts(self, model: str = config.LOOK_USUAL) -> dict[str, int]:
        left = self.db.execute(f"SELECT COUNT(*) {self._UNSEEN}", (model,)).fetchone()[0]
        return {"left": left, "seen": self.db.execute("SELECT COUNT(*) FROM files WHERE whole").fetchone()[0] - left}

    def without_sight(self, most: int, but: set[str], away: set[str], model: str = config.LOOK_USUAL) -> list[tuple[str, int, float, str]]:
        """Some pictures nobody has looked at yet, as (id, size, time, version), the newest first."""
        rows = self.db.execute(f"SELECT id, files.size, files.mtime {self._UNSEEN} AND id NOT IN (SELECT value FROM json_each(?)) "
                               "AND NOT EXISTS (SELECT 1 FROM json_each(?) WHERE folder = value OR substr(folder, 1, length(value) + 1) = value || '\\') "
                               "ORDER BY month DESC LIMIT ?", (model, json.dumps(list(but)), json.dumps([a.rstrip("\\") for a in away]), most)).fetchall()
        return [(r["id"], r["size"], r["mtime"], _version(r)) for r in rows]

    def has_sight(self, asset_id: str, model: str = config.LOOK_USUAL) -> bool:
        return self.db.execute("SELECT 1 FROM seen WHERE file = ? AND COALESCE(model, ?) = ?", (asset_id, config.LOOK_USUAL, model)).fetchone() is not None

    def in_order(self, ids: list[str], by: str) -> list[str]:
        return [r[0] for r in self.db.execute(f"SELECT id FROM files WHERE id IN (SELECT value FROM json_each(?)) ORDER BY {ORDERS[by]}", (json.dumps(ids),))]

    def set_sight(self, found: list[tuple[str, int, float, bytes]], model: str = config.LOOK_USUAL) -> None:
        """What each has become, as numbers; empty for one that cannot be drawn."""
        if found:
            with self.write() as db:
                db.executemany("INSERT OR REPLACE INTO seen (file, size, mtime, v, model) VALUES (?, ?, ?, ?, ?)", [(*f, model) for f in found])
                db.execute("DELETE FROM seen WHERE file NOT IN (SELECT id FROM files)")

    # ---- what is written in them (core/read.py)
    _UNREAD = ("FROM files LEFT JOIN written ON file = id AND written.size = files.size AND written.mtime = files.mtime AND written.model = ? "
               "WHERE whole AND (image OR ?) AND lines IS NULL")

    sure, sure_film = config.READ_SHOW, config.READ_FILM_SHOW       # what the user has chosen is sure enough, in pictures and in videos

    def written_facts(self, model: str, films: bool = False) -> dict[str, int]:
        left = self.db.execute(f"SELECT COUNT(*) {self._UNREAD}", (model, films)).fetchone()[0]
        return {"left": left, "seen": self.db.execute("SELECT COUNT(*) FROM files WHERE whole AND (image OR ?)", (films,)).fetchone()[0] - left}

    def has_written(self) -> bool:
        return self.db.execute("SELECT 1 FROM written LIMIT 1").fetchone() is not None

    def unread(self, model: str, films: bool = False, most: int = -1, but: set[str] = frozenset()) -> list[tuple[str, int, float]]:
        """The pictures this model has not read, as (id, size, time), the newest first. Videos take longer, and come last.
        most: no more than so many. but: pictures to leave out."""
        return [tuple(r) for r in self.db.execute(f"SELECT id, files.size, files.mtime {self._UNREAD} AND id NOT IN (SELECT value FROM json_each(?)) "
                                                  "ORDER BY image DESC, month DESC LIMIT ?", (model, films, json.dumps(list(but)), most))]

    def read_films_again(self) -> None:
        """What has been read can be searched for until then."""
        with self.write() as db:
            db.execute("UPDATE written SET mtime = -1 WHERE file IN (SELECT id FROM files WHERE NOT image)")

    def set_written(self, model: str, found: list[tuple[str, int, float, list[tuple]]]) -> None:
        """Each line as (words, how sure), and in a video also where, in ms. All are kept, and those that are sure enough can be searched for."""
        if found:
            with self.write() as db:
                db.executemany("INSERT OR REPLACE INTO written VALUES (?, ?, ?, ?, ?, ?)",
                               [(i, size, mtime, model, json.dumps(lines, ensure_ascii=False), plain(self._read(lines))) for i, size, mtime, lines in found])
                db.execute("DELETE FROM written WHERE file NOT IN (SELECT id FROM files)")

    def sure_of_written(self, sure: float, film: float) -> None:
        """Another choice of what is sure enough. Nothing has to be read again."""
        self.sure, self.sure_film = sure, film
        with self.write() as db:
            rows = db.execute("SELECT file, lines FROM written WHERE lines != '[]'").fetchall()
            db.executemany("UPDATE written SET words = ? WHERE file = ?", [(plain(self._read(json.loads(r[1]))), r[0]) for r in rows])

    def _read(self, lines: list) -> str:
        return " ".join(line[0] for line in _sure(lines, self.sure, self.sure_film))

    def written_in(self, asset_id: str) -> list[tuple[str, int | None]]:
        """Each line, and where in the video it is."""
        r = self.db.execute("SELECT lines FROM written WHERE file = ?", (asset_id,)).fetchone()
        return [(line[0], line[2] if len(line) > 2 else None) for line in _sure(json.loads(r[0]), self.sure, self.sure_film)] if r else []

    def those(self, **filters) -> list[str]:
        """The ones that the filters let through."""
        where, values = self._where(filters)
        return [r[0] for r in self.db.execute(f"SELECT id FROM files WHERE {where}", values)]

    # ---- the same picture elsewhere (core/alike.py)
    def of_size(self, size: int) -> list[tuple[str, str]]:
        """Files that may be the same one, as (id, path)."""
        return [(r[0], r[1]) for r in self.db.execute("SELECT id, path FROM files WHERE size = ? AND whole", (size,))]

    def prints(self, images: bool) -> list[tuple[str, str, float, int | None, bytes | None]]:
        """(id, version, shape, length, print) of every picture, or every video. The print is None until somebody has made it."""
        rows = self.db.execute("SELECT id, size, mtime, width, height, duration, prints.version, print FROM files "
                               "LEFT JOIN prints ON file = id WHERE image = ? AND whole", (int(images),))
        return [(r["id"], v := _version(r), r["width"] / r["height"] if r["width"] and r["height"] else 0.0, r["duration"],
                 r["print"] if r["version"] == v else None) for r in rows]

    def sums(self, wanted: list[str] | str) -> list[tuple[str, str, str, str, str | None]]:
        """(id, version, path, folder, SHA-1) of these pictures, or of all in and below a folder, the newest first.
        The last is None until somebody has read the file."""
        if isinstance(wanted, str):
            where, values = self._where({"folder": wanted})
        else:
            where, values = "id IN (SELECT value FROM json_each(?))", [json.dumps(wanted)]
        rows = self.db.execute(f"SELECT id, size, mtime, path, folder, sums.version, sum FROM files LEFT JOIN sums ON file = id "
                               f"WHERE {where} ORDER BY taken DESC, id", values)
        return [(r["id"], v := _version(r), r["path"], r["folder"], r["sum"] if r["version"] == v else None) for r in rows]

    def same_size(self) -> list[str]:
        """Those that may be the same file as another one."""
        return [r[0] for r in self.db.execute("SELECT id FROM files WHERE whole AND size IN "
                                              "(SELECT size FROM files WHERE whole GROUP BY size HAVING COUNT(*) > 1)")]

    def copies(self, ids: list[str]) -> list[dict]:
        """The pictures, and what tells which of several copies is the best."""
        rows = self.db.execute("SELECT * FROM files LEFT JOIN marks ON file = id WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))
        return [self._dto(r) | {"size": r["size"], "folder": r["folder"], "known": sum(
            bool(r[k]) for k in ("make", "model", "aperture", "iso", "lat", "caption", "note", "star"))} for r in rows]

    def told_apart(self) -> set[tuple[str, str]]:
        """Pairs the user has kept both of, so they are no longer duplicates. The smallest id first."""
        return {(r[0], r[1]) for r in self.db.execute("SELECT a, b FROM apart")}

    def tell_apart(self, pairs: list[tuple[str, str]]) -> None:
        with self.write() as db:
            db.execute("DELETE FROM apart WHERE a NOT IN (SELECT id FROM files) OR b NOT IN (SELECT id FROM files)")
            db.executemany("INSERT OR IGNORE INTO apart VALUES (?, ?)", pairs)

    def hand_over(self, to: str, ids: list[str]) -> None:
        """The one that is kept gets the albums, the star and the labels of the others."""
        with self.write() as db:
            marks = ", ".join("?" * len(ids))
            db.execute(f"INSERT OR IGNORE INTO album_files SELECT DISTINCT album, ? FROM album_files WHERE file IN ({marks})", (to, *ids))
            star = db.execute(f"SELECT 1 FROM marks WHERE star AND file IN ({marks})", ids).fetchone()
            own = {r[0] for r in db.execute("SELECT tag FROM tags WHERE file = ?", (to,))}
            labels = [t for r in db.execute(f"SELECT DISTINCT tag FROM tags WHERE file IN ({marks})", ids) if (t := r[0]) not in own]
            if star:
                self.update_assets([to], isFavorite=True)
            if labels:
                self.change_labels([to], labels, [])

    def forget_sums(self) -> None:
        """Those of files that are gone."""
        with self.write() as db:
            db.execute("DELETE FROM sums WHERE file NOT IN (SELECT id FROM files)")

    def set_sums(self, found: list[tuple[str, str, str]]) -> None:
        """(SHA-1, id, version) for each."""
        with self.write() as db:
            db.executemany("INSERT OR REPLACE INTO sums (sum, file, version) VALUES (?, ?, ?)", found)

    def forget_prints(self) -> None:
        """Those of files that are gone."""
        with self.write() as db:
            db.execute("DELETE FROM prints WHERE file NOT IN (SELECT id FROM files)")

    def set_prints(self, found: list[tuple[bytes, str, str]]) -> None:
        """(print, id, version) for each."""
        with self.write() as db:
            db.executemany("INSERT OR REPLACE INTO prints (print, file, version) VALUES (?, ?, ?)", found)

    def some(self, ids: list[str]) -> list[dict]:
        rows = self.db.execute("SELECT * FROM files LEFT JOIN marks ON file = id WHERE id IN (SELECT value FROM json_each(?))",
                               (json.dumps(ids),))
        return [self._dto(r) for r in rows]

    def located(self) -> list[tuple[str, float, float, str]]:
        """Id, place and the name of the thumbnail of all that have a place, the newest first."""
        return [(r["id"], r["lat"], r["lon"], cache_key(r["id"], _version(r))) for r in
                self.db.execute("SELECT id, COALESCE(at_lat, files.lat) AS lat, COALESCE(at_lon, files.lon) AS lon, size, mtime "
                                "FROM files LEFT JOIN marks ON file = id WHERE COALESCE(at_lat, files.lat) IS NOT NULL "
                                "AND COALESCE(at_lon, files.lon) IS NOT NULL ORDER BY taken DESC") if r["lat"] or r["lon"]]

    def places_of(self, ids: list[str]) -> dict[str, tuple[float, float] | None]:
        """Where the user has said that these are. None: what the file says counts."""
        found = dict.fromkeys(ids)
        for r in self.db.execute("SELECT file, at_lat, at_lon FROM marks WHERE at_lat IS NOT NULL AND file IN "
                                 "(SELECT value FROM json_each(?))", (json.dumps(ids),)):
            found[r["file"]] = r["at_lat"], r["at_lon"]
        return found

    def put_places(self, places: dict[str, tuple[float, float] | None]) -> None:
        """Kept here. The files are not changed."""
        with self.write() as db:
            here = self._still_here(db, list(places))
            db.executemany("INSERT OR IGNORE INTO marks (file) VALUES (?)", [(i,) for i in here])
            db.executemany("UPDATE marks SET at_lat = ?, at_lon = ? WHERE file = ?", [(*(places[i] or (None, None)), i) for i in here])
        self._tell_missing(list(places), here, tr("ble ikke endret"))

    def moments_of(self, ids: list[str]) -> dict[str, str]:
        """When these were taken, in local time."""
        return {r["id"]: r["taken"] for r in self.db.execute(
            "SELECT id, taken FROM files WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}

    def moments_given(self, ids: list[str]) -> dict[str, str | None]:
        """What the user has said about it. None: what the file says counts."""
        return dict.fromkeys(ids) | {r["file"]: r["at_time"] for r in self.db.execute(
            "SELECT file, at_time FROM marks WHERE at_time IS NOT NULL AND file IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}

    def put_moments(self, moments: dict[str, str | None]) -> None:
        """Kept here. The files are not changed. None: back to what the file says."""
        with self.write() as db:
            here = self._still_here(db, list(moments))
            db.executemany("INSERT OR IGNORE INTO marks (file) VALUES (?)", [(i,) for i in here])
            for i in here:
                r = db.execute("SELECT taken, shot, name, mtime, at_time, was_time FROM files JOIN marks ON file = id WHERE id = ?", (i,)).fetchone()
                was = r["taken"] if r["at_time"] is None else r["was_time"]     # the name it came from may be another now
                taken = moments[i] or was or r["shot"] or metadata.from_name(r["name"]) or metadata.from_clock(r["mtime"])
                db.execute("UPDATE marks SET at_time = ?, was_time = ? WHERE file = ?", (moments[i], was if moments[i] else None, i))
                db.execute("UPDATE files SET taken = ?, month = ? WHERE id = ?", (taken, taken[:7] + "-01", i))
        self._tell_missing(list(moments), here, tr("ble ikke endret"))

    def look_again(self) -> None:
        """Pictures nobody could draw the last time. Windows may have learned it since."""
        with self.write() as db:
            db.execute("UPDATE files SET colours = NULL WHERE colours = ?", (colours.UNSEEN,))

    def videos(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM files WHERE NOT image").fetchone()[0]

    def towns(self) -> list[dict]:
        return []                               # the files only know where on the map it was

    def cameras(self) -> list[dict]:
        """make, model and how many pictures."""
        return [dict(r) for r in self.db.execute("SELECT make, COALESCE(model, '') AS model, COUNT(*) AS count FROM files "
                                                 "WHERE COALESCE(make, '') != '' GROUP BY make, COALESCE(model, '')")]

    def count_colours(self, **filters) -> dict[str, int]:
        """How many pictures have each colour."""
        where, values = self._where(filters)
        parts = ", ".join(f"COALESCE(SUM(colours & {bit} != 0), 0)" for bit in colours.BITS.values())
        return dict(zip(colours.BITS, self.db.execute(f"SELECT {parts} FROM files NOT INDEXED WHERE {where}", values).fetchone()))

    def _row(self, asset_id: str) -> sqlite3.Row:
        r = self.db.execute("SELECT * FROM files LEFT JOIN marks ON file = id WHERE id = ?", (asset_id,)).fetchone()
        if r is None:
            raise ValueError(tr("Bildet er ikke lenger i biblioteket."))
        return r

    def path(self, asset_id: str) -> str:
        return self._row(asset_id)["path"]

    def at(self, path: str) -> str | None:
        """The id of the picture with this path."""
        r = self.db.execute("SELECT id FROM files WHERE place = ?", (ident(path),)).fetchone()
        return r and r["id"]

    def _settled(self, work: Callable):
        """`work` finds a file by its path. If files got new names meanwhile it may have been the wrong one, so once more."""
        while True:
            before, moving = self.names()
            if moving:
                with self._moving:              # until they have them, or for good if the app was stopped
                    with contextlib.suppress(sqlite3.Error):
                        self.recover()
                    if self.names()[1]:         # the library cannot be written to. Nobody gives new names while we are here
                        return work()
                continue
            try:
                result = work()
            except Exception:
                if self.names() == (before, False):
                    raise
            else:
                if self.names() == (before, False):
                    return result
                if hasattr(result, "close"):    # an open file cannot get its new name
                    result.close()

    def names(self) -> tuple[int, bool]:
        """How many times files have got new names, in any window, and whether they are getting them now. Then no path
        here can be trusted."""
        r = self.db.execute("SELECT (SELECT user_version FROM pragma_user_version), "
                            "EXISTS (SELECT 1 FROM moving WHERE NOT waits)").fetchone()
        return r[0], bool(r[1])

    @staticmethod
    def _count_names(db) -> None:
        db.execute(f"PRAGMA user_version = {db.execute('PRAGMA user_version').fetchone()[0] + 1}")

    def wait_for_names(self, seconds: float) -> bool:
        """False if files are still getting new names after so long."""
        if free := self._moving.acquire(seconds):
            self._moving.release()
        return free

    @staticmethod
    def _dto(r: sqlite3.Row) -> dict:
        d = {"id": r["id"], "originalFileName": r["name"], "originalPath": r["path"], "localDateTime": r["taken"],
             "fileCreatedAt": r["taken"], "type": "IMAGE" if r["image"] else "VIDEO", "isFavorite": bool(r["star"]),
             "width": r["width"], "height": r["height"], "duration": r["duration"], "thumbhash": _version(r), "ownerId": ""}
        if "note" in r.keys():                         # only where marks were joined in: the caption the user has, or the one in the file
            d["exifInfo"] = {"description": r["caption"] if r["note"] is None else r["note"]}
        return d

    def asset(self, asset_id: str) -> dict:
        r = self._row(asset_id)
        tags = [t[0] for t in self.db.execute("SELECT tag FROM tags WHERE file = ? ORDER BY tag", (asset_id,))]
        return self._dto(r) | {
            "folder": r["folder"], "kept": self._kept(r["path"]) is not None, "tags": [{"id": t, "value": t} for t in tags], "written": self.written_in(asset_id),
            "exifInfo": {"make": r["make"], "model": r["model"], "fNumber": r["aperture"], "exposureTime": r["exposure"],
                         "iso": r["iso"], "focalLength": r["focal"], "latitude": r["lat"] if r["at_lat"] is None else r["at_lat"],
                         "longitude": r["lon"] if r["at_lat"] is None else r["at_lon"],
                         "fileSizeInByte": r["size"], "exifImageWidth": r["width"], "exifImageHeight": r["height"],
                         "description": r["caption"] if r["note"] is None else r["note"]}}

    def sizes(self, ids: list[str]) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            out.update((r[0], r[1] or 0) for r in self.db.execute(
                f"SELECT id, size FROM files WHERE id IN ({','.join('?' * len(part))})", part))
        return out

    def thumbnail(self, asset_id: str, size: str = "thumbnail", edited: bool = True) -> bytes:
        return self._settled(lambda: self._draw(self.path(asset_id), size))

    def original(self, asset_id: str) -> bytes:
        return self._settled(lambda: Path(self.path(asset_id)).read_bytes())

    def hold(self, asset_id: str) -> BinaryIO:
        """The file, open: until it is closed it keeps the name it has."""
        return self._settled(lambda: open(self.path(asset_id), "rb"))

    def edited_suffix(self, asset_id: str) -> str: return ""

    def download(self, asset_id: str, path, cancel, got=None) -> bool:
        with self.hold(asset_id) as source, open(path, "wb") as out:
            whole = os.fstat(source.fileno()).st_size if got else 0
            step = whole // 64 or 1 << 20
            here, nxt = 0, step
            while chunk := source.read(1 << 20):
                if cancel.is_set():
                    return False
                out.write(chunk)
                if got:
                    here += len(chunk)
                    if whole and here >= nxt:
                        got(here, whole)
                        nxt = here + step
            if got and whole:
                got(whole, whole)
        return True

    def url(self, asset_id: str) -> str:
        """For the video player."""
        return Path(self.path(asset_id)).as_uri()

    # ---- changes, in the database only
    @staticmethod
    def _still_here(db, ids: list[str]) -> list[str]:
        """A file may have moved while the user was choosing."""
        return [i for i in ids if db.execute("SELECT 1 FROM files WHERE id = ?", (i,)).fetchone()]

    @staticmethod
    def _tell_missing(ids: list[str], here: list[str], what: str) -> None:
        if len(here) < len(ids):
            raise ValueError(many(len(ids), "Bildet er flyttet eller slettet i mellomtiden, og {what}. Velg det på nytt og prøv igjen.",
                                  "{some} av {n} bilder er flyttet eller slettet i mellomtiden, og {what}. Velg dem på nytt og prøv igjen.",
                                  some=len(ids) - len(here), what=what))

    def update_assets(self, ids: list[str], **changes) -> None:
        with self.write() as db:
            every, ids = ids, self._still_here(db, ids)
            db.executemany("INSERT OR IGNORE INTO marks (file) VALUES (?)", [(i,) for i in ids])
            if "isFavorite" in changes:
                db.executemany("UPDATE marks SET star = ? WHERE file = ?", [(int(changes["isFavorite"]), i) for i in ids])
            if "description" in changes:
                db.executemany("UPDATE marks SET note = ? WHERE file = ?", [(changes["description"], i) for i in ids])
                self._find_words(db, ids)
                self._to_write(db, ids, [""])
        self._tell_missing(every, ids, tr("ble ikke endret"))

    def labels_of(self, ids: list[str]) -> dict[str, int]:
        """The labels on these pictures, and on how many of them each is."""
        found: dict[str, int] = {}
        for i in ids:
            for r in self.db.execute("SELECT tag FROM tags WHERE file = ?", (i,)):
                found[r[0]] = found.get(r[0], 0) + 1
        return found

    def change_labels(self, ids: list[str], add: list[str], remove: list[str]) -> None:
        """Kept here. The files are not changed, unless the user has asked for that (`write_words`)."""
        with self.write() as db:
            here = self._still_here(db, ids)
            db.executemany("INSERT OR REPLACE INTO labels VALUES (?, ?, ?)",
                           [(i, t, on) for i in here for on, tags in ((1, add), (0, remove)) for t in tags])
            db.executemany("DELETE FROM auto WHERE file = ? AND tag = ?", [(i, t) for i in here for t in (*add, *remove)])
            self._apply_labels(db, here)
            self._to_write(db, here, [*add, *remove])
        self._tell_missing(ids, here, tr("fikk ikke etikettene"))

    # ---- captions and labels in the files themselves
    def _to_write(self, db, ids: list[str], what: list[str]) -> None:
        if self.in_files:
            db.executemany("INSERT OR IGNORE INTO unwritten VALUES (?, ?)", [(i, w) for i in ids for w in what])

    def unwritten(self) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT DISTINCT file FROM unwritten")]

    def name_of(self, asset_id: str) -> str:
        r = self.db.execute("SELECT name FROM files WHERE id = ?", (asset_id,)).fetchone()
        return r[0] if r else ""

    def only_here(self) -> list[str]:
        """Pictures with a caption or labels that are not in the file."""
        return [r[0] for r in self.db.execute("SELECT id FROM files WHERE id IN (SELECT file FROM labels WHERE NOT EXISTS "
                                              "(SELECT 1 FROM auto WHERE auto.file = labels.file AND auto.tag = labels.tag)) OR "
                                              "id IN (SELECT file FROM marks WHERE note IS NOT NULL)")]

    def write_later(self, ids: list[str] | None) -> None:
        """All that the user has said about these. None: nothing more is to be written."""
        with self.write() as db:
            if ids is None:
                db.execute("DELETE FROM unwritten")
                return
            for i in ids:
                self._to_write(db, [i], [r[0] for r in db.execute(
                    "SELECT '' FROM marks WHERE file = ? AND note IS NOT NULL UNION SELECT tag FROM labels WHERE file = ? "
                    "AND NOT EXISTS (SELECT 1 FROM auto WHERE auto.file = labels.file AND auto.tag = labels.tag)", (i, i))])

    @staticmethod
    def _said(db, asset_id: str) -> tuple[str | None, dict[str, int]]:
        """What the user has said that is to be written: the caption, and the labels put on (1) and taken off (0)."""
        note = db.execute("SELECT note FROM marks JOIN unwritten USING (file) WHERE file = ? AND what = ''", (asset_id,)).fetchone()
        return note and note[0], {r[0]: r[1] for r in db.execute(
            "SELECT tag, added FROM labels JOIN unwritten USING (file) WHERE file = ? AND what = tag", (asset_id,))}

    def _look(self, asset_id: str) -> tuple[Path, os.stat_result]:
        """The file as it is now. Another program may have changed it, or put another picture there, since it was last read."""
        r = self._row(asset_id)
        path = Path(r["path"])
        stat = path.stat()
        if (r["size"], r["mtime"], bool(r["whole"])) != (stat.st_size, stat.st_mtime, True):
            with open(path, "rb"):              # says why, if it cannot be read
                pass
            self._file_changed(path)
        return path, stat

    def write_words(self, asset_id: str) -> None:
        """The caption and the labels into the file, or into a file beside it for those that are not JPEG or PNG. Only what the
        user has said is changed: other labels in the file stay."""
        with self._moving:
            self.recover()
            r = self.db.execute("SELECT path FROM files WHERE id = ?", (asset_id,)).fetchone()
            if r is None:
                return self._written(asset_id, None)     # it is no longer in the library
            if not os.path.exists(r["path"]) or os.stat(r["path"]).st_file_attributes & IN_CLOUD:
                return                          # reading it would download it. It waits until it is here
            path, was = self._look(asset_id)
            said = caption, labels = self._said(self.db, asset_id)
            if caption is None and not labels:
                return self._written(asset_id, said)
            inside, goal = path.suffix.lower() in config.REPLACED, path
            if not inside:
                goal = Path(rename.note(str(path)))
                was = goal.stat() if goal.exists() else None
            elif not os.access(path, os.W_OK):
                raise ValueError(tr("Filen er skrivebeskyttet."))
            old = goal.read_bytes() if was else None
            tags = metadata.of(old, path.suffix.lower()).tags if inside else metadata.notes(old)[0] if old else []
            if not inside and not tags:         # nothing beside it says otherwise
                tags = [t[0] for t in self.db.execute(
                    "SELECT tag FROM tags WHERE file = ? AND (? OR tag NOT IN (SELECT tag FROM labels WHERE labels.file = tags.file)) "
                    "AND tag NOT IN (SELECT tag FROM auto WHERE auto.file = tags.file)",
                    (asset_id, old is None))]
            tags = sorted({t for t in tags if labels.get(t, 1)} | {t for t, on in labels.items() if on}, key=str.casefold)
            try:
                new = (inscribe.words if inside else inscribe.packet)(old, tags if labels else None, caption)
            except inscribe.Unfit:              # and will not be the next time either
                self._written(asset_id, said)
                raise ValueError(tr("Filen er skadet eller uvanlig, så den er ikke endret.") if inside else
                                 tr("«{name}» er skadet eller uvanlig, så den er ikke endret.", name=goal.name)) from None
            if new != old and not self._swap(goal, new, was, asset_id if inside else None):
                return                          # another program has just saved it. The next time, with what it says then
            self._written(asset_id, said, tags if inside else None)

    def _swap(self, path: Path, data: bytes, was: os.stat_result | None, picture: str | None) -> bool:
        """The same picture, or the notes beside one, with other words. It keeps its date, and its original if it has been edited.
        False if somebody has changed the file since `was`."""
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")
        colours = picture and self.db.execute("SELECT colours FROM files WHERE id = ?", (picture,)).fetchone()[0]
        try:
            now = self._beside(tmp, data, was if picture else None)
            if picture:
                with self._surely(), self.write() as db:
                    db.execute("INSERT OR REPLACE INTO originals SELECT path, ?, ?, was_size, was_mtime FROM originals WHERE size = ? AND mtime = ?",
                               (now.st_size, now.st_mtime, was.st_size, was.st_mtime))
            for wait in (*config.SAVE_TRIES, None):
                if path.exists() if was is None else not self._untouched(path, was):
                    return False
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:         # a virus scanner or another program is reading it
                    if wait is None:
                        raise
                    time.sleep(wait)
        finally:
            tmp.unlink(missing_ok=True)
        if picture:
            self._settle(path)
            with contextlib.suppress(sqlite3.Error), self.write() as db:    # they are the same as before
                db.execute("UPDATE files SET colours = ? WHERE id = ? AND size = ? AND mtime = ?",
                           (colours, picture, now.st_size, now.st_mtime))
        return True

    def _written(self, asset_id: str, said: tuple | None, tags: list[str] | None = None) -> None:
        """Off the list, unless something more has been said meanwhile. tags: those in the file now. What the file itself says
        is not kept here too."""
        with self.write() as db:
            if said and self._said(db, asset_id) != said:
                return
            db.execute("DELETE FROM unwritten WHERE file = ?", (asset_id,))
            if tags is None:
                return
            r = db.execute("SELECT * FROM files WHERE id = ?", (asset_id,)).fetchone()
            try:
                f, now = metadata.read(Path(r["path"])), os.stat(r["path"])
            except OSError:
                return
            if (r["size"], r["mtime"], r["caption"]) != (now.st_size, now.st_mtime, f.caption):
                return
            db.execute("UPDATE marks SET note = NULL WHERE file = ? AND note = ?", (asset_id, f.caption))
            if set(f.tags) == set(tags):
                db.executemany("DELETE FROM labels WHERE file = ? AND tag = ? AND added = ?",
                               [(asset_id, t, on) for t, on in said[1].items()])

    def sidecar(self, asset_id: str) -> tuple[list[str], str | None, tuple[float, float] | None, str | None] | None:
        """All labels, and the caption, the place and the time given here, for a picture on its way to Immich. None if the file says it all."""
        r, spot = self._row(asset_id), self.places_of([asset_id])[asset_id]
        note, moment = r["note"], r["at_time"]
        if note is None and spot is None and moment is None and not self.db.execute(
                "SELECT 1 FROM labels WHERE file = ? AND NOT EXISTS (SELECT 1 FROM auto WHERE auto.file = labels.file AND auto.tag = labels.tag)", (asset_id,)).fetchone():
            return None
        return sorted(set(self.labels_of([asset_id])) - self._by_itself(asset_id)), note, spot, moment

    def _by_itself(self, asset_id: str) -> set[str]:
        """The labels nobody has put on. They stay in the app."""
        return {r[0] for r in self.db.execute("SELECT tag FROM auto WHERE file = ?", (asset_id,))}

    def create_album(self, name: str, ids: list[str]) -> dict:
        album = uuid.uuid4().hex
        with self.write() as db:
            db.execute("INSERT INTO albums VALUES (?, ?)", (album, name))
            self.add_to_album(album, ids)
        return {"id": album}

    def add_to_album(self, album_id: str, ids: list[str]) -> list[dict]:
        with self.write() as db:
            here = set(self._still_here(db, ids))
            return [{"id": i, "success": False, "error": "not_found"} if i not in here else {"id": i, "success": True} if db.execute(
                "INSERT OR IGNORE INTO album_files VALUES (?, ?)", (album_id, i)).rowcount else
                {"id": i, "success": False, "error": "duplicate"} for i in ids]

    # ---- changes among the files
    def trash_assets(self, ids: list[str], progress=None, cancel=None) -> None:
        """To the Windows recycle bin. What Windows refuses stays where it is, also in the library. Halted when it was stopped."""
        gone, kept, halted = [], {}, False
        with self._moving:                      # a file that is getting a new name gets it first
            self.recover()
            for n, i in enumerate(ids):
                if halted := bool(cancel and cancel.is_set()):
                    kept |= dict.fromkeys(ids[n:], "")
                    break
                if len(gone) >= config.TRASH_STEP:      # so that little is wrong if the app is closed on the way
                    self.store([], gone)
                    gone = []
                r = self.db.execute("SELECT path FROM files WHERE id = ?", (i,)).fetchone()
                if r is None:                   # gone already
                    continue
                if progress:
                    progress(n, len(ids), Path(r["path"]).name)
                original = self._kept(r["path"])
                if original and self._shared(r["path"], original):
                    original = None
                if _missing(r["path"]) or self._recycle(r["path"]):
                    gone.append(r["path"])
                    if original and self._recycle(str(original)):       # or the user would think it was gone
                        self._tidy(original)
                else:
                    kept[i] = r["path"]
            self.store([], gone)
        if halted:
            raise Halted(tr("Stoppet. {done} av {n} filer ligger i papirkurven.", done=len(ids) - len(kept), n=len(ids)), list(kept))
        if kept:
            first = tr("«{name}»", name=Path(next(iter(kept.values()))).name)
            raise Refused(tr("{first} kunne ikke legges i papirkurven, og er ikke slettet. Er den i bruk, eller er ikke disken koblet til?", first=first) if len(ids) == 1 else
                          tr("{kept} av {ids} filer kunne ikke legges i papirkurven, for eksempel {first}. De er ikke slettet. Er disken koblet til?", kept=len(kept), ids=len(ids), first=first), list(kept))

    def listed(self, ids: list[str]) -> list[tuple[str, str, str]]:
        """Id, path and time taken, oldest first. Without those that are gone."""
        rows = [r for i in ids if (r := self.db.execute("SELECT id, path, name, taken FROM files WHERE id = ?", (i,)).fetchone())]
        return [(r["id"], r["path"], r["taken"]) for r in sorted(rows, key=lambda r: (r["taken"], natural(r["name"])))]

    def rename(self, wanted: list[tuple[str, str]], back: bool = False) -> list[tuple[str, str]]:
        """New names for pictures (id, new path), all or none. The date stays, also when it was read from the old name.
        Returns what undoes it, in the same form. back: this is such an undo."""
        with self._moving:
            if self.recover() and not back:     # after the names were worked out. Do they still fit?
                files = [(self.path(i), new) for i, new in wanted]
                folders = rename.Folders([path for path, _new in files])
                if not all(folders.free(path, new) for path, new in files):
                    raise ValueError(tr("Noen filer fikk tilbake et eldre navn akkurat nå, og da er ikke alle de nye navnene ledige. "
                                     "Prøv en gang til."))
            job = self._write_down(wanted)
            at = {r["n"]: r["now"] for r in job}
            there = {path: n for n, path in at.items()}
            try:
                for a, b in rename.steps([(r["now"], r["other"]) for r in job]):
                    rename.move(a, b)
                    n = there.pop(a)
                    at[n], there[b] = b, n
                with self.write() as db:
                    self._move_rows(db, [(r["picture"], r["other"]) for r in job if r["kind"] is None])
                    db.executemany("DELETE FROM moving WHERE n = ?", [(r["n"],) for r in job])
                    self._count_names(db)
            except Exception as exc:
                try:
                    _n, moved, waiting = self._put_right(job, at)
                except sqlite3.Error:           # the library is busy or full. The files are back; recover() does the rest
                    raise exc
                if moved or waiting:
                    raise rename.Halfway(moved, waiting, back) from exc
                raise
        return [(r["picture"], r["goal"]) for r in job if r["kind"] is None]

    def _write_down(self, wanted: list[tuple[str, str]]) -> list[dict]:
        """Which file is to go where, before anything is done. Each file is known by its number on the disk, its size and its
        time, for in the middle of the work the names tell nothing. A file that waits for an older name still gets that one
        if this goes wrong."""
        waits = {(r["picture"], r["kind"]): r for r in self.db.execute("SELECT * FROM moving")}
        owner = {os.path.normcase(r["now"]): r["picture"] for r in waits.values()}      # of notes that wait beside another one
        rows, seen, job = [], set(), uuid.uuid4().hex
        for i, new in wanted:
            path = self.path(i)
            files = {None: (path, new)} | {n: (a, rename.notes(new)[n]) for n in rename.beside(path)
                                           if owner.get(os.path.normcase(a := rename.notes(path)[n]), i) == i}
            for n in (0, 1):
                if (i, n) in waits and os.path.exists(waits[i, n]["now"]):
                    files[n] = waits[i, n]["now"], rename.notes(new)[n]
            for kind, (a, b) in files.items():
                if a == b or os.path.normcase(a) in seen:       # notes that two pictures share go with the first
                    continue
                seen.add(os.path.normcase(a))
                stat = os.stat(a)
                rows.append({"job": job, "picture": i, "kind": kind, "goal": waits[i, kind]["goal"] if (i, kind) in waits else a,
                             "other": b, "now": a, "disk": str(stat.st_dev), "inode": str(stat.st_ino), "size": stat.st_size,
                             "mtime": stat.st_mtime_ns, "waits": 0})
        with self._surely():                    # before the first file is touched
            with self.write() as db:
                db.executemany("DELETE FROM moving WHERE picture = ?", [(i,) for i, _new in wanted])
                n = db.execute("SELECT COALESCE(MAX(n), 0) FROM moving").fetchone()[0]
                for r in rows:
                    n += 1
                    r["n"] = n
                db.executemany(f"INSERT INTO moving ({', '.join(MOVING)}) VALUES (:{', :'.join(MOVING)})", rows)
        return rows

    def _put_right(self, rows: list, at: dict[int, str] | None = None) -> tuple[int, list[tuple[str, str]], int]:
        """Every file back to its goal, from wherever it is now. Can be stopped and started over at any point. What cannot
        go back now keeps the name it has for so long, and the library follows. at: where they are, when that is known.
        Returns how much was changed, (goal, name) for the pictures that have another name, and how many are to get theirs
        back later."""
        at = _found(rows, self.at) if at is None else {n: path for n, path in at.items() if os.path.exists(path)}
        moves, waits = 0, config.RENAME_WAITS

        def move(r, to: str) -> None:
            nonlocal moves, waits
            try:
                rename.move(at[r["n"]], to, waits)
                at[r["n"]] = to
                moves += 1
            except OSError:                     # in use, or its name is taken by one that is
                waits = ()                      # a thousand of them must not be waited for one by one

        def place(goals: list[tuple]) -> None:
            there = {at[r["n"]]: r for r, _goal in goals}
            for a, b in rename.steps([(at[r["n"]], goal) for r, goal in goals]):
                r = there.pop(a, None)
                if r:                           # otherwise it could not step aside
                    move(r, b)
                    there[at[r["n"]]] = r
        aside = lambda r: rename.plain(at[r["n"]]) != at[r["n"]]
        pictures, notes = ([r for r in rows if (r["kind"] is not None) is n and r["n"] in at] for n in (False, True))
        place([(r, r["goal"]) for r in pictures])
        for r in pictures:                      # its name is taken: any other is better than one no program knows
            if aside(r) and os.path.exists(r["goal"]):
                move(r, r["other"] if not os.path.exists(r["other"]) else str(free_path(Path(r["goal"]).parent, Path(r["goal"]).name)))
        now: dict[str, str | None] = {r["picture"]: None for r in rows if r["kind"] is None}
        now |= {r["picture"]: at[r["n"]] for r in pictures if not aside(r)}

        def beside(r) -> str:
            """The notes are where their picture is."""
            i = r["picture"]
            if i not in now:
                now[i] = (known := self.db.execute("SELECT path FROM files WHERE id = ?", (i,)).fetchone()) and known["path"]
            return rename.notes(now[i])[r["kind"]] if now[i] else r["goal"]
        goals = {r["n"]: beside(r) for r in notes} | {r["n"]: r["goal"] for r in pictures}
        place([(r, goals[r["n"]]) for r in notes])
        ours = {os.path.normcase(p) for p in at.values()}

        def waiting(r) -> bool:
            """Whether it can have its name another time: nobody has it, or one that is to give it back."""
            goal = goals[r["n"]]
            return at[r["n"]] != goal and (aside(r) or not os.path.exists(goal) or os.path.normcase(goal) in ours)
        left = [(r["goal"], r["other"], r["now"], r["n"]) for r in rows if r["n"] not in at and _away(r)]
        later = {r["picture"] for r in pictures if waiting(r)}
        left += [(r["goal"] if r["picture"] in later else goals[r["n"]], r["other"] if aside(r) else at[r["n"]], at[r["n"]], r["n"])
                 for r in (*pictures, *notes) if r["picture"] in later or r["kind"] is not None and waiting(r)]
        with self.write() as db:
            changed = self._move_rows(db, [(r["picture"], at[r["n"]]) for r in pictures])
            db.executemany("UPDATE moving SET goal = ?, other = ?, now = ?, waits = 1 WHERE n = ?", left)
            stay = {n for *_what, n in left}
            db.executemany("DELETE FROM moving WHERE n = ?", [(r["n"],) for r in rows if r["n"] not in stay])
            if moves or changed:
                self._count_names(db)
        moved = [(r["goal"], at[r["n"]]) for r in pictures if at[r["n"]] != r["goal"]]
        return max(moves, changed), moved, sum(r["n"] in stay for r in rows if r["kind"] is None)

    def _move_rows(self, db, places: list[tuple[str, str]]) -> int:
        """(id, path) for pictures that may have got another name. All that is said about them follows the id."""
        rows = [(r, path) for i, path in places
                if (r := db.execute("SELECT * FROM files WHERE id = ?", (i,)).fetchone()) and r["path"] != path]
        ours = {r["id"] for r, _path in rows}
        gone = [i for _r, path in rows if (i := self.at(path)) and i not in ours]
        self._put_aside(db, gone, just_now=True)            # a file that had the name before, and is no longer there
        for table, key in (("files", "id"), ("tags", "file"), ("faces", "file"), ("looked", "file")):
            db.executemany(f"DELETE FROM {table} WHERE {key} = ?", [(i,) for i in gone])
        db.executemany("UPDATE files SET place = NULL WHERE id = ?", [(i,) for i in ours])      # two of them may have swapped
        db.executemany("UPDATE files SET path = ?, folder = ?, name = ?, place = ?, words = ? WHERE id = ?", [
            (path, os.path.dirname(path), os.path.basename(path), ident(path), _words(path, r["caption"], r["make"], r["model"]),
             r["id"]) for r, path in rows])
        self._find_words(db, list(ours))
        return len(rows)

    def recover(self) -> int:
        """If the app was stopped while files got new names, they get their old ones back. Returns how much was changed.
        What cannot be reached now is tried again next time."""
        with self._moving:                      # so no window is at work with what is written down here
            rows = self.db.execute("SELECT * FROM moving ORDER BY n").fetchall()
            if not rows:
                return 0
            with self.write() as db:
                db.execute("UPDATE moving SET waits = 0")
            return self._put_right(rows)[0]


    def unstick(self, path: str) -> bool:
        """A file with the ending it only has while it waits for its name, though nobody is to give it one: its folder has
        got a new name, or the library was made anew. It gets its own name back, or one that is free."""
        with self._moving:
            rows = self.db.execute("SELECT * FROM moving").fetchall()
            ways = {os.path.normcase(p) for r in rows for p in (r["now"], rename.aside(r["goal"]), rename.aside(r["other"]))}
            to = Path(rename.plain(path))
            if os.path.normcase(path) in ways or to.suffix.lower() not in {*config.PICKED, *config.RAW, ".xmp"}:
                return False
            try:
                rename.move(path, str(free_path(to.parent, to.name)), ())
            except OSError:
                return False
            return True

    def store_copy(self, info: dict, name: str, data: bytes, mime: str) -> tuple[str, bool]:
        """A new file beside the original. Returns its id, and whether the same copy was there already."""
        source = Path(self.path(info["id"]))
        same = source.parent / safe_name(name)
        if same.is_file() and same.stat().st_size == len(data) and same.read_bytes() == data:
            return self.at(str(same)) or self._take_in(same, info), True
        tmp = source.with_name(f"{safe_name(name)}.{uuid.uuid4().hex[:8]}.part")
        try:
            tmp.write_bytes(data)
            when = datetime.fromisoformat(info["localDateTime"]).timestamp() if info["localDateTime"] >= "1980" else None
            if when:
                os.utime(tmp, (when, when))
            for left in reversed(range(config.NAME_TRIES)):
                path = free_path(source.parent, safe_name(name))
                try:
                    tmp.rename(path)            # fails, rather than replaces, if the name was taken meanwhile
                    break
                except FileExistsError:         # by another copy made at the same time
                    if not left:
                        raise
        finally:
            tmp.unlink(missing_ok=True)
        try:
            return self._take_in(path, info), False
        except sqlite3.Error:                   # the library is full or busy: then it was not saved, and that is what is said
            path.unlink(missing_ok=True)
            raise

    # ---- edits on the picture itself
    def _kept(self, path: str) -> Path | None:
        """The original of an edited file, if the file is still the one that was saved here."""
        try:
            now = os.stat(path)
        except OSError:
            return None
        r = self.db.execute("SELECT * FROM originals WHERE size = ? AND mtime = ?", (now.st_size, now.st_mtime)).fetchone()
        if not r:
            return None
        here = Path(path).parent / config.ORIGINALS / Path(r["path"]).name      # the whole folder may have been moved
        found = []
        for p in dict.fromkeys((Path(r["path"]), here)):
            with contextlib.suppress(OSError):
                it = p.stat()                   # another picture's original may have got the same name since. A disk may round the time
                if it.st_size == r["was_size"] and (off := abs(it.st_mtime - r["was_mtime"])) <= 2:
                    found.append((off, p))
        return min(found, key=lambda f: f[0])[1] if found else None

    def _shared(self, path: str, original: Path) -> bool:
        """Whether another file in the library has the same original: a copy of the edited one, edited further or not."""
        rows = self.db.execute("SELECT f.path FROM originals o JOIN files f ON f.size = o.size AND f.mtime = o.mtime "
                               "WHERE o.was_size = ?", (original.stat().st_size,)).fetchall()
        return any(os.path.normcase(r["path"]) != os.path.normcase(path) and self._kept(r["path"]) == original for r in rows)

    @staticmethod
    def _tidy(original: Path) -> None:
        with contextlib.suppress(OSError):      # not empty
            original.parent.rmdir()

    def _file_changed(self, path: Path, same: bool = False) -> None:
        """New contents under the same name. same: it is surely the same picture, whatever it says about itself."""
        stat = path.stat()
        row, tags = self.describe(str(path), stat.st_size, stat.st_mtime)
        row["fresh"] = 0
        self.store([(row, tags)], same=same)

    def write_tags(self, asset_id: str, wanted: dict[tuple[int, int], str | None]) -> None:
        """Other Exif in the file: see core/tags.py. The original is kept. What was said here about the same goes, since this is newer."""
        with self._moving:
            self.recover()
            path, was = self._look(asset_id)
            if path.suffix.lower() not in config.REPLACED:
                raise ValueError(tr("Bare JPEG og PNG kan endres."))
            try:
                data = every_tag.changed(path.read_bytes(), wanted)
            except inscribe.Unfit:
                raise ValueError(tr("Filen er skadet eller uvanlig, så den er ikke endret.")) from None
            self.replace(asset_id, data, read=was)
            with self.write() as db:
                if (every_tag.MAIN, every_tag.CAPTION) in wanted:
                    db.execute("UPDATE marks SET note = NULL WHERE file = ?", (asset_id,))
                    db.execute("DELETE FROM unwritten WHERE file = ? AND what = ''", (asset_id,))
                if (every_tag.CAMERA, every_tag.TAKEN) in wanted:
                    db.execute("UPDATE marks SET at_time = NULL, was_time = NULL WHERE file = ?", (asset_id,))
                if any((every_tag.PLACE, n) in wanted for n in every_tag.SPOT):
                    db.execute("UPDATE marks SET at_lat = NULL, at_lon = NULL WHERE file = ?", (asset_id,))
            self._settle(path)

    def replace(self, asset_id: str, data: bytes, move=None, read: os.stat_result | None = None) -> None:
        """New contents for the file. It is there all the time, and the original is kept beside it the first time.
        move: where a place in the old picture is in the new one. read: how the file was when these contents were made from it; then
        its words are as they are to be."""
        with self._moving:
            self.recover()
            path, was = self._look(asset_id)
            if read and (read.st_size, read.st_mtime_ns) != (was.st_size, was.st_mtime_ns):
                raise ValueError(tr("Et annet program har endret filen. Prøv igjen."))
            kept, made, swapped = self._kept(str(path)), None, False
            before = self.asset(asset_id)
            if not os.access(path, os.W_OK):
                raise ValueError(tr("Filen er skrivebeskyttet. Lagre som kopi i stedet."))
            tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")
            try:
                now = self._beside(tmp, data, was)
                if kept is None:
                    folder = path.parent / config.ORIGINALS
                    folder.mkdir(exist_ok=True)
                    ctypes.windll.kernel32.SetFileAttributesW(str(folder), 0x2)     # hidden
                    kept = made = free_path(folder, path.name)
                    shutil.copy2(path, made)
                    with open(made, "rb+") as fh:
                        os.fsync(fh.fileno())
                it = kept.stat()
                # On the disk before the file is touched, also if the power goes. A line that fits no file does no harm.
                with self._surely(), self.write() as db:
                    db.execute("INSERT OR REPLACE INTO originals VALUES (?, ?, ?, ?, ?)",
                               (str(kept), now.st_size, now.st_mtime, it.st_size, it.st_mtime))
                os.replace(tmp, path)
                swapped = True
            finally:
                tmp.unlink(missing_ok=True)
                if made and not swapped and self._untouched(path, was):
                    made.unlink(missing_ok=True)
                    self._tidy(made)
            self._settle(path)
            if move:
                with contextlib.suppress(sqlite3.Error), self.write() as db:
                    if made:                    # the first time, or another program has changed it since
                        self._faces_settled(db, asset_id)
                    self._faces_moved(db, asset_id, move, over=True)
            if read:
                return
            with contextlib.suppress(sqlite3.Error, ValueError):    # the words may have come into the file while it was drawn
                self._say_again(asset_id, before)

    @staticmethod
    def _beside(tmp: Path, data: bytes, was: os.stat_result | None) -> os.stat_result:
        """What is to take the place of a file, on the disk. It gets the same second as that one, for pictures that have no
        other date, but never the very same time."""
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if was is None:
            return tmp.stat()
        _born(tmp, was)
        second = 10 ** 9
        os.utime(tmp, ns=(was.st_atime_ns, was.st_mtime_ns // second * second + random.randrange(1, second // 100) * 100))
        return tmp.stat()

    @staticmethod
    def _untouched(path: Path, was: os.stat_result) -> bool:
        """Certain that the file is as it was. If not, its original stays."""
        try:
            now = path.stat()
        except OSError:
            return False
        return (now.st_size, now.st_mtime_ns) == (was.st_size, was.st_mtime_ns)

    def _settle(self, path: Path) -> None:
        """The file is in place, so whatever goes wrong now is put right by the next search, and is no reason to say it failed."""
        with contextlib.suppress(Exception):
            self._file_changed(path, same=True)

    @contextmanager
    def _surely(self):
        """What is written is on the disk, also if the power goes."""
        self.db.execute("PRAGMA synchronous=FULL")
        try:
            yield
        finally:
            self.db.execute("PRAGMA synchronous=NORMAL")

    def bring_back(self, asset_id: str) -> None:
        """The original in its place again. The edited one goes to the recycle bin."""
        with self._moving:
            self.recover()
            path, was = self._look(asset_id)
            original = self._kept(str(path))
            if original is None:
                raise ValueError(tr("Originalen finnes ikke lenger, eller filen er endret av et annet program."))
            shared = self._shared(str(path), original)
            before = self.asset(asset_id)
            tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")
            try:
                shutil.copy2(original, tmp)     # so that all that can fail has been done before the edited one goes
                with open(tmp, "rb+") as fh:
                    os.fsync(fh.fileno())
                if not self._recycle(str(path)):
                    raise ValueError(tr("Det redigerte bildet kunne ikke legges i papirkurven, så ingenting er endret. Er det i bruk?"))
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            if not shared:
                with contextlib.suppress(OSError):      # held by another program: then it only takes up room
                    original.unlink()
                    self._tidy(original)
                    with contextlib.suppress(sqlite3.Error), self.write() as db:
                        db.execute("DELETE FROM originals WHERE size = ? AND mtime = ?", (was.st_size, was.st_mtime))
            self._settle(path)
            with contextlib.suppress(sqlite3.Error), self.write() as db:
                self._faces_home(db, asset_id)
            with contextlib.suppress(sqlite3.Error, ValueError):
                self._say_again(asset_id, before)

    def _say_again(self, asset_id: str, before: dict) -> None:
        """The words may be missing in the file that took the place of the old one, and they are still about the picture."""
        after = self.asset(asset_id)
        caption, had, has = before["exifInfo"]["description"], *({t["value"] for t in a["tags"]} for a in (before, after))
        if (caption or "") != (after["exifInfo"]["description"] or ""):
            self.update_assets([asset_id], description=caption or "")
        if had != has:
            self.change_labels([asset_id], sorted(had - has), sorted(has - had))

    def _take_in(self, path: Path, info: dict) -> str:
        """A copy the app has made, without waiting for the next search. info: about the picture it was made from."""
        stat = path.stat()
        row, tags = self.describe(str(path), stat.st_size, stat.st_mtime)
        if not row["width"]:
            row["width"], row["height"] = info["width"], info["height"]
        row["fresh"] = 0
        self.store([(row, tags)])
        return row["id"]

    def copy_details(self, source: str, target: str, move=None) -> None:
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO marks (file, star, note, at_lat, at_lon, at_time) "
                       "SELECT ?, star, note, at_lat, at_lon, at_time FROM marks WHERE file = ?", (target, source))
            self._apply_moments(db, [target])
            db.execute("INSERT OR IGNORE INTO album_files SELECT album, ? FROM album_files WHERE file = ?", (target, source))
            self._faces_back(db, target, self._faces_aside(db, source))     # the search finds the rest
            self._faces_moved(db, target, move or list, over=False)
            self._find_words(db, [target])
        mine, sure = set(self.labels_of([source])), self._by_itself(source)
        self.change_labels([target], sorted(mine - sure), sorted(self._by_itself(target) - mine))


def natural(name: str) -> str:
    """What to sort by so that 'IMG 2' comes before 'IMG 10', and æ, ø and å last."""
    return re.sub(r"\d+", lambda m: m[0].zfill(20), name.casefold().translate(LAST))


_natural_kept = lru_cache(maxsize=config.NAMES_KEPT)(natural)       # asked again for every page of a sorted library


def initial(name: str) -> str:
    """The heading a file name belongs under."""
    first = name[:1].upper()
    return f"{NAME}:" + ("0–9" if first.isdigit() else first if first.isalpha() else "#")


LAST = str.maketrans({"æ": "z\x01", "ä": "z\x01", "ø": "z\x02", "ö": "z\x02", "å": "z\x03"})
_BY_SIZE = "'size:' || CASE " + " ".join(f"WHEN size >= {least} THEN {n}" for n, (least, _t) in enumerate(SIZES)) + " END"
PARTS = {NEWEST: "month", OLDEST: "month", NAME: "initial(name)", NAME_DOWN: "initial(name)", SIZE: _BY_SIZE}
ORDERS = {NEWEST: "taken DESC, name DESC", OLDEST: "taken, name", NAME: "natural(name), taken, id",
          NAME_DOWN: "natural(name) DESC, taken DESC, id", SIZE: "size DESC, name, id"}


def _words(*texts: str | None) -> str:
    """What a search looks through. Labels are looked up by themselves, since the user can change them."""
    return " ".join(t or "" for t in texts).casefold()


def _same_picture(old, new: dict) -> bool:
    """The same file name with another date: is it a corrected date, or another picture?"""
    return (all(old[c] == new[c] for c in ("width", "height", "make", "model"))
            and abs(old["size"] - new["size"]) <= min(config.DATE_EDIT_BYTES, old["size"] * config.DATE_EDIT_SHARE))


MOVING = "n", "job", "picture", "kind", "goal", "other", "now", "disk", "inode", "size", "mtime", "waits"


def _found(rows: list, owner: Callable[[str], str | None]) -> dict[int, str]:
    """Where each of the files in `moving` is now. Those that are gone, or cannot be reached, are left out.
    owner: which picture the library has at a path."""
    stats: dict[str, os.stat_result | None] = {}

    def stat(path: str) -> os.stat_result | None:
        if path not in stats:
            try:
                stats[path] = os.stat(path)
            except OSError:
                stats[path] = None
        return stats[path]
    alike: dict[tuple, int] = {}
    for r in rows:
        alike[r["size"], r["mtime"]] = alike.get((r["size"], r["mtime"]), 0) + 1
    ours = {None, *(r["picture"] for r in rows)}
    same = lambda r, s: (s.st_size, s.st_mtime_ns) == (r["size"], r["mtime"])
    number = lambda r, s: bool(s.st_ino) and str(s.st_ino) == r["inode"]
    at: dict[int, str] = {}
    taken: set[str] = set()
    for fits in (lambda r, s, _p: same(r, s) and number(r, s),
                 lambda r, s, p: same(r, s) and rename.plain(p) != p,
                 lambda _r, _s, p: rename.plain(p) != p,        # a name only this file can have
                 # On memory cards the number changes with the name. But a file the library knows as another picture is that one.
                 lambda r, s, p: same(r, s) and alike[r["size"], r["mtime"]] == 1 and owner(p) in ours,
                 lambda r, s, _p: number(r, s)):                # changed by some program meanwhile
        for r in rows:
            if r["n"] in at:
                continue
            for path in dict.fromkeys(p for name in (r["goal"], r["other"], r["now"]) for p in (name, rename.aside(rename.plain(name)))):
                key = os.path.normcase(path)
                if key not in taken and (s := stat(path)) and fits(r, s, path):
                    at[r["n"]] = path
                    taken.add(key)
                    break
    return at


def _away(r) -> bool:
    """The folder of this file cannot be reached now, or another disk is where its own was."""
    try:
        return str(os.stat(os.path.dirname(r["goal"])).st_dev) != r["disk"]
    except OSError:
        return True


def _born(path: Path, was: os.stat_result) -> None:
    """The date the file was made, which Windows shows. No harm if it does not work."""
    ticks = was.st_birthtime_ns // 100 + 116444736000000000      # since 1601
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CreateFileW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
    kernel.SetFileTime.argtypes = (ctypes.c_void_p,) * 4
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.CreateFileW(str(path), 0x100, 7, None, 3, 0, None)      # only its dates, and only if it is there
    if handle != ctypes.c_void_p(-1).value:
        kernel.SetFileTime(handle, ctypes.byref(ctypes.c_uint64(ticks)), None, None)
        kernel.CloseHandle(handle)


def cut_off(path: str) -> str | None:
    """The topmost folder above this file that cannot be reached, as when a disk is not connected. None: they all can."""
    folder = os.path.dirname(path)
    if os.path.isdir(folder):
        return None
    while (above := os.path.dirname(folder)) != folder and not os.path.isdir(above):
        folder = above
    return folder


def _missing(path: str) -> bool:
    """Known to be gone. A disk that is not connected, or a folder we may not look in, says nothing."""
    try:
        return os.path.basename(path).casefold() not in (n.casefold() for n in os.listdir(os.path.dirname(path)))
    except OSError:
        return False


def _below(path: str, top: str) -> bool:
    path, top = os.path.normcase(path), os.path.normcase(top)
    return path == top or path.startswith(top.rstrip("\\") + "\\")


def _ratio(r) -> float:
    return r["width"] / r["height"] if r["width"] and r["height"] else 1.5 if r["image"] else 16 / 9


def _version(r) -> str:
    """Changes when the file does, so that an old thumbnail is not shown."""
    return f"{r['size']}-{r['mtime']}"


def _sure(lines: list, sure: float, film: float) -> list:
    """A single sign is seldom writing."""
    return [line for line in lines if line[1] >= (film if len(line) > 2 else sure) and sum(c.isalnum() for c in line[0]) > 1]
