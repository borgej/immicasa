"""Faces and persons in the library on the PC. No model and no numpy: the prints are made up."""

import math
import os
import sys
from array import array
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.catalog import ALWAYS, Catalog

LEFT, RIGHT = (.1, .1, .3, .4), (.6, .1, .8, .4)


def who(n: int, off: float = 0.0) -> bytes:
    """The print of person n. off: how far this picture of them is from the others."""
    v = [0.0] * 512
    v[n], v[511 - n] = math.cos(off), math.sin(off)
    return array("f", v).tobytes()


@pytest.fixture
def lib(tmp_path):
    folder = tmp_path / "Bilder"
    folder.mkdir()

    def recycle(path):
        os.remove(path)
        return True
    c = Catalog(tmp_path / "library.db", lambda path, size: repr(size).encode(), recycle)
    c.set_modes({str(folder): ALWAYS})
    c.folder = folder
    for n in range(4):
        put(c, f"{n}.jpg", b"picture %d" % n)
    c.finish([])
    yield c
    c.close()


def put(c, name, data):
    path = c.folder / name
    path.write_bytes(data)
    s = path.stat()
    c.store([c.describe(str(path), s.st_size, s.st_mtime)])
    return c.at(str(path))


def look(c, n, *found):
    i = c.at(str(c.folder / f"{n}.jpg"))
    s = os.stat(c.path(i))
    c.set_faces(i, s.st_size, s.st_mtime, [(place, .9, print_) for place, print_ in found])
    return i


def test_each_picture_is_looked_at_once_and_again_when_it_changes(lib):
    assert len(lib.without_faces()) == 4
    i = look(lib, 0, (LEFT, who(1)))
    assert lib.face_facts() == {"left": 3, "seen": 1, "faces": 1, "loose": 1}
    lib.set_faces(i, 1, 1.0, [])                    # about an older one: nothing happens
    assert len(lib.faces(i)) == 1
    put(lib, "0.jpg", b"another picture")
    assert i in {r[0] for r in lib.without_faces()}


def test_groups_get_a_name_and_the_picture_is_found_by_it(lib):
    ids = [look(lib, n, (LEFT, who(1, n / 10)), (RIGHT, who(2 + n))) for n in range(3)]
    loose, fresh, known = lib.to_sort()
    assert (len(loose), fresh, known) == (6, 6, [])
    ones = [f for f, p in loose if p in {who(1, n / 10) for n in range(3)}]
    assert lib.set_sorted([f for f, _p in loose], {}, [ones]) == 1
    [person] = lib.people()
    assert person["name"] == "" and person["count"] == 3 and lib.to_sort()[1] == 0
    lib.name_person(person["id"], " Ane  Berg ")
    assert lib.people()[0]["name"] == "Ane Berg" and lib.person_count(person["id"]) == 3
    assert {a["id"] for a in lib.search("ane")["items"]} == set(ids) and lib.search("bergen")["items"] == []
    assert sum(b["count"] for b in lib.buckets(personId=person["id"])) == 3
    face = lib.faces(ids[0])[0]
    assert face["person"]["name"] == "Ane Berg" and face["boundingBoxX1"] == 1000 and face["imageWidth"] == 10000
    assert lib.person_thumbnail(person["id"]).startswith(b"(0.1") and lib.person_thumbnail("nobody") == b""


def test_the_same_name_is_the_same_person(lib):
    a, b = look(lib, 0, (LEFT, who(1))), look(lib, 1, (LEFT, who(2)))
    first = lib.create_person("Ane")
    lib.move_face(lib.faces(a)[0]["id"], first)
    lib.set_sorted([], {}, [])
    second = lib.create_person("")
    lib.move_face(lib.faces(b)[0]["id"], second)
    lib.name_person(second, "ANE")
    assert [(p["id"], p["count"]) for p in lib.people()] == [(first, 2)]


def test_what_is_taken_off_does_not_come_back(lib):
    i = look(lib, 0, (LEFT, who(1)))
    lib.remove_face(lib.faces(i)[0]["id"])
    look(lib, 0, (LEFT, who(1)))
    assert lib.faces(i) == [] and lib.to_sort()[0] == []
    ane = lib.create_person("Ane")                  # unless the user marks it
    lib.add_face(i, ane, (10, 10, 20, 30), (100, 100))
    assert [f["person"]["name"] for f in lib.faces(i)] == ["Ane"]


