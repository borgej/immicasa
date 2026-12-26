"""Faces and persons in the library on this PC. Qt-free, and without numpy: what is alike is worked out in another process
(core/recognise.py), and written down here.

A face stays the same row when its picture is looked at again, so that what the user has said about it is kept.
"""

from __future__ import annotations

import base64
import json
import uuid
from array import array
from operator import mul

from core.config import FACE_OVERLAP, FACE_SAME
from core.people import key, tidy

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', hidden INTEGER DEFAULT 0, immich TEXT, print BLOB, face BLOB);
CREATE TABLE IF NOT EXISTS faces (
  id INTEGER PRIMARY KEY, file TEXT, x0 REAL, y0 REAL, x1 REAL, y1 REAL, sure REAL, print BLOB, person TEXT,
  said INTEGER DEFAULT 0, gone INTEGER DEFAULT 0, sorted INTEGER DEFAULT 0, at INTEGER);
CREATE INDEX IF NOT EXISTS faces_of_file ON faces (file);
CREATE INDEX IF NOT EXISTS faces_of_person ON faces (person);
CREATE TABLE IF NOT EXISTS joined (was TEXT PRIMARY KEY, person TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS looked (file TEXT PRIMARY KEY, size INTEGER, mtime REAL) WITHOUT ROWID;
"""
# persons. immich: the same person there; print: the face from there, so that they are known before the first picture is named.
# face: the picture of them there, for as long as they are in no picture here.
# faces. A place in fractions of the picture as it is shown. print: 512 numbers, or empty for a frame without a face in it.
# at: where in a video, in ms.
# said: the user has said who it is; gone: the user has taken it off the picture, and it must not come back.
# sorted: it has been compared with the others. Without a person after that, it is a stranger so far.
# joined: persons who turned out to be another one, by the id they had here or in Immich.
# looked: the pictures that have been searched for faces, as they were then.
# Faces that must not be lost with the file: the user has said something about them, or about the person
KEPT = "(said OR gone OR person IN (SELECT id FROM persons WHERE name != '' OR hidden))"
FIELDS = "x0", "y0", "x1", "y1", "sure", "print", "person", "said", "gone", "at"
SCALE = 10000                                   # places are told as whole numbers of this, the way Immich does with pixels


class Faces:
    """Part of `Catalog`, with the same questions and answers as `ImmichClient` where Immich has them."""

    # ---- what is shown
    def people(self, hidden: bool = False) -> list[dict]:
        """Those who are in a picture, most pictures first. Without a name: faces that belong together."""
        rows = self.db.execute(
            "SELECT p.id, p.name, p.hidden, COUNT(DISTINCT f.file) n FROM persons p JOIN faces f ON f.person = p.id AND NOT f.gone "
            "WHERE ? OR NOT p.hidden GROUP BY p.id ORDER BY n DESC, p.name, p.id", (hidden,))
        return [{"id": r["id"], "name": r["name"], "isHidden": bool(r["hidden"]), "count": r["n"]} for r in rows]

    def everyone(self) -> list[dict]:
        """Every name the library knows, also those who are not in a picture yet."""
        return [{"id": r["id"], "name": r["name"], "isHidden": bool(r["hidden"]), "immich": bool(r["immich"])}
                for r in self.db.execute("SELECT * FROM persons WHERE name != ''")]

    def person_count(self, person_id: str) -> int:
        return self.db.execute("SELECT COUNT(DISTINCT file) FROM faces WHERE person = ? AND NOT gone", (person_id,)).fetchone()[0]

    def person_thumbnail(self, person_id: str) -> bytes:
        r = self.db.execute("SELECT file, x0, y0, x1, y1, at FROM faces WHERE person = ? AND NOT gone "
                            "ORDER BY at IS NOT NULL, (x1 - x0) * (y1 - y0) * COALESCE(sure, .5) DESC, id LIMIT 1", (person_id,)).fetchone()
        return self._settled(lambda: self._draw(self.path(r["file"]), tuple(r)[1:])) if r else self._face_from_immich(person_id)

    def _face_from_immich(self, person_id: str) -> bytes:
        r = self.db.execute("SELECT face FROM persons WHERE id = ?", (person_id,)).fetchone()
        return r and r[0] or b""

    def faces(self, asset_id: str) -> list[dict]:
        """In a video only those who belong to somebody: a stranger who passes by has no picture to be shown with."""
        rows = self.db.execute("SELECT f.*, p.name, p.hidden FROM faces f LEFT JOIN persons p ON p.id = f.person "
                               "WHERE f.file = ? AND NOT f.gone AND (f.at IS NULL OR f.person IS NOT NULL) ORDER BY f.x0", (asset_id,))
        return [{"id": r["id"], "imageWidth": SCALE, "imageHeight": SCALE,
                 **{side: round(r[c] * SCALE) for side, c in zip(("boundingBoxX1", "boundingBoxY1", "boundingBoxX2", "boundingBoxY2"), FIELDS)},
                 "person": {"id": r["person"], "name": r["name"], "isHidden": bool(r["hidden"])} if r["person"] else None} for r in rows]

    # ---- what the user says
    def create_person(self, name: str) -> str:
        ident = uuid.uuid4().hex
        with self.write() as db:
            db.execute("INSERT INTO persons (id, name) VALUES (?, ?)", (ident, tidy(name)))
        return ident

    def name_person(self, person_id: str, name: str) -> None:
        """Everyone who is alike gets the name. If somebody has it already, they become one."""
        with self.write() as db:
            same = next((p["id"] for p in self.everyone() if key(p["name"]) == key(name) and p["id"] != person_id), None)
            if same and key(name):
                self.join(person_id, same)
            else:
                db.execute("UPDATE persons SET name = ? WHERE id = ?", (tidy(name), person_id))

    def join(self, person_id: str, other: str) -> None:
        """They are the same person: `other` stays."""
        if person_id == other:
            return
        with self.write() as db:
            if not db.execute("SELECT 1 FROM persons WHERE id = ?", (other,)).fetchone():
                return
            db.execute("UPDATE faces SET person = ? WHERE person = ?", (other, person_id))
            was = db.execute("SELECT * FROM persons WHERE id = ?", (person_id,)).fetchone()
            if was is None:
                return
            db.execute("UPDATE joined SET person = ? WHERE person = ?", (other, person_id))
            db.executemany("INSERT OR REPLACE INTO joined VALUES (?, ?)", [(i, other) for i in (person_id, was["immich"]) if i])
            db.execute("UPDATE persons SET immich = ?, print = ?, face = ? WHERE id = ? AND immich IS NULL", (was["immich"], was["print"], was["face"], other))
            db.execute("UPDATE persons SET hidden = 0 WHERE id = ? AND NOT ?", (other, was["hidden"]))      # they were to be seen
            db.execute("DELETE FROM persons WHERE id = ?", (person_id,))

    def _known_as(self, immich: str) -> str | None:
        r = self.db.execute("SELECT id FROM persons WHERE immich = ?1 UNION ALL SELECT person FROM joined WHERE was = ?1", (immich,)).fetchone()
        return r and r[0]

    def named_in_immich(self, immich: str, was: str, name: str) -> None:
        """The user gave them another name there. Here too, unless they are called something else here."""
        ident, names = self._known_as(immich), {p["id"]: key(p["name"]) for p in self.everyone()}
        if names.get(ident) == key(was) and not any(n == key(name) and i != ident for i, n in names.items()):      # nobody is joined unasked
            self.name_person(ident, name)

    def joined_in_immich(self, gone: str, stays: str, was: str, name: str) -> None:
        """was, name: what the two are called there. Whoever the user calls something else here is left alone."""
        a, b, names = self._known_as(gone), self._known_as(stays), {p["id"]: key(p["name"]) for p in self.everyone()}
        if a and b:
            if names.get(a) == key(was) and names.get(b) == key(name):
                self.join(a, b)
        elif a:
            with self.write() as db:
                db.execute("UPDATE persons SET immich = ? WHERE id = ? AND immich = ?", (stays, a, gone))

    def hide_persons(self, person_ids: list[str], hidden: bool = True) -> None:
        with self.write() as db:
            db.executemany("UPDATE persons SET hidden = ? WHERE id = ?", [(int(hidden), i) for i in person_ids])

    def add_face(self, asset_id: str, person_id: str, box: tuple[int, int, int, int], size: tuple[int, int], print_: bytes | None = None) -> None:
        """box: x, y, width, height on a picture of this size."""
        (x, y, w, h), (wide, high) = box, size
        place = [min(1.0, max(0.0, v)) for v in (x / wide, y / high, (x + w) / wide, (y + h) / high)]
        with self.write() as db:
            self._row(asset_id)                 # it may have left the library
            for r in db.execute("SELECT * FROM faces WHERE file = ?", (asset_id,)).fetchall():
                if _shared(place, r) > FACE_OVERLAP and (r["gone"] or not r["person"]):     # the app had seen it too
                    db.execute("UPDATE faces SET person = ?, said = 1, gone = 0 WHERE id = ?", (person_id, r["id"]))
                    return
            db.execute("INSERT INTO faces (file, x0, y0, x1, y1, print, person, said, sorted) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1)",
                       (asset_id, *place, print_, person_id))

    def move_face(self, face_id: int, person_id: str) -> None:
        with self.write() as db:
            db.execute("UPDATE faces SET person = ?, said = 1, gone = 0 WHERE id = ?", (person_id, face_id))
            self._no_empty(db)

    def remove_face(self, face_id: int) -> None:
        with self.write() as db:
            db.execute("UPDATE faces SET person = NULL, said = 0, gone = 1 WHERE id = ?", (face_id,))
            self._no_empty(db)

    @staticmethod
    def _no_empty(db) -> None:
        """Nobody has said anything about these, and nobody can see them."""
        db.execute("DELETE FROM persons WHERE name = '' AND NOT hidden "
                   "AND NOT EXISTS (SELECT 1 FROM faces WHERE person = persons.id)")

    # ---- the search for faces
    _TO_LOOK = ("FROM files LEFT JOIN looked ON looked.file = files.id WHERE whole "
                "AND (looked.file IS NULL OR looked.size != files.size OR looked.mtime != files.mtime)")

    def without_faces(self) -> list[tuple[str, int, float]]:
        """The files nobody has looked for faces in, as (id, size, time). The newest first, and videos last: they take longer."""
        return [tuple(r) for r in self.db.execute(f"SELECT id, files.size, files.mtime {self._TO_LOOK} ORDER BY image DESC, month DESC, id")]

    def face_facts(self) -> dict[str, int]:
        """left: pictures to look through; seen: those that have been; faces: found in them; loose: not compared with the others yet."""
        one = lambda q: self.db.execute(q).fetchone()[0]
        return {"left": one(f"SELECT COUNT(*) {self._TO_LOOK}"), "seen": one("SELECT COUNT(*) FROM looked"),
                "faces": one("SELECT COUNT(*) FROM faces WHERE NOT gone"),
                "loose": one("SELECT COUNT(*) FROM faces WHERE person IS NULL AND NOT gone AND NOT sorted AND print IS NOT NULL")}

    def set_faces(self, asset_id: str, size: int, mtime: float, found: list[tuple]) -> None:
        """found: (place, how sure, print) of all faces in the picture as it was then. In a video also where in it, in ms."""
        with self.write() as db:
            r = db.execute("SELECT size, mtime FROM files WHERE id = ?", (asset_id,)).fetchone()
            if r is None or tuple(r) != (size, mtime):
                return                          # another picture by now: it is looked at again
            old = {f["id"]: f for f in db.execute("SELECT * FROM faces WHERE file = ?", (asset_id,))}
            for place, sure, print_, *when in found:
                at = when[0] if when else None
                near = max(old.values(), key=lambda f: _match(place, print_, f, at), default=None)
                if near is not None and _match(place, print_, near, at) > 0:
                    del old[near["id"]]
                    db.execute("UPDATE faces SET x0 = ?, y0 = ?, x1 = ?, y1 = ?, sure = ?, print = ?, at = ? WHERE id = ?",
                               (*place, sure, print_, at, near["id"]))
                else:
                    db.execute("INSERT INTO faces (file, x0, y0, x1, y1, sure, print, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (asset_id, *place, sure, print_, at))
            # Those that are no longer to be seen. What the user has said stays.
            db.executemany("DELETE FROM faces WHERE id = ?", [(i,) for i, f in old.items() if not f["said"] and not f["gone"]])
            db.execute("INSERT OR REPLACE INTO looked VALUES (?, ?, ?)", (asset_id, size, mtime))
            if old:
                self._no_empty(db)

    def to_sort(self) -> tuple[list[tuple[int, bytes]], int, list[tuple[str, bytes]]]:
        """(faces without a person, how many of them are new, known faces as (person, print)). The new ones are first."""
        loose = [tuple(r) for r in self.db.execute(
            "SELECT id, print FROM faces WHERE person IS NULL AND NOT gone AND print IS NOT NULL ORDER BY sorted, id")]
        fresh = self.db.execute("SELECT COUNT(*) FROM faces WHERE person IS NULL AND NOT gone AND print IS NOT NULL AND NOT sorted").fetchone()[0]
        return loose, min(fresh, len(loose)), self.known_faces()

    def known_faces(self, person_id: str | None = None) -> list[tuple[str, bytes]]:
        which, values = ("AND person = ?", (person_id,)) if person_id else ("", ())
        rows = self.db.execute(f"SELECT person, print FROM faces WHERE person IS NOT NULL AND NOT gone AND print IS NOT NULL {which}", values).fetchall()
        rows += self.db.execute(f"SELECT id, print FROM persons WHERE print IS NOT NULL {'AND id = ?' if person_id else ''}", values).fetchall()
        return [tuple(r) for r in rows]

    def set_sorted(self, looked_at: list[int], belong: dict[int, str], groups: list[list[int]]) -> int:
        """belong: face -> person. groups: faces that are alike, and like nobody known. How many new persons there are."""
        made = 0
        with self.write() as db:
            free = {r[0] for r in db.execute("SELECT id FROM faces WHERE person IS NULL AND NOT gone")}     # the user may have been quicker
            there = {r[0] for r in db.execute("SELECT id FROM persons")}
            db.executemany("UPDATE faces SET person = ? WHERE id = ?", [(p, f) for f, p in belong.items() if f in free and p in there])
            for group in groups:
                group = [f for f in group if f in free]
                if len(group) > 1:
                    ident = uuid.uuid4().hex
                    db.execute("INSERT INTO persons (id) VALUES (?)", (ident,))
                    db.executemany("UPDATE faces SET person = ? WHERE id = ?", [(ident, f) for f in group])
                    made += 1
            db.executemany("UPDATE faces SET sorted = 1 WHERE id = ?", [(f,) for f in looked_at])
            self._no_empty(db)
        return made

    def meet(self, others: list[tuple]) -> None:
        """Persons in Immich, as (id there, name, print, and the picture of them if it was fetched). A name that is here already is the same person."""
        with self.write() as db:
            here = dict(tuple(r) for r in db.execute("SELECT was, person FROM joined"))
            here |= {r["immich"]: r["id"] for r in db.execute("SELECT id, immich FROM persons WHERE immich IS NOT NULL")}
            names = {key(p["name"]): p["id"] for p in self.everyone()}
            for immich, name, print_, *picture in others:
                if not key(name):
                    continue
                ident = here.get(immich) or names.get(key(name))
                if ident is None:
                    ident = names[key(name)] = uuid.uuid4().hex
                    db.execute("INSERT INTO persons (id, name) VALUES (?, ?)", (ident, tidy(name)))
                db.execute("UPDATE persons SET immich = ?1, print = COALESCE(?2, print), face = COALESCE(?4, face) WHERE id = ?3 AND COALESCE(immich, ?1) = ?1",
                           (immich, print_, ident, picture[0] if picture else None))

    def join_strangers(self, same: dict[str, str]) -> bool:
        """Those without a name who turned out to be somebody: person -> person. Unless the user has named or hidden them meanwhile."""
        joined = False
        with self.write() as db:
            for stranger, person in same.items():
                if db.execute("SELECT 1 FROM persons WHERE id = ? AND name = '' AND NOT hidden", (stranger,)).fetchone():
                    hidden = db.execute("SELECT hidden FROM persons WHERE id = ?", (person,)).fetchone()
                    self.join(stranger, person)
                    joined = joined or hidden is not None
                    if hidden and hidden[0]:                    # only the user shows them again
                        db.execute("UPDATE persons SET hidden = 1 WHERE id = ?", (person,))
        return joined

    def strangers(self) -> list[tuple[str, bytes]]:
        """The faces of those who are gathered, but have no name, as (person, print)."""
        return [tuple(r) for r in self.db.execute("SELECT f.person, f.print FROM faces f JOIN persons p ON p.id = f.person "
                                                  "WHERE p.name = '' AND NOT p.hidden AND NOT f.gone AND f.print IS NOT NULL")]

    def met(self) -> set[str]:
        """The persons in Immich whose face is known here."""
        return {r[0] for r in self.db.execute("SELECT immich FROM persons WHERE immich IS NOT NULL AND print IS NOT NULL "
                                             "UNION SELECT was FROM joined")}

    def pictured(self) -> set[str]:
        """The persons in Immich whose picture is kept here."""
        return {r[0] for r in self.db.execute("SELECT immich FROM persons WHERE immich IS NOT NULL AND face IS NOT NULL UNION "
                                             "SELECT was FROM joined WHERE was NOT IN (SELECT immich FROM persons WHERE immich IS NOT NULL AND face IS NULL)")}

    def forget_faces(self) -> None:
        """All that was found by itself. What the user has said stays: the names, and who they put them on."""
        with self.write() as db:
            db.execute("DELETE FROM faces WHERE NOT said")
            db.execute("DELETE FROM looked")
            self._no_empty(db)

    # ---- files that come and go
    @staticmethod
    def _faces_aside(db, file: str) -> str:
        """What the user has said about the faces in a file that leaves the library, as text."""
        rows = db.execute(f"SELECT {', '.join(FIELDS)} FROM faces WHERE file = ? AND {KEPT}", (file,)).fetchall()
        return json.dumps([[base64.b64encode(v).decode() if isinstance(v, bytes) else v for v in r] for r in rows])

    @staticmethod
    def _faces_back(db, file: str, kept: str) -> None:
        for row in json.loads(kept or "[]"):
            *rest, print_, person, said, gone, at = [*row, None][:len(FIELDS)]      # without the last one before 0.17
            db.execute(f"INSERT INTO faces (file, {', '.join(FIELDS)}, sorted) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, "
                       "(SELECT id FROM persons WHERE id = COALESCE((SELECT person FROM joined WHERE was = ?8), ?8)), ?9, ?10, ?11, 1)",
                       (file, *rest, print_ and base64.b64decode(print_), person, said, gone, at))

    @staticmethod
    def _faces_leave(db, ids: list[tuple[str]]) -> None:
        db.executemany("DELETE FROM faces WHERE file = ?", ids)
        db.executemany("DELETE FROM looked WHERE file = ?", ids)

    def _faces_named(self, word: str) -> tuple[str, list[str]]:
        """SQL for pictures of someone with this in the name."""
        who = [p["id"] for p in self.everyone() if word in key(p["name"])]
        return f"id IN (SELECT file FROM faces WHERE NOT gone AND person IN ({', '.join('?' * len(who))}))", who


def _shared(place, face) -> float:
    """How much of the two frames is the same: 1 for all."""
    a, b = place, [face[c] for c in FIELDS[:4]]
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if wide <= 0 or high <= 0:
        return 0
    return wide * high / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - wide * high)


def likeness(a: bytes, b: bytes) -> float:
    return sum(map(mul, array("f", a), array("f", b)))


def _match(place, print_: bytes, face, at: int | None = None) -> float:
    """Above 0 when this is the face that was here before. The picture may have been turned or cut since: then only the print tells."""
    alike = likeness(print_, face["print"]) if print_ and face["print"] else None
    if alike is not None and alike >= FACE_SAME:
        return 1 + alike
    if at is not None:                          # another moment, so the place says nothing
        return 0
    shared = _shared(place, face)
    return shared if shared > FACE_OVERLAP and (alike is None or not face["said"]) else 0
