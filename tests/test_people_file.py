"""The persons in a file of their own, and back in a library that begins anew."""

import gzip
import json
import shutil
import threading

import pytest

from core import people_file, scanner
from core.catalog import ALWAYS, Catalog
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from test_faces import LEFT, RIGHT, lib, look, who  # noqa: F401


def ident(c, name):
    return c.db.execute("SELECT id FROM files WHERE name = ?", (name,)).fetchone()[0]


def names(c, name):
    said = {p["id"]: p["name"] for p in c.everyone()}
    return sorted((round(r["x0"], 1), said.get(r["person"]), r["said"], r["gone"], r["cover"]) for r in c.db.execute("SELECT * FROM faces WHERE file = ?", (ident(c, name),)))


@pytest.fixture
def full(lib, tmp_path):  # noqa: F811
    """Kari in 0 and 1, where she is shown with 1; Ola, who is hidden, in 1; one who was taken off 2, and a stranger in 3."""
    c = lib
    look(c, 0, (LEFT, who(1)))
    look(c, 1, (LEFT, who(1, .1)), (RIGHT, who(2)))
    look(c, 2, (LEFT, who(3)))
    look(c, 3, (RIGHT, who(4)))
    kari, ola, gammel = c.create_person("Kari Bjørk"), c.create_person("Ola"), c.create_person("Kari gammel")
    rows = {(r["file"], round(r["x0"], 1)): r["id"] for r in c.db.execute("SELECT * FROM faces")}
    c.move_face(rows[ident(c, "0.jpg"), .1], kari)
    c.set_sorted([], {rows[ident(c, "1.jpg"), .1]: kari}, [])
    c.move_face(rows[ident(c, "1.jpg"), .6], ola)
    c.set_cover(kari, rows[ident(c, "1.jpg"), .1])
    c.remove_face(rows[ident(c, "2.jpg"), .1])
    c.hide_persons([ola])
    c.join(gammel, kari)
    with c.write() as db:
        db.execute("UPDATE persons SET immich = 'there', face = X'0102', print = ? WHERE id = ?", (who(1), kari))
    c.kari, c.ola, c.gammel, c.file = kari, ola, gammel, tmp_path / "x.immicasa-people"
    people_file.save(c, c.file)
    return c


def fresh(c, tmp_path, scan=True):
    new = Catalog(tmp_path / "new.db", lambda path, size: b"", lambda path: True)
    new.folder = c.folder
    new.set_modes({str(c.folder): ALWAYS})
    if scan:
        scanner.scan(new, lambda *_: None, threading.Event())
    return new


EVERYTHING = {"0.jpg": [(.1, "Kari Bjørk", 1, 0, 0)], "1.jpg": [(.1, "Kari Bjørk", 1, 0, 1), (.6, "Ola", 1, 0, 0)],
              "2.jpg": [(.1, None, 0, 1, 0)], "3.jpg": [(.6, None, 0, 0, 0)]}


def same_as_before(new, c):
    assert {n: names(new, n) for n in EVERYTHING} == EVERYTHING
    assert {p["name"]: p["isHidden"] for p in new.everyone()} == {"Kari Bjørk": False, "Ola": True}
    r = new.db.execute("SELECT * FROM persons WHERE id = ?", (c.kari,)).fetchone()
    assert (r["immich"], r["face"]) == ("there", b"\1\2") and len(r["print"]) == 2048
    assert dict(tuple(r) for r in new.db.execute("SELECT * FROM joined"))[c.gammel] == c.kari
    assert not new.without_faces()              # nothing to look through again
    assert not new.db.execute("SELECT 1 FROM lost").fetchone()
    assert new.to_sort()[1] == 1                # the stranger is compared with the others again


def test_before_and_after_the_pictures_are_found(full, tmp_path):
    new = fresh(full, tmp_path)
    people = people_file.load(full.file)
    assert (people.named, people.hidden, len(people.files)) == (2, 1, 4)
    told = people_file.put(new, people)
    assert (told.placed, told.waiting) == (4, 0)
    same_as_before(new, full)
    people_file.put(new, people_file.load(full.file))           # once more changes nothing
    same_as_before(new, full)
    new.close()
    (tmp_path / "new.db").unlink()
    new = fresh(full, tmp_path, scan=False)
    for _ in range(2):
        told = people_file.put(new, people_file.load(full.file))
        assert (told.placed, told.waiting) == (0, 4)
    assert new.db.execute("SELECT COUNT(*) FROM lost").fetchone()[0] == 4
    again = tmp_path / "again.immicasa-people"
    assert len(people_file.save(new, again).persons) == 2 and len(people_file.load(again).files) == 4       # what waits is taken along
    scanner.scan(new, lambda *_: None, threading.Event())
    same_as_before(new, full)
    new.close()