def test_the_user_is_quicker_than_the_sorting(lib):
    i = look(lib, 0, (LEFT, who(1)))
    face, ane = lib.faces(i)[0]["id"], lib.create_person("Ane")
    kari = lib.create_person("Kari")
    lib.move_face(face, ane)
    lib.set_sorted([face], {face: kari}, [[face, 99]])
    assert lib.faces(i)[0]["person"]["name"] == "Ane"


def test_a_turned_picture_keeps_who_is_in_it(lib):
    i = look(lib, 0, (LEFT, who(1)), (RIGHT, who(2)))
    ane = lib.create_person("Ane")
    lib.move_face(lib.faces(i)[0]["id"], ane)
    lib.add_face(i, lib.create_person("Hund"), (40, 60, 10, 10), (100, 100))      # no face to be found there
    put(lib, "0.jpg", b"turned round")
    look(lib, 0, (LEFT, who(2)), (RIGHT, who(1)))
    assert [(f["person"] or {}).get("name") for f in lib.faces(i)] == [None, "Hund", "Ane"]


def test_faces_follow_a_file_that_comes_back(lib):
    i = look(lib, 0, (LEFT, who(1)), (RIGHT, who(2)))
    lib.move_face(lib.faces(i)[0]["id"], lib.create_person("Ane"))
    path, away = Path(lib.path(i)), lib.folder / "away.jpg"
    path.rename(away)
    lib.finish([str(path)])
    assert lib.people() == [] and lib.db.execute("SELECT COUNT(*) FROM faces").fetchone()[0] == 0
    away.rename(path)
    s = path.stat()
    lib.store([lib.describe(str(path), s.st_size, s.st_mtime)])
    lib.finish([])
    i = lib.at(str(path))
    assert [f["person"]["name"] for f in lib.faces(i)] == ["Ane"] and lib.known_faces()[0][1] == who(1)
    look(lib, 0, (LEFT, who(1)), (RIGHT, who(2)))
    assert len(lib.faces(i)) == 2


def test_a_copy_has_the_same_people(lib):
    i, j = look(lib, 0, (LEFT, who(1))), lib.at(str(lib.folder / "1.jpg"))
    lib.move_face(lib.faces(i)[0]["id"], lib.create_person("Ane"))
    lib.copy_details(i, j)
    look(lib, 1, (RIGHT, who(1)))                   # cut differently
    assert [(f["person"]["name"], f["boundingBoxX1"]) for f in lib.faces(j)] == [("Ane", 6000)]


def test_persons_from_immich(lib):
    ane = lib.create_person("Ane")
    lib.meet([("i1", "ane", who(1)), ("i2", "Kari", None), ("i3", "", who(3))])
    assert {p["name"] for p in lib.everyone()} == {"Ane", "Kari"} and lib.people() == [] and lib.met() == {"i1"}
    assert lib.known_faces() == [(ane, who(1))]
    lib.name_person(ane, "Ane Berg")
    lib.meet([("i1", "ane", None)])                 # the name here is the user's own
    assert {p["name"] for p in lib.everyone()} == {"Ane Berg", "Kari"} and lib.met() == {"i1"}


def test_starting_over_keeps_what_was_said(lib):
    i = look(lib, 0, (LEFT, who(1)), (RIGHT, who(2)))
    lib.move_face(lib.faces(i)[0]["id"], lib.create_person("Ane"))
    lib.forget_faces()
    assert [f["person"]["name"] for f in lib.faces(i)] == ["Ane"] and lib.face_facts()["left"] == 4


def grouped(c, name=""):
    """Three pictures of somebody the app has gathered, and maybe named by the user."""
    ids = [look(c, n, (LEFT, who(1, n / 10))) for n in range(3)]
    faces = [f for f, _p in c.to_sort()[0]]
    c.set_sorted(faces, {}, [faces])
    person = c.people()[0]["id"]
    if name:
        c.name_person(person, name)
    return ids, person


def test_a_named_person_follows_a_folder_that_is_moved(lib):
    ids, person = grouped(lib, "Kari")
    paths = [Path(lib.path(i)) for i in ids]
    new = lib.folder / "Nytt sted"
    new.mkdir()
    for p in paths:
        p.rename(new / p.name)
    for p in paths:
        s = (new / p.name).stat()
        lib.store([lib.describe(str(new / p.name), s.st_size, s.st_mtime)])
    lib.finish([str(p) for p in paths])
    assert [(p["id"], p["name"], p["count"]) for p in lib.people()] == [(person, "Kari", 3)]


