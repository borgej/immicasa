"""The persons and the faces in one file, to be kept apart from the app and read again by a new library. Qt-free.

Packed JSON, one thing on each line: first what it is, then the persons, those who were joined, and the pictures with their faces.
Pictures are known again by size, time and path or name. For those that are not here yet, what is known waits in `lost`.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import gzip
import json
import os
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core.catalog import proof, same_picture
from core.faces import FIELDS, KEPT, PRINTED_FIRST
from core.language import tr
from core.people import key, tidy
from core.rename import plain

KIND, VERSION, ENDING = "ImmiCasa people", 1, ".immicasa-people"
PRINT = FIELDS.index("print")
PERSON, SAID, GONE = (FIELDS.index(n) for n in ("person", "said", "gone"))
NUMBERS = 512                                   # in a print


class NotOurs(ValueError):
    """Not a file made here, or one that is damaged."""


@dataclass
class People:
    model: str = ""
    made: str = ""
    persons: list[tuple] = field(default_factory=list)       # id, name, hidden, immich, print, face
    joined: list[tuple[str, str]] = field(default_factory=list)
    files: list[tuple] = field(default_factory=list)         # path, name, size, mtime, looked, proof, faces

    @property
    def named(self) -> int:
        return sum(1 for p in self.persons if p[1])

    @property
    def hidden(self) -> int:
        return sum(1 for p in self.persons if p[2])


@dataclass
class Read:
    persons: int = 0
    placed: int = 0                             # pictures that got what is known about them
    waiting: int = 0                            # pictures that are not in the library yet


def _text(b: bytes | None) -> str | None:
    return None if b is None else base64.b64encode(b).decode()


def _short(print_: bytes | None) -> str | None:
    """A print in half the room. It is just as alike the others."""
    return _text(print_) if not print_ else _text(struct.pack(f"<{NUMBERS}e", *struct.unpack(f"<{NUMBERS}f", print_)))


def _long(text: str | None) -> bytes | None:
    data = None if text is None else base64.b64decode(text, validate=True)
    return struct.pack(f"<{NUMBERS}f", *struct.unpack(f"<{NUMBERS}e", data)) if data else data         # empty: a frame without a face in it


def _model(db) -> str | None:
    """The one that made the prints here. None: there are none."""
    if r := db.execute("SELECT model FROM printed").fetchone():
        return r[0]
    return PRINTED_FIRST if db.execute("SELECT 1 FROM faces WHERE print IS NOT NULL").fetchone() else None


def save(catalog, path: Path, stopped: Callable[[], bool] = lambda: False) -> People:
    """Writes everything that is known. The file is there when all of it is."""
    db, out = catalog.db, People(made=datetime.now().isoformat(timespec="seconds"))
    db.execute("BEGIN")                         # all of it as it was at one moment
    try:
        return _save(db, out, path, stopped)
    finally:
        db.execute("COMMIT")


def _save(db, out: People, path: Path, stopped) -> People:
    out.persons = [tuple(r) for r in db.execute("SELECT id, name, hidden, immich, print, face FROM persons WHERE name != '' OR hidden")]
    out.joined = [tuple(r) for r in db.execute("SELECT was, person FROM joined")]
    out.model = _model(db) or PRINTED_FIRST
    known, joined = {p[0] for p in out.persons}, dict(out.joined)

    def packed(row) -> list:
        row = list(row)
        who = joined.get(row[PERSON], row[PERSON])      # they may have been joined after the file left the library
        row[PRINT], row[PERSON] = _short(row[PRINT]), who if who in known else None       # those without a name are gathered anew
        return row
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        with gzip.open(part, "wt", encoding="utf-8", compresslevel=3, newline="\n") as f:
            say = lambda what: f.write(json.dumps(what) + "\n")
            say({"kind": KIND, "version": VERSION, "model": out.model, "made": out.made, "persons": len(out.persons), "joined": len(out.joined)})
            for ident, name, hidden, immich, print_, face in out.persons:
                say([ident, name, hidden, immich, _short(print_), _text(face)])
            for row in out.joined:
                say(row)
            files = db.execute("SELECT f.id, path, name, f.size, f.mtime, width, height, shot, l.size IS f.size AND l.mtime IS f.mtime AS looked FROM files f LEFT JOIN looked l ON l.file = f.id "
                               "WHERE l.file IS NOT NULL OR f.id IN (SELECT file FROM faces)").fetchall()
            for r in files:
                if stopped():
                    raise InterruptedError
                rows = db.execute(f"SELECT {', '.join(FIELDS)} FROM faces WHERE file = ?", (r["id"],)).fetchall()
                say([plain(r["path"]), plain(r["name"]), r["size"], r["mtime"], int(r["looked"]), proof(r), [packed(x) for x in rows]])
            for r in db.execute("SELECT path, name, size, mtime, looked, proof, faces FROM lost WHERE faces NOT IN ('', '[]') OR looked").fetchall():
                rows = [[*x, None, None, None][:len(FIELDS)] for x in json.loads(r["faces"] or "[]")]
                for x in rows:
                    x[PRINT] = None if x[PRINT] is None else base64.b64decode(x[PRINT])
                say([r["path"], r["name"], r["size"], r["mtime"], int(r["looked"] or 0), r["proof"], [packed(x) for x in rows]])
            say(["end"])                        # or somebody cut it short
        os.replace(part, path)
    finally:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
    return out


def _face(row: list) -> list:
    """Checked, since anything can be in a file."""
    if len(row) != len(FIELDS) or not all(isinstance(v, (int, float)) for v in row[:4]) or not all(
            v is None or isinstance(v, t) for v, t in zip(row[4:], ((int, float), str, str, int, int, int, str, int), strict=True)):
        raise NotOurs
    _long(row[PRINT])
    return row


def load(path: Path) -> People:
    """Reads and checks the file. Nothing is changed."""
    out = People()
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            head = json.loads(f.readline())
            if head["kind"] != KIND:
                raise NotOurs
            if head["version"] > VERSION:
                raise ValueError(tr("Filen er laget av en nyere versjon av ImmiCasa. Oppdater appen først."))
            out.model, out.made = str(head["model"]), datetime.fromisoformat(head["made"]).isoformat()
            for _ in range(head["persons"]):
                ident, name, hidden, immich, print_, face = json.loads(f.readline())
                if not (isinstance(ident, str) and isinstance(name, str) and isinstance(immich, str | None)):
                    raise NotOurs
                out.persons.append((ident, name, int(bool(hidden)), immich, _long(print_), face and base64.b64decode(face)))
            for _ in range(head["joined"]):
                was, person = json.loads(f.readline())
                out.joined.append((str(was), str(person)))
            for line in f:
                row = json.loads(line)
                if row == ["end"]:
                    return out
                where, name, size, mtime, looked, told, faces = row
                if not (isinstance(where, str) and isinstance(name, str) and isinstance(size, int) and isinstance(mtime, (int, float))
                        and isinstance(told, str | None)):
                    raise NotOurs
                out.files.append((where, name, size, mtime, int(bool(looked)), told, [_face(x) for x in faces]))
    except NotOurs:
        pass
    except (EOFError, KeyError, TypeError, gzip.BadGzipFile, UnicodeError, json.JSONDecodeError, binascii.Error, struct.error, zlib.error, RecursionError):
        pass
    except ValueError as exc:
        if exc.args and "ImmiCasa" in str(exc.args[0]):
            raise
    except OSError:
        raise
    raise NotOurs(tr("Dette er ikke en fil med personer fra ImmiCasa, eller den er skadet."))


def _persons(db, people: People, prints: bool) -> dict[str, str]:
    """Puts them in the library. The id in the file -> the one here. What a person is called here already, stays."""
    here = {r["id"]: r for r in db.execute("SELECT * FROM persons")}
    joined = dict(tuple(r) for r in db.execute("SELECT was, person FROM joined"))
    names = {key(r["name"]): i for i, r in here.items() if key(r["name"])}
    immich = {r["immich"]: i for i, r in here.items() if r["immich"]}
    became = {}
    for ident, name, hidden, there, print_, face in people.persons:
        same = ident if ident in here else joined.get(ident)
        if same not in here:
            same = names.get(key(name)) or immich.get(there)
            if same and hidden:                 # unless the user has made or named them here: then they are to be seen
                db.execute("UPDATE persons SET hidden = 1 WHERE id = ?1 AND immich IS NOT NULL AND NOT EXISTS (SELECT 1 FROM faces WHERE person = ?1 AND said)", (same,))
        if same is None:
            same = ident
            db.execute("INSERT INTO persons (id, name, hidden) VALUES (?, ?, ?)", (ident, tidy(name), hidden))
        elif not here[same]["name"] and key(name) and key(name) not in names:
            db.execute("UPDATE persons SET name = ?, hidden = ? WHERE id = ?", (tidy(name), hidden, same))
        here[same] = db.execute("SELECT * FROM persons WHERE id = ?", (same,)).fetchone()
        if key(name):
            names.setdefault(key(name), same)
        if there and immich.get(there, same) == same:
            db.execute("UPDATE persons SET immich = ?1, print = COALESCE(print, ?2), face = COALESCE(face, ?3) WHERE id = ?4 AND COALESCE(immich, ?1) = ?1",
                       (there, print_ if prints else None, face, same))
            immich[there] = same
        became[ident] = same
        if same != ident:
            db.execute("INSERT OR REPLACE INTO joined VALUES (?, ?)", (ident, same))
    db.executemany("INSERT OR IGNORE INTO joined VALUES (?, ?)", [(was, became[p]) for was, p in people.joined if p in became and was not in here])
    return became


def put(catalog, people: People) -> Read:
    """Into the library, all of it or nothing. What the user has said about a face here goes before what the file says."""
    out = Read(persons=len(people.persons))
    with catalog._moving, catalog.write() as db:
        model = _model(db)
        if model is None:
            db.execute("DELETE FROM printed")
            db.execute("INSERT INTO printed VALUES (?, 1)", (people.model,))
        prints = model in (None, people.model)
        if not prints:                          # they cannot be compared: the faces of the persons are read again
            db.execute("DELETE FROM printed")
            db.execute("INSERT INTO printed VALUES (?, 0)", (model,))
        became = _persons(db, people, prints)
        sizes: dict[int, list] = {}
        paths = {}
        for r in db.execute("SELECT id, path, name, size, mtime, width, height, shot FROM files"):
            r = r["id"], os.path.normcase(plain(r["path"])), plain(r["name"]).casefold(), r["size"], r["mtime"], r
            sizes.setdefault(r[3], []).append(r)
            paths[r[1]] = r
        taken = set()
        waits = {(r["path"], r["size"], r["mtime"]): r["rowid"] for r in db.execute("SELECT rowid, path, size, mtime FROM lost WHERE looked IS NOT NULL")}      # read once before
        for where, name, size, mtime, looked, told, faces in sorted(people.files, key=lambda f: os.path.normcase(f[0]) not in paths):       # a copy may lie in another folder
            rows = []
            for x in faces:
                x = list(x)
                x[PERSON] = became.get(x[PERSON])
                if not prints:
                    x[PRINT] = None
                    if not (x[PERSON] or x[SAID] or x[GONE]):
                        continue
                else:
                    x[PRINT] = _text(_long(x[PRINT]))
                rows.append(x)
            looked, place = int(looked and prints), os.path.normcase(where)
            alike = [r for r in sizes.get(size, ()) if abs(r[4] - mtime) <= 2 and r[0] not in taken]       # some disks round the time
            to = next((r for r in alike if r[1] == place), None) or next((r for r in alike if r[2] == name.casefold()), None)
            same = to is not None
            if to is None and (there := paths.get(place)) and same_picture(told, size, there[5]):
                to = there                      # it has got a caption or something else since
            if to is not None and to[0] not in taken:
                taken.add(to[0])
                catalog._faces_back(db, to[0], json.dumps(rows))
                if looked and same:
                    db.execute("INSERT OR IGNORE INTO looked (file, size, mtime) VALUES (?, ?, ?)", (to[0], to[3], to[4]))
                out.placed += 1
            elif rows or looked:
                db.execute("DELETE FROM lost WHERE rowid = ?", (waits.get((where, size, mtime)),))
                db.execute("INSERT INTO lost (path, name, size, mtime, albums, just_now, faces, looked, proof) VALUES (?, ?, ?, ?, '[]', 0, ?, ?, ?)",
                           (where, name, size, mtime, json.dumps(rows), looked, told))
                out.waiting += 1
        catalog._no_empty(db)
    return out