def test_what_was_found_and_said_meanwhile(full, tmp_path):
    """The faces are not there twice, and what the user has said since counts."""
    new = fresh(full, tmp_path)
    for n, *found in ((0, (LEFT, who(1))), (1, (LEFT, who(1, .1)), (RIGHT, who(2))), (2, (LEFT, who(3)))):
        look(new, n, *found)
    kari = new.create_person("kari bjørk")
    other = new.create_person("En annen")
    face = new.db.execute("SELECT id FROM faces WHERE file = ? AND x0 > .5", (ident(new, "1.jpg"),)).fetchone()[0]
    new.move_face(face, other)
    people_file.put(new, people_file.load(full.file))
    assert names(new, "0.jpg") == [(.1, "kari bjørk", 1, 0, 0)] and names(new, "2.jpg") == EVERYTHING["2.jpg"]
    assert names(new, "1.jpg") == [(.1, "kari bjørk", 1, 0, 1), (.6, "En annen", 1, 0, 0)]
    assert new.db.execute("SELECT person FROM joined WHERE was = ?", (full.kari,)).fetchone()[0] == kari
    new.close()


def test_a_picture_that_has_moved_or_got_a_caption(full, tmp_path):
    (full.folder / "Ny").mkdir()
    shutil.move(full.folder / "0.jpg", full.folder / "Ny" / "0.jpg")
    with open(full.folder / "1.jpg", "ab") as f:
        f.write(b"caption")
    for scan in (True, False):
        new = fresh(full, tmp_path, scan)
        people_file.put(new, people_file.load(full.file))
        if not scan:
            scanner.scan(new, lambda *_: None, threading.Event())
        assert names(new, "0.jpg") == EVERYTHING["0.jpg"] and names(new, "1.jpg") == EVERYTHING["1.jpg"]
        assert [r[0] for r in new.without_faces()] == [ident(new, "1.jpg")]             # it may look different now
        new.close()
        (tmp_path / "new.db").unlink()


def test_prints_from_another_model(full, tmp_path):
    new = fresh(full, tmp_path)
    new.printed_by("another")
    new.all_printed()
    people_file.put(new, people_file.load(full.file))
    assert names(new, "1.jpg") == EVERYTHING["1.jpg"] and not names(new, "3.jpg") and len(new.without_faces()) == 4
    assert new.printed_by("another") and len(new.without_print(5)) == 3                 # they are read again
    new.close()
    (tmp_path / "new.db").unlink()
    with full.write() as db:
        db.execute("INSERT INTO printed VALUES ('another', 1)")
    people_file.save(full, full.file)
    new = fresh(full, tmp_path)
    people_file.put(new, people_file.load(full.file))
    assert not new.printed_by("another") and not new.without_faces()
    new.close()


def test_other_files_change_nothing(full, tmp_path):
    whole = gzip.open(full.file).read().splitlines(keepends=True)
    wrong = json.loads(whole[-2])
    wrong[6] = [[1, 2]]
    bad = tmp_path / "bad.immicasa-people"
    short = json.loads(whole[-2])
    short[6][0][people_file.PRINT] = "AAAA"
    damaged = bytearray(full.file.read_bytes())
    damaged[60:80] = bytes(20)
    for data in (bytes(damaged), gzip.compress(b"".join([*whole[:-2], json.dumps(short).encode() + b"\n", whole[-1]])), b"", b"not packed", gzip.compress(b"{}\n"), gzip.compress(b"[1]\n"), gzip.compress(b"".join(whole[:-1])), gzip.compress(b"".join(whole[:3])),
                 full.file.read_bytes()[:-40], gzip.compress(b"".join([*whole[:-2], json.dumps(wrong).encode() + b"\n", whole[-1]]))):
        bad.write_bytes(data)
        with pytest.raises(people_file.NotOurs, match="ikke en fil med personer"):
            people_file.load(bad)
    bad.write_bytes(gzip.compress(whole[0].replace(b'"version": 1', b'"version": 2')))
    with pytest.raises(ValueError, match="nyere versjon"):
        people_file.load(bad)
    before = full.file.read_bytes()
    with pytest.raises(InterruptedError):
        people_file.save(full, full.file, lambda: True)
    assert full.file.read_bytes() == before and not list(tmp_path.glob("*.part"))


def test_a_copy_in_another_folder(full, tmp_path):
    """The picture that is where it was gets its own faces, whichever comes first."""
    other = full.folder / "A"
    other.mkdir()
    shutil.copy2(full.folder / "0.jpg", other / "0.jpg")
    scanner.scan(full, lambda *_: None, threading.Event())
    people_file.save(full, full.file)
    for scan in (True, False):
        for turned in (False, True):
            new, people = fresh(full, tmp_path, scan), people_file.load(full.file)
            gone = ("Z:\\0.jpg", *people.files[0][1:6], [])
            people.files = [gone, *people.files][::-1 if turned else 1]
            people_file.put(new, people)
            if not scan:
                scanner.scan(new, lambda *_: None, threading.Event())
            rows = new.db.execute("SELECT path FROM faces JOIN files ON files.id = file WHERE name = '0.jpg'").fetchall()
            assert [r[0] for r in rows] == [str(full.folder / "0.jpg")]
            new.close()
            (tmp_path / "new.db").unlink()