def test_a_folder_that_is_left_out_takes_its_faces_with_it(lib):
    grouped(lib)
    lib.set_modes({str(lib.folder): "never"})
    assert lib.people() == [] and lib.known_faces() == [] and lib.face_facts()["seen"] == 0


def test_joined_persons_stay_one(lib):
    ids, person = grouped(lib, "Kari")
    lib.meet([("i1", "Kari", who(1)), ("i2", "Kari Nordmann", who(1, .1))])
    other = next(p["id"] for p in lib.everyone() if p["name"] == "Kari Nordmann")
    lib.hide_persons([other])
    path = Path(lib.path(ids[0]))
    was = path.stat()
    path.rename(lib.folder / "away.tmp")
    lib.finish([str(path)])                         # gone while they are joined
    lib.join(person, other)
    assert [(p["name"], p["count"]) for p in lib.people()] == [("Kari Nordmann", 2)]
    lib.meet([("i1", "Kari", None), ("i2", "Kari Nordmann", None)])
    assert len(lib.everyone()) == 1 and lib.met() >= {"i1", "i2"}
    (lib.folder / "away.tmp").rename(path)
    lib.store([lib.describe(str(path), was.st_size, was.st_mtime)])
    lib.finish([])
    assert lib.people()[0]["count"] == 3


def test_a_stranger_who_is_hidden_somebody_does_not_show_them(lib):
    look(lib, 0, (LEFT, who(1)))
    look(lib, 1, (LEFT, who(1)))
    loose = [r[0] for r in lib.db.execute("SELECT id FROM faces")]
    lib.set_sorted(loose, {}, [loose])
    ola = lib.create_person("Ola")
    lib.hide_persons([ola])
    (stranger, _print), _other = lib.strangers()
    assert lib.join_strangers({stranger: ola}) and lib.strangers() == []
    assert next(p for p in lib.everyone() if p["id"] == ola)["isHidden"]


def test_those_joined_before_there_were_pictures_get_one(lib):
    lib.meet([("i1", "Kari N", who(1))])
    lib.join(lib.everyone()[0]["id"], lib.create_person("Kari"))
    assert "i1" in lib.met() and "i1" not in lib.pictured()
    lib.meet([("i1", "Kari N", None, b"jpg")])
    assert "i1" in lib.pictured() and lib.person_thumbnail(lib.everyone()[0]["id"]) == b"jpg"


def test_what_is_done_in_immich_is_done_here_too(lib):
    lib.meet([("i1", "Kari", who(1)), ("i2", "Kari Nordmann", who(2)), ("i3", "Ola", None)])
    names = lambda: {p["name"] for p in lib.everyone()}
    lib.named_in_immich("i3", "Ola", "Ola Berg")
    assert names() == {"Kari", "Kari Nordmann", "Ola Berg"}
    lib.named_in_immich("i3", "Something else", "Per")          # the name here is the user's own
    assert "Ola Berg" in names()
    lib.create_person("Per")
    lib.named_in_immich("i3", "Ola Berg", "Per")                # another Per here: nobody has said they are the same
    lib.joined_in_immich("i1", "i2", "Kari", "Somebody")        # nor these
    assert names() == {"Kari", "Kari Nordmann", "Ola Berg", "Per"}
    lib.join(next(p["id"] for p in lib.everyone() if p["name"] == "Per"), lib.create_person("Ola Berg"))
    lib.joined_in_immich("i1", "i2", "Kari", "Kari Nordmann")
    assert names() == {"Kari Nordmann", "Ola Berg"} and lib.met() >= {"i1", "i2"}
    lib.joined_in_immich("i3", "i9", "Ola Berg", "Ola B.")                            # nobody here is i9 yet
    lib.meet([("i9", "Ola B.", None)])
    assert names() == {"Kari Nordmann", "Ola Berg"}


def test_faces_marked_by_hand_follow_what_is_saved_and_brought_back(lib):
    i, j = lib.at(str(lib.folder / "0.jpg")), lib.at(str(lib.folder / "1.jpg"))
    ane, bo = lib.create_person("Ane"), lib.create_person("Bo")
    lib.add_face(i, ane, (100, 100, 200, 300), (1000, 1000))
    lib.add_face(i, bo, (600, 100, 200, 300), (1000, 1000))

    def places(file):
        return {f["person"]["name"]: (f["boundingBoxX1"] / f["imageWidth"], f["boundingBoxX2"] / f["imageWidth"]) for f in lib.faces(file)}
    old = places(i)
    left_half = lambda b: [b[0] * 2, b[1], b[2] * 2, b[3]]
    lib.copy_details(i, j, left_half)
    assert places(j) == {"Ane": pytest.approx((.2, .6))} and places(i) == old
    lib.replace(i, b"cropped", left_half)
    assert places(i) == {"Ane": pytest.approx((.2, .6))}
    lib.replace(i, b"cropped again", lambda b: [b[0] / 2, b[1], b[2] / 2, b[3]])
    assert places(i) == {"Ane": pytest.approx((.1, .3))}
    look(lib, 0)                                    # the search does not take away what the user said
    lib.bring_back(i)
    assert places(i) == {n: pytest.approx(p) for n, p in old.items()}


