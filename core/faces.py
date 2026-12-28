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

from core.config import FACE_OVERLAP, FACE_SAME, FACE_SURELY
from core.language import tr
from core.people import key, tidy
from core.wanted import fits

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', hidden INTEGER DEFAULT 0, immich TEXT, print BLOB, face BLOB);
CREATE TABLE IF NOT EXISTS faces (
  id INTEGER PRIMARY KEY, file TEXT, x0 REAL, y0 REAL, x1 REAL, y1 REAL, sure REAL, print BLOB, person TEXT,
  said INTEGER DEFAULT 0, gone INTEGER DEFAULT 0, sorted INTEGER DEFAULT 0, at INTEGER, home TEXT, cover INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS faces_of_file ON faces (file);
CREATE INDEX IF NOT EXISTS faces_of_person ON faces (person);
CREATE TABLE IF NOT EXISTS moved (file TEXT PRIMARY KEY, how TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS joined (was TEXT PRIMARY KEY, person TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS looked (file TEXT PRIMARY KEY, size INTEGER, mtime REAL, closely INTEGER DEFAULT 0) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS printed (model TEXT PRIMARY KEY, done INTEGER) WITHOUT ROWID;
"""
# persons. immich: the same person there; print: the face from there, so that they are known before the first picture is named.
# face: the picture of them there, for as long as they are in no picture here.
# faces. A place in fractions of the picture as it is shown. print: 512 numbers, or empty for a frame without a face in it.
# at: where in a video, in ms.
# said: the user has said who it is; gone: the user has taken it off the picture, and it must not come back.
# moved: how places in the original became places in the file it was saved as, x = ax + by + c and y = dx + ey + f.
# gone = 2: it was cropped away. home: where it was before the picture was saved over, for when the original is brought back.
# sorted: it has been compared with the others. Without a person after that, it is a stranger so far.
# printed: one row, the model that has made the prints. Those from another one cannot be compared with them. done: the faces of
# persons have got new ones.
# joined: persons who turned out to be another one, by the id they had here or in Immich.
# cover: the user wants the person shown with this one.
# looked: the pictures that have been searched for faces, as they were then. closely: no longer used. mtime -1: it is to be done again.
# Faces that must not be lost with the file: the user has said something about them, or about the person
KEPT = "(said OR gone OR person IN (SELECT id FROM persons WHERE name != '' OR hidden))"
FIELDS = "x0", "y0", "x1", "y1", "sure", "print", "person", "said", "gone", "at", "home", "cover"
PRINTED_FIRST = "buffalo_l"                     # the model before there was a choice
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

    def kind_counts(self, person_ids: list[str], kind: str) -> dict[str, int]:
        found = dict(self.db.execute("SELECT person, COUNT(DISTINCT file) FROM faces JOIN files ON files.id = file "
                                     "WHERE person IS NOT NULL AND NOT gone AND image = ? GROUP BY person", (kind == "image",)).fetchall())
        return {i: found.get(i, 0) for i in person_ids}

    def person_thumbnail(self, person_id: str) -> bytes:
        r = self.db.execute("SELECT file, x0, y0, x1, y1, at FROM faces WHERE person = ? AND NOT gone "
                            "ORDER BY NOT cover, at IS NOT NULL, (x1 - x0) * (y1 - y0) * COALESCE(sure, .5) DESC, id LIMIT 1", (person_id,)).fetchone()
        return self._settled(lambda: self._draw(self.path(r["file"]), tuple(r)[1:])) if r else self._face_from_immich(person_id)

    def _face_from_immich(self, person_id: str) -> bytes:
        r = self.db.execute("SELECT face FROM persons WHERE id = ?", (person_id,)).fetchone()
        return r and r[0] or b""

    def faces(self, asset_id: str) -> list[dict]:
        """In a video only those who belong to somebody: a stranger who passes by has no picture to be shown with."""
        rows = self.db.execute("SELECT f.*, p.name, p.hidden FROM faces f LEFT JOIN persons p ON p.id = f.person "
                               "WHERE f.file = ? AND NOT f.gone AND (f.at IS NULL OR f.person IS NOT NULL) ORDER BY f.x0", (asset_id,)).fetchall()
        best: dict[str, tuple] = {}               # in a video each person is there once, however many times they were found
        for r in rows:
            if r["at"] is not None:
                worth = r["cover"] or 0, r["said"] or 0, (r["x1"] - r["x0"]) * (r["y1"] - r["y0"]) * (r["sure"] or .5)
                if r["person"] not in best or worth > best[r["person"]][0]:
                    best[r["person"]] = worth, r["id"]
        rows = [r for r in rows if r["at"] is None or best[r["person"]][1] == r["id"]]
        return [{"id": r["id"], "imageWidth": SCALE, "imageHeight": SCALE,
                 **{side: round(r[c] * SCALE) for side, c in zip(("boundingBoxX1", "boundingBoxY1", "boundingBoxX2", "boundingBoxY2"), FIELDS)},
                 "person": {"id": r["person"], "name": r["name"], "isHidden": bool(r["hidden"])} if r["person"] else None} for r in rows]

    # ---- what the user says
    def set_cover(self, person_id: str, face_id: int) -> None:
        """The person is shown with this face, for as long as it is theirs."""
        with self.write() as db:
            db.execute("UPDATE faces SET cover = 0 WHERE person = ?", (person_id,))
            db.execute("UPDATE faces SET cover = 1, said = 1 WHERE id = ? AND person = ?", (face_id, person_id))

    def show_with(self, person_id: str, asset_id: str) -> None:
        """The person is shown with the face in this picture."""
        face = self.db.execute("SELECT id FROM faces WHERE person = ? AND file = ? AND NOT gone ORDER BY sure DESC, id LIMIT 1",
                               (person_id, asset_id)).fetchone()
        if face is None:
            raise ValueError(tr("Personen er ikke lenger med på dette bildet."))
        self.set_cover(person_id, face[0])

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
            if db.execute("SELECT 1 FROM faces WHERE person = ? AND cover", (other,)).fetchone():
                db.execute("UPDATE faces SET cover = 0 WHERE person = ?", (person_id,))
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

    def add_face(self, asset_id: str, person_id: str, box: tuple[int, int, int, int], size: tuple[int, int], print_: bytes | None = None,
                 at: int | None = None) -> None:
        """box: x, y, width, height on a picture of this size. at: where in a video, in ms."""
        (x, y, w, h), (wide, high) = box, size
        place = [min(1.0, max(0.0, v)) for v in (x / wide, y / high, (x + w) / wide, (y + h) / high)]
        with self.write() as db:
            self._row(asset_id)                 # it may have left the library
            for r in db.execute("SELECT * FROM faces WHERE file = ?", (asset_id,)).fetchall():
                if (_shared(place, r) > FACE_OVERLAP if at is None else _match(place, print_, r, at) > 0) and (r["gone"] or not r["person"]):     # the app had seen it too
                    db.execute("UPDATE faces SET person = ?, said = 1, gone = 0 WHERE id = ?", (person_id, r["id"]))
                    return
            db.execute("INSERT INTO faces (file, x0, y0, x1, y1, print, person, at, said, sorted) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)",
                       (asset_id, *place, print_, person_id, at))

    def move_face(self, face_id: int, person_id: str) -> None:
        with self.write() as db:
            db.execute("UPDATE faces SET cover = cover AND person IS ?1, person = ?1, said = 1, gone = 0 WHERE id = ?2 OR at IS NOT NULL AND "
                       "(file, person) = (SELECT file, person FROM faces WHERE id = ?2)", (person_id, face_id))
            self._no_empty(db)

    def remove_face(self, face_id: int) -> None:
        """In a video, where each person is shown once, all of that person."""
        with self.write() as db:
            db.execute("UPDATE faces SET person = NULL, said = 0, gone = 1, cover = 0 WHERE id = ?1 OR at IS NOT NULL AND "
                       "(file, person) = (SELECT file, person FROM faces WHERE id = ?1)", (face_id,))
            self._no_empty(db)

    @staticmethod
    def _no_empty(db) -> None:
        """Nobody has said anything about these, and nobody can see them."""
        db.execute("DELETE FROM persons WHERE name = '' AND NOT hidden "
                   "AND NOT EXISTS (SELECT 1 FROM faces WHERE person = persons.id)")

    # ---- once in each video
    _AGAIN = ("SELECT id, file FROM (SELECT id, file, ROW_NUMBER() OVER (PARTITION BY file, person ORDER BY COALESCE(cover, 0) DESC, COALESCE(said, 0) DESC, "
              "(x1 - x0) * (y1 - y0) * COALESCE(sure, .5) DESC, id) AS n FROM faces WHERE at IS NOT NULL AND person IS NOT NULL AND NOT gone) WHERE n > 1")

    def repeated(self) -> tuple[int, int]:
        """Faces of somebody who is in the same video already, and how many videos that is."""
        return tuple(self.db.execute(f"SELECT COUNT(*), COUNT(DISTINCT file) FROM ({self._AGAIN})").fetchone())

    def once_in_videos(self) -> int:
        """Keep one face of each person in each video: the one the user chose, or the clearest. How many went."""
        with self.write() as db:
            return db.execute(f"DELETE FROM faces WHERE id IN (SELECT id FROM ({self._AGAIN}))").rowcount

    # ---- the search for faces
    _TO_LOOK = ("FROM files LEFT JOIN looked ON looked.file = files.id WHERE whole "
                "AND (looked.file IS NULL OR looked.size != files.size OR looked.mtime != files.mtime)")

    def without_faces(self) -> list[tuple[str, int, float]]:
        """The files nobody has looked for faces in, as (id, size, time). The newest first, and videos last: they take longer."""
        return [tuple(r) for r in self.db.execute(f"SELECT id, files.size, files.mtime {self._TO_LOOK} ORDER BY image DESC, month DESC, id")]

    def face_facts(self) -> dict[str, int]:
        """left: pictures to look through; seen: those that have been; faces: found in them; loose: not compared with the others yet."""
        one = lambda q: self.db.execute(q).fetchone()[0]
        return {"left": one(f"SELECT COUNT(*) {self._TO_LOOK}"), "seen": one("SELECT COUNT(*) FROM looked WHERE mtime >= 0"),
                "faces": one("SELECT COUNT(*) FROM faces WHERE NOT gone"),
                "loose": one("SELECT COUNT(*) FROM faces WHERE person IS NULL AND NOT gone AND NOT sorted AND print IS NOT NULL")}

    def set_faces(self, asset_id: str, size: int, mtime: float, found: list[tuple]) -> None:
        """found: (place, how sure, print) of all faces in the picture as it was then. In a video also where in it, in ms."""
        with self.write() as db:
            r = db.execute("SELECT size, mtime FROM files WHERE id = ?", (asset_id,)).fetchone()
            if r is None or tuple(r) != (size, mtime):
                return                          # another picture by now: it is looked at again
            old = {f["id"]: f for f in db.execute("SELECT * FROM faces WHERE file = ?", (asset_id,))}
            again = db.execute("SELECT 1 FROM looked WHERE file = ? AND size = ? AND mtime = -1", (asset_id, size)).fetchone()
            for place, sure, print_, *when in found:
                at = when[0] if when else None
                near = max(old.values(), key=lambda f: _match(place, print_, f, at), default=None)
                if near is not None and _match(place, print_, near, at) > 0:
                    del old[near["id"]]
                    if near["cover"] and at is not None:
                        db.execute("UPDATE faces SET print = COALESCE(print, ?) WHERE id = ?", (print_, near["id"]))
                        continue                # the moment the user chose
                    db.execute("UPDATE faces SET x0 = ?, y0 = ?, x1 = ?, y1 = ?, sure = ?, print = ?, at = ? WHERE id = ?",
                               (*place, sure, print_, at, near["id"]))
                else:
                    db.execute("INSERT INTO faces (file, x0, y0, x1, y1, sure, print, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (asset_id, *place, sure, print_, at))
            # Those that are no longer to be seen. What the user has said stays.
            # So do those with a person when a second search of the same video finds nobody at all: then it could not be read.
            db.executemany("DELETE FROM faces WHERE id = ?", [(i,) for i, f in old.items() if not f["said"] and not f["gone"]
                                                              and not (again and not found and f["person"])])
            db.execute("INSERT OR REPLACE INTO looked (file, size, mtime) VALUES (?, ?, ?)", (asset_id, size, mtime))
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

    def renew_faces(self) -> None:
        """With other settings. The faces stay until then, and what the user has said stays for good."""
        with self.write() as db:
            db.execute("UPDATE looked SET mtime = -1")

    def printed_by(self, model: str) -> bool:
        """The prints are to be from this model. True while the faces of the persons are waiting for new ones."""
        with self.write() as db:
            before = db.execute("SELECT model, done FROM printed").fetchone() or (PRINTED_FIRST, 1)
            if before[0] != model:
                db.execute("DELETE FROM printed")
                db.execute("INSERT INTO printed VALUES (?, 0)", (model,))
                db.execute("UPDATE faces SET print = NULL, sorted = CASE WHEN person IS NULL THEN 0 ELSE sorted END")
                db.execute("UPDATE persons SET print = NULL")
                db.execute("UPDATE looked SET mtime = -1")
                aside = [(r["id"], json.loads(r["faces"] or "[]")) for r in db.execute("SELECT rowid AS id, faces FROM lost")]
                n = FIELDS.index("print")
                db.execute("UPDATE lost SET looked = 0 WHERE looked")
                db.executemany("UPDATE lost SET faces = ? WHERE rowid = ?", [
                    (json.dumps([[*f[:n], None, *f[n + 1:]] for f in faces]), i) for i, faces in aside if faces])
            return before[0] != model or not before[1]

    def without_print(self, most: int) -> list[tuple]:
        """Some faces of each person that somebody has named, as (id, file, place, moment): the clearest, file by file. Those that have been
        read count as well, so that it is not begun anew each time the app starts."""
        rows = self.db.execute("SELECT * FROM (SELECT faces.id, file, faces.print, x0, y0, x1, y1, at, ROW_NUMBER() OVER (PARTITION BY person ORDER BY said DESC, sure DESC, faces.id) AS n "
                               "FROM faces JOIN persons ON persons.id = person JOIN files ON files.id = file "
                               "WHERE NOT gone AND (persons.name != '' OR hidden)) WHERE n <= ? AND print IS NULL ORDER BY file, at", (most,))
        return [(r["id"], r["file"], (r["x0"], r["y0"], r["x1"], r["y1"]), r["at"]) for r in rows]

    def set_print(self, face: int, print_: bytes) -> None:
        with self.write() as db:
            db.execute("UPDATE faces SET print = ? WHERE id = ? AND print IS NULL", (print_, face))

    def all_printed(self) -> None:
        with self.write() as db:
            db.execute("UPDATE printed SET done = 1")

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
        """They may have been found again meanwhile. What the user has said since goes before what was said then."""
        here = db.execute(f"SELECT *, {KEPT} AS kept FROM faces WHERE file = ?", (file,)).fetchall()
        for row in json.loads(kept or "[]"):
            *rest, print_, person, said, gone, at, home, cover = [*row, None, None, None][:len(FIELDS)]    # it was shorter before 0.17, 0.24 and 0.27
            print_ = None if print_ is None else base64.b64decode(print_)
            person = (db.execute("SELECT id FROM persons WHERE id = COALESCE((SELECT person FROM joined WHERE was = ?1), ?1)", (person,)).fetchone() or (None,))[0]
            cover = int(bool(cover and person and not db.execute("SELECT 1 FROM faces WHERE person = ? AND cover", (person,)).fetchone()))
            near = next((f for f in here if f["at"] == at and _shared(rest[:4], f) > FACE_SURELY), None)         # comparing prints takes longer
            if near is None and (near := max(here, key=lambda f: _match(rest[:4], print_, f, at), default=None)) and not _match(rest[:4], print_, near, at) > 0:
                near = None
            if near is not None:
                here.remove(near)
                if (person or gone) and not near["said"] and not near["gone"] and (said or gone or not near["kept"]):
                    db.execute("UPDATE faces SET person = ?, said = ?, gone = ?, cover = ?, print = COALESCE(print, ?), home = COALESCE(home, ?), sorted = 1 WHERE id = ?",
                               (person, said or 0, gone or 0, cover, print_, home, near["id"]))
                elif cover and person == near["person"]:
                    db.execute("UPDATE faces SET cover = 1 WHERE id = ?", (near["id"],))
                continue
            db.execute(f"INSERT INTO faces (file, {', '.join(FIELDS)}, sorted) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, "
                       "?8, ?9, ?10, ?11, ?12, ?13, ?14)", (file, *rest, print_, person, said or 0, gone or 0, at, home, cover, int(bool(person or gone))))

    @staticmethod
    def _faces_moved(db, file: str, move, over: bool) -> None:
        """The picture was cropped, turned or put on a canvas. move: from a place in the old one to the same in the new.
        over: it took the place of the old one, which can be brought back."""
        before = over and db.execute("SELECT how FROM moved WHERE file = ?", (file,)).fetchone()       # saved over before
        if over:
            (c, f), (ac, df), (bc, ef) = (move([x, y, x, y])[:2] for x, y in ((0, 0), (1, 0), (0, 1)))
            a, b, d, e = ac - c, bc - c, df - f, ef - f
            if before:
                a0, b0, c0, d0, e0, f0 = json.loads(before["how"])
                a, b, c, d, e, f = (a * a0 + b * d0, a * b0 + b * e0, a * c0 + b * f0 + c, d * a0 + e * d0, d * b0 + e * e0, d * c0 + e * f0 + f)
            db.execute("INSERT OR REPLACE INTO moved VALUES (?, ?)", (file, json.dumps([a, b, c, d, e, f])))
        for r in db.execute("SELECT * FROM faces WHERE file = ?", (file,)).fetchall():
            if not over and r["gone"] == 2:
                db.execute("DELETE FROM faces WHERE id = ?", (r["id"],))
                continue
            was = [r[c] for c in FIELDS[:4]]
            now = move(was)
            if not (0 < (now[0] + now[2]) / 2 < 1 and 0 < (now[1] + now[3]) / 2 < 1):
                if not over:
                    db.execute("DELETE FROM faces WHERE id = ?", (r["id"],))
                    continue
                gone = r["gone"] or 2
            else:
                now, gone = [min(1.0, max(0.0, v)) for v in now], r["gone"]
            db.execute("UPDATE faces SET x0 = ?, y0 = ?, x1 = ?, y1 = ?, gone = ?, home = ? WHERE id = ?",
                       (*now, gone, (r["home"] or (None if before else json.dumps(was))) if over else None, r["id"]))

    @staticmethod
    def _faces_home(db, file: str) -> None:
        """The original is in its place again."""
        if how := db.execute("SELECT how FROM moved WHERE file = ?", (file,)).fetchone():
            a, b, c, d, e, f = json.loads(how["how"])
            whole = a * e - b * d
            for r in db.execute("SELECT * FROM faces WHERE file = ? AND home IS NULL", (file,)).fetchall() if whole else ():     # found since then
                xs, ys = zip(*(((e * (x - c) - b * (y - f)) / whole, (a * (y - f) - d * (x - c)) / whole)
                               for x in (r["x0"], r["x1"]) for y in (r["y0"], r["y1"])))
                db.execute("UPDATE faces SET x0 = ?, y0 = ?, x1 = ?, y1 = ? WHERE id = ?",
                           (*(min(1.0, max(0.0, v)) for v in (min(xs), min(ys), max(xs), max(ys))), r["id"]))
            db.execute("DELETE FROM moved WHERE file = ?", (file,))
        for r in db.execute("SELECT id, home, gone FROM faces WHERE file = ? AND home IS NOT NULL", (file,)).fetchall():
            db.execute("UPDATE faces SET x0 = ?, y0 = ?, x1 = ?, y1 = ?, gone = ?, home = NULL WHERE id = ?",
                       (*json.loads(r["home"]), 0 if r["gone"] == 2 else r["gone"], r["id"]))

    @staticmethod
    def _faces_settled(db, file: str) -> None:
        """What the file is now, is the original from here on."""
        db.execute("DELETE FROM faces WHERE file = ? AND gone = 2", (file,))
        db.execute("UPDATE faces SET home = NULL WHERE file = ?", (file,))
        db.execute("DELETE FROM moved WHERE file = ?", (file,))

    @staticmethod
    def _faces_leave(db, ids: list[tuple[str]]) -> None:
        db.executemany("DELETE FROM faces WHERE file = ?", ids)
        db.executemany("DELETE FROM looked WHERE file = ?", ids)
        db.executemany("DELETE FROM moved WHERE file = ?", ids)

    def _faces_named(self, word: str) -> tuple[str, list[str]]:
        """SQL for pictures of someone with this in the name."""
        who = [p["id"] for p in self.everyone() if fits(word, key(p["name"]))]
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
    if at is not None and at != face["at"]:     # another moment, so the place says nothing
        return 0
    shared = _shared(place, face)
    return shared if shared > FACE_OVERLAP and (alike is None or not face["said"]) else 0