def test_the_buttons_in_the_settings(win, monkeypatch, tmp_path):  # noqa: F811
    from ui import keep_people
    from ui.settings_dialog import SettingsDialog
    open_local(win)
    c, file, asked = win.catalog, tmp_path / "mine.immicasa-people", []
    a = win.box.loaded_assets()[0].id
    kari = c.create_person("Kari")
    c.add_face(a, kari, (10, 10, 40, 40), (100, 100))
    monkeypatch.setattr(keep_people.QFileDialog, "getSaveFileName", lambda *_a: (str(file), ""))
    monkeypatch.setattr(keep_people.QFileDialog, "getOpenFileName", lambda *_a: (str(file), ""))
    monkeypatch.setattr(keep_people, "ask", lambda _p, _t, text, *_a, **_k: asked.append(text) or len(asked) > 1)
    dialog = SettingsDialog(win, win.conf)
    page = dialog.keep_people
    page.b_save.click()
    assert not page.b_load.isEnabled()
    win.until(page.b_load.isEnabled)
    assert page.said.text().startswith("1 person med navn. Lagret i ") and file.exists()
    with c.write() as db:
        db.execute("DELETE FROM faces")
        db.execute("DELETE FROM persons")
    page.b_load.click()
    win.until(lambda: asked and page.b_load.isEnabled())
    assert not c.everyone() and "Filen er fra" in asked[0]      # the answer was no
    page.b_load.click()
    win.until(lambda: len(asked) == 2 and page.b_load.isEnabled())
    assert [p["name"] for p in c.everyone()] == ["Kari"] and len(c.faces(a)) == 1 and "1 bilde fikk" in page.said.text()
    file.write_bytes(b"something else")
    page.b_load.click()
    win.until(page.b_load.isEnabled)
    assert "ikke en fil med personer" in page.said.text()
    dialog.done(0)


def test_another_picture_with_the_same_name_gets_nobody(full, tmp_path):
    (full.folder / "0.jpg").write_bytes(b"x" * 90000)
    for scan in (True, False):
        new = fresh(full, tmp_path, scan)
        people_file.put(new, people_file.load(full.file))
        if not scan:
            scanner.scan(new, lambda *_: None, threading.Event())
        assert not names(new, "0.jpg") and names(new, "1.jpg") == EVERYTHING["1.jpg"]
        assert new.db.execute("SELECT COUNT(*) FROM lost").fetchone()[0] == 1
        new.close()
        (tmp_path / "new.db").unlink()


def test_joined_after_the_picture_left(full, tmp_path):
    i = ident(full, "0.jpg")
    path = full.path(i)
    ida = full.create_person("Ida")
    full.move_face(full.db.execute("SELECT id FROM faces WHERE file = ?", (i,)).fetchone()[0], ida)
    shutil.move(path, tmp_path / "0.jpg")
    scanner.scan(full, lambda *_: None, threading.Event())
    full.join(ida, full.kari)
    people_file.save(full, full.file)
    shutil.move(tmp_path / "0.jpg", path)
    new = fresh(full, tmp_path)
    people_file.put(new, people_file.load(full.file))
    assert names(new, "0.jpg") == EVERYTHING["0.jpg"]
    new.close()


def test_who_is_hidden(full, tmp_path):
    """Those who only came from Immich are hidden again, but not those the user has named here."""
    for by_hand in (False, True):
        new = fresh(full, tmp_path)
        if by_hand:
            new.create_person("Ola")
        else:
            new.meet([("ola there", "Ola", who(2))])
        people_file.put(new, people_file.load(full.file))
        assert {p["name"]: p["isHidden"] for p in new.everyone()} == {"Kari Bjørk": False, "Ola": not by_hand}
        new.close()
        (tmp_path / "new.db").unlink()


def test_the_library_is_opened_when_it_must_be(win, monkeypatch, tmp_path):  # noqa: F811
    """As when the app has just been installed, or only Immich is in use."""
    from ui import keep_people
    file = tmp_path / "empty.immicasa-people"
    monkeypatch.setattr(keep_people.QFileDialog, "getSaveFileName", lambda *_a: (str(file), ""))
    page = keep_people.KeepPeople(win)
    assert win.catalog is None
    page.save()
    win.until(page.b_save.isEnabled)
    assert file.exists() and win.catalog is not None and page.said.text().startswith("0 personer med navn.")
    page.deleteLater()