def places(lib, file):
    return {f["person"]["name"]: (f["boundingBoxX1"] / f["imageWidth"], f["boundingBoxX2"] / f["imageWidth"]) for f in lib.faces(file)}


def test_faces_marked_after_a_save_go_home_too_and_an_old_home_is_forgotten(lib):
    i = lib.at(str(lib.folder / "0.jpg"))
    ane, bo = lib.create_person("Ane"), lib.create_person("Bo")
    lib.add_face(i, ane, (700, 100, 200, 300), (1000, 1000))
    left_half = lambda b: [b[0] * 2, b[1], b[2] * 2, b[3]]
    lib.replace(i, b"cropped", left_half)
    lib.add_face(i, bo, (100, 100, 300, 300), (1000, 1000))
    lib.replace(i, b"cropped twice", left_half)
    lib.bring_back(i)
    assert places(lib, i) == {"Ane": pytest.approx((.7, .9)), "Bo": pytest.approx((.05, .2))}
    lib.replace(i, b"cropped", left_half)
    put(lib, "0.jpg", b"changed by another program")
    lib.replace(i, b"cropped once more", lambda b: [b[0] / 2, b[1], b[2] / 2, b[3]])
    lib.bring_back(i)
    assert places(lib, i) == {"Bo": pytest.approx((.1, .4))}


def test_a_face_that_was_cropped_away_comes_home_after_the_file_has_been_gone(lib):
    i = lib.at(str(lib.folder / "0.jpg"))
    lib.add_face(i, lib.create_person("Ane"), (700, 100, 200, 300), (1000, 1000))
    lib.replace(i, b"cropped", lambda b: [b[0] * 2, b[1], b[2] * 2, b[3]])
    path, away = Path(lib.path(i)), lib.folder / "away.jpg"
    path.rename(away)
    lib.finish([str(path)])
    away.rename(path)
    s = path.stat()
    lib.store([lib.describe(str(path), s.st_size, s.st_mtime)])
    lib.finish([])
    i = lib.at(str(path))
    assert places(lib, i) == {}
    lib.bring_back(i)
    assert places(lib, i) == {"Ane": pytest.approx((.7, .9))}


def test_the_user_chooses_what_a_person_is_shown_with(lib, monkeypatch):
    small = LEFT[:2] + tuple((a + b) / 2 for a, b in zip(LEFT[:2], LEFT[2:]))
    a, b = look(lib, 0, (LEFT, who(1))), look(lib, 1, (small, who(1)))
    ane, bo = lib.create_person("Ane"), lib.create_person("Bo")
    for i in (a, b):
        lib.move_face(lib.faces(i)[0]["id"], ane)
    monkeypatch.setattr(lib, "_draw", lambda path, _place: Path(path).name.encode())
    assert lib.person_thumbnail(ane) == b"0.jpg"                # the largest
    chosen = lib.faces(b)[0]["id"]
    lib.set_cover(ane, chosen)
    assert lib.person_thumbnail(ane) == b"1.jpg"
    lib.join(ane, bo)                                           # goes with them
    assert lib.person_thumbnail(bo) == b"1.jpg"
    lib.remove_face(chosen)                                     # no longer theirs
    assert lib.person_thumbnail(bo) == b"0.jpg"


def in_video(c, i, *found):
    s = os.stat(c.path(i))
    c.set_faces(i, s.st_size, s.st_mtime, [(place, .9, print_, at) for place, print_, at in found])


def test_what_is_known_from_a_video_survives_a_closer_look(lib):
    i, other = look(lib, 0), look(lib, 1, (LEFT, who(3)))
    with lib.write() as db:
        db.execute("UPDATE files SET image = 0 WHERE id = ?", (i,))
    in_video(lib, i, (LEFT, who(1), 500), (LEFT, who(2), 900))
    ane, bo = lib.create_person("Ane"), lib.create_person("Bo")
    a, b = (r[0] for r in lib.db.execute("SELECT id FROM faces WHERE file = ? ORDER BY at", (i,)))
    lib.set_sorted([a, b], {a: ane, b: bo}, [])                 # found by itself
    lib.set_cover(ane, a)
    lib.renew_faces()
    assert {r[0] for r in lib.without_faces()} >= {i, other}
    wide = (0.0, 0.0, 1.0, 1.0)
    in_video(lib, i, (wide, who(1, .1), 7000))    # the chosen moment stays, though there is a larger one
    assert lib.db.execute("SELECT at, x0 FROM faces WHERE id = ?", (a,)).fetchone()[:] == (500, LEFT[0])
    assert i not in [r[0] for r in lib.without_faces()]


def test_a_video_that_cannot_be_read_the_second_time_keeps_its_people(lib):
    i = look(lib, 0)
    with lib.write() as db:
        db.execute("UPDATE files SET image = 0 WHERE id = ?", (i,))
    in_video(lib, i, (LEFT, who(1), 500))
    face, ane = lib.db.execute("SELECT id FROM faces WHERE file = ?", (i,)).fetchone()[0], lib.create_person("Ane")
    lib.set_sorted([face], {face: ane}, [])
    lib.renew_faces()
    in_video(lib, i)
    assert lib.person_count(ane) == 1


def test_the_chosen_face_comes_back_with_its_file(lib):
    i = look(lib, 0, (LEFT, who(1)))
    ane, face = lib.create_person("Ane"), lib.faces(i)[0]["id"]
    lib.move_face(face, ane)
    lib.set_cover(ane, face)
    with lib.write() as db:
        kept = lib._faces_aside(db, i)
        db.execute("DELETE FROM faces")
        lib._faces_back(db, i, kept)
        assert db.execute("SELECT person, cover FROM faces").fetchone()[:] == (ane, 1)
        db.execute("DELETE FROM faces")
        import json
        lib._faces_back(db, i, json.dumps([r[:11] for r in json.loads(kept)]))      # put aside by 0.26
        assert db.execute("SELECT person, cover FROM faces").fetchone()[:] == (ane, 0)
    lib.move_face(lib.faces(i)[0]["id"], lib.create_person("Bo"))
    assert not lib.db.execute("SELECT 1 FROM faces WHERE cover").fetchone()


def test_a_restart_goes_on_with_the_same_faces(lib):
    with lib.write() as db:
        db.execute("INSERT INTO persons (id, name) VALUES ('p', 'Anna')")
    for n in range(4):
        look(lib, n, (LEFT, who(1)))
        with lib.write() as db:
            db.execute("UPDATE faces SET person = 'p'")
    lib.printed_by("buffalo_s")
    first = [f[0] for f in lib.without_print(2)]
    lib.set_print(first[0], who(7))
    assert [f[0] for f in lib.without_print(2)] == first[1:]
    lib.set_print(first[1], who(7))
    assert len(first) == 2 and lib.without_print(2) == []


def test_another_model_makes_new_prints_and_the_names_stay(lib):
    a, b = look(lib, 0, (LEFT, who(1))), look(lib, 1, (RIGHT, who(2)))
    face = lib.db.execute("SELECT id FROM faces WHERE file = ?", (a,)).fetchone()[0]
    with lib.write() as db:
        db.execute("INSERT INTO persons (id, name, print) VALUES ('p', 'Anna', ?)", (who(1),))
        db.execute("UPDATE faces SET person = 'p', said = 1 WHERE id = ?", (face,))
    assert not lib.printed_by("buffalo_l") and len(lib.known_faces()) == 2
    assert lib.printed_by("buffalo_s") and lib.known_faces() == [] and len(lib.without_faces()) == 4
    assert lib.printed_by("buffalo_s")                          # still not done
    assert lib.without_print(5) == [(face, a, LEFT, None)]
    lib.set_print(face, who(7))
    lib.all_printed()
    assert not lib.printed_by("buffalo_s") and lib.known_faces() == [("p", who(7))]
    look(lib, 0, (LEFT, who(7, .1)))
    look(lib, 1, (RIGHT, who(8)))
    assert tuple(lib.db.execute("SELECT person, said FROM faces WHERE file = ?", (a,)).fetchone()) == ("p", 1)
    assert [r[0] for r in lib.db.execute("SELECT COUNT(*) FROM faces")] == [2] and b
