"""What the user has done, in a file of its own, and back in a library that begins anew."""

import gzip
import json
import shutil
import threading

import pytest

from core import backup, scanner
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
    c.kari, c.ola, c.gammel, c.file = kari, ola, gammel, tmp_path / "x.immicasa-backup"
    backup.save(c, c.file)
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
    people = backup.load(full.file)
    assert (people.named, people.hidden, len(people.files)) == (2, 1, 4)
    told = backup.put(new, people)
    assert (told.placed, told.waiting) == (4, 0)
    same_as_before(new, full)
    backup.put(new, backup.load(full.file))           # once more changes nothing
    same_as_before(new, full)
    new.close()
    (tmp_path / "new.db").unlink()
    new = fresh(full, tmp_path, scan=False)
    for _ in range(2):
        told = backup.put(new, backup.load(full.file))
        assert (told.placed, told.waiting) == (0, 4)
    assert new.db.execute("SELECT COUNT(*) FROM lost").fetchone()[0] == 4
    again = tmp_path / "again.immicasa-backup"
    assert len(backup.save(new, again).persons) == 2 and len(backup.load(again).files) == 4       # what waits is taken along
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
    backup.put(new, backup.load(full.file))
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
        backup.put(new, backup.load(full.file))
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
    backup.put(new, backup.load(full.file))
    assert names(new, "1.jpg") == EVERYTHING["1.jpg"] and not names(new, "3.jpg") and len(new.without_faces()) == 4
    assert new.printed_by("another") and len(new.without_print(5)) == 3                 # they are read again
    new.close()
    (tmp_path / "new.db").unlink()
    with full.write() as db:
        db.execute("INSERT INTO printed VALUES ('another', 1)")
    backup.save(full, full.file)
    new = fresh(full, tmp_path)
    backup.put(new, backup.load(full.file))
    assert not new.printed_by("another") and not new.without_faces()
    new.close()


def test_other_files_change_nothing(full, tmp_path):
    whole = gzip.open(full.file).read().splitlines(keepends=True)
    wrong = json.loads(whole[-2])
    wrong[6] = [[1, 2]]
    bad = tmp_path / "bad.immicasa-backup"
    short = json.loads(whole[-2])
    short[6][0][backup.PRINT] = "AAAA"
    damaged = bytearray(full.file.read_bytes())
    damaged[60:80] = bytes(20)
    for data in (bytes(damaged), gzip.compress(b"".join([*whole[:-2], json.dumps(short).encode() + b"\n", whole[-1]])), b"", b"not packed", gzip.compress(b"{}\n"), gzip.compress(b"[1]\n"), gzip.compress(b"".join(whole[:-1])), gzip.compress(b"".join(whole[:3])),
                 full.file.read_bytes()[:-40], gzip.compress(b"".join([*whole[:-2], json.dumps(wrong).encode() + b"\n", whole[-1]]))):
        bad.write_bytes(data)
        with pytest.raises(backup.NotOurs, match="ikke en sikkerhetskopi"):
            backup.load(bad)
    bad.write_bytes(gzip.compress(whole[0].replace(b'"version": 2', b'"version": 3')))
    with pytest.raises(ValueError, match="nyere versjon"):
        backup.load(bad)
    before = full.file.read_bytes()
    with pytest.raises(InterruptedError):
        backup.save(full, full.file, lambda: True)
    assert full.file.read_bytes() == before and not list(tmp_path.glob("*.part"))


def test_a_copy_in_another_folder(full, tmp_path):
    """The picture that is where it was gets its own faces, whichever comes first."""
    other = full.folder / "A"
    other.mkdir()
    shutil.copy2(full.folder / "0.jpg", other / "0.jpg")
    scanner.scan(full, lambda *_: None, threading.Event())
    backup.save(full, full.file)
    for scan in (True, False):
        for turned in (False, True):
            new, people = fresh(full, tmp_path, scan), backup.load(full.file)
            gone = ("Z:\\0.jpg", *people.files[0][1:6], [], None)
            people.files = [gone, *people.files][::-1 if turned else 1]
            backup.put(new, people)
            if not scan:
                scanner.scan(new, lambda *_: None, threading.Event())
            rows = new.db.execute("SELECT path FROM faces JOIN files ON files.id = file WHERE name = '0.jpg'").fetchall()
            assert [r[0] for r in rows] == [str(full.folder / "0.jpg")]
            new.close()
            (tmp_path / "new.db").unlink()


def test_the_page_in_the_settings(win, monkeypatch, tmp_path):  # noqa: F811
    from ui import backup_page
    from ui.settings_dialog import SettingsDialog
    open_local(win)
    c, file, asked = win.catalog, tmp_path / "mine.immicasa-backup", []
    a = win.box.loaded_assets()[0].id
    kari = c.create_person("Kari")
    c.add_face(a, kari, (10, 10, 40, 40), (100, 100))
    monkeypatch.setattr(backup_page.QFileDialog, "getSaveFileName", lambda *_a: (str(file), ""))
    monkeypatch.setattr(backup_page.QFileDialog, "getOpenFileName", lambda *_a: (str(file), ""))
    monkeypatch.setattr(backup_page, "ask", lambda _p, _t, text, *_a, **_k: asked.append(text) or len(asked) > 1)
    dialog = SettingsDialog(win, win.conf)
    page = dialog.backup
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
    assert [p["name"] for p in c.everyone()] == ["Kari"] and len(c.faces(a)) == 1 and "hentet inn for 1 bilde." in page.said.text()
    file.write_bytes(b"something else")
    page.b_load.click()
    win.until(page.b_load.isEnabled)
    assert "ikke en sikkerhetskopi" in page.said.text()
    dialog.done(0)


def test_another_picture_with_the_same_name_gets_nobody(full, tmp_path):
    (full.folder / "0.jpg").write_bytes(b"x" * 90000)
    for scan in (True, False):
        new = fresh(full, tmp_path, scan)
        backup.put(new, backup.load(full.file))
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
    backup.save(full, full.file)
    shutil.move(tmp_path / "0.jpg", path)
    new = fresh(full, tmp_path)
    backup.put(new, backup.load(full.file))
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
        backup.put(new, backup.load(full.file))
        assert {p["name"]: p["isHidden"] for p in new.everyone()} == {"Kari Bjørk": False, "Ola": not by_hand}
        new.close()
        (tmp_path / "new.db").unlink()


def test_the_library_is_opened_when_it_must_be(win, monkeypatch, tmp_path):  # noqa: F811
    """As when the app has just been installed, or only Immich is in use."""
    from ui import backup_page
    file = tmp_path / "empty.immicasa-backup"
    monkeypatch.setattr(backup_page.QFileDialog, "getSaveFileName", lambda *_a: (str(file), ""))
    page = backup_page.BackupPage(win)
    assert win.catalog is None
    page.save()
    win.until(page.b_save.isEnabled)
    assert file.exists() and win.catalog is not None and page.said.text().startswith("0 personer med navn.")
    page.deleteLater()


def marked(c):
    """Everything said about the pictures, by name."""
    ask = lambda sql: sorted(tuple(r) for r in c.db.execute(sql))
    return (ask("SELECT name, star, note, at_lat, at_lon, at_time FROM marks JOIN files ON id = file"),
            ask("SELECT f.name, a.name FROM album_files JOIN files f ON f.id = file JOIN albums a ON a.id = album"),
            ask("SELECT name, tag, added FROM labels JOIN files ON id = file"), ask("SELECT name FROM albums"),
            ask("SELECT name, tag FROM tags JOIN files ON id = file"), ask("SELECT name, taken, words FROM files WHERE name < '2'"))


@pytest.fixture
def rich(full):
    ids = [ident(full, f"{n}.jpg") for n in range(4)]
    full.create_album("Sommer", ids[:2])
    full.create_album("Tomt", [])
    with full.write() as db:
        db.execute("INSERT INTO marks (file, star, note, at_lat, at_lon, at_time) VALUES (?, 1, 'På hytta', 69.5, 18.5, '2001-02-03T04:05:06')", (ids[0],))
        db.execute("INSERT INTO labels VALUES (?, 'Ferie', 1)", (ids[1],))
        full._apply_labels(db, ids)
        full._apply_moments(db, ids)
        full._find_words(db, ids)
    return full


@pytest.mark.parametrize("scan", [True, False])
def test_albums_stars_labels_and_captions(rich, tmp_path, scan):
    saved = backup.save(rich, rich.file)
    new = fresh(rich, tmp_path, scan)
    people = backup.load(rich.file)
    assert (saved.marked, people.marked, len(people.albums)) == (2, 2, 2)
    backup.put(new, people)
    if not scan:
        scanner.scan(new, lambda *_: None, threading.Event())
    assert marked(new) == marked(rich) and marked(new)[0][0][:3] == ("0.jpg", 1, "På hytta")
    same_as_before(new, rich)
    backup.put(new, backup.load(rich.file))
    assert marked(new) == marked(rich)
    new.close()


def test_what_has_been_said_since_stays(rich, tmp_path):
    backup.save(rich, rich.file)
    new = fresh(rich, tmp_path)
    new.create_album("sommer", [ident(new, "2.jpg")])
    with new.write() as db:
        db.execute("INSERT INTO marks (file, star, note) VALUES (?, 0, 'Ny tekst')", (ident(new, "0.jpg"),))
        db.execute("INSERT INTO labels VALUES (?, 'Ferie', 0)", (ident(new, "1.jpg"),))
    backup.put(new, backup.load(rich.file))
    marks, albums, labels, names_, *_ = marked(new)
    assert marks == [("0.jpg", 1, "Ny tekst", 69.5, 18.5, "2001-02-03T04:05:06")]
    assert [a[0] for a in names_] == ["Tomt", "sommer"] and albums == [(f"{n}.jpg", "sommer") for n in range(3)]
    assert labels == [("1.jpg", "Ferie", 0)]
    new.close()


@pytest.mark.parametrize("people", [True, False])
def test_only_one_of_them(rich, tmp_path, people):
    backup.save(rich, rich.file, people=people, marks=not people)
    new = fresh(rich, tmp_path)
    read = backup.load(rich.file)
    assert read.with_people == people and bool(read.albums) != people
    backup.put(new, read)
    if people:
        same_as_before(new, rich)
        assert not any(marked(new)[:4])
    else:
        assert marked(new) == marked(rich) and not new.everyone()
        assert len(new.without_faces()) == 4    # they have not been looked through
    new.close()


def test_a_file_from_the_first_version(full, tmp_path):
    lines = [json.loads(x) for x in gzip.decompress(full.file.read_bytes()).splitlines()]
    head = lines[0] | {"version": 1}
    del head["albums"], head["people"]
    old = tmp_path / "old.immicasa-people"
    old.write_bytes(gzip.compress("\n".join(json.dumps(x) for x in (head, *(x[:7] if len(x) == 8 else x for x in lines[1:]))).encode() + b"\n"))
    new = fresh(full, tmp_path)
    backup.put(new, backup.load(old))
    same_as_before(new, full)
    new.close()


def test_bad_marks_are_refused(rich, tmp_path):
    backup.save(rich, rich.file)
    lines = gzip.decompress(rich.file.read_bytes()).splitlines(keepends=True)
    at = next(i for i, x in enumerate(lines) if b"hytta" in x)
    for key, wrong in (("star", "x"), ("spot", [1]), ("spot", "ab"), ("moment", "yesterday"), ("moment", ""), ("moment", "20010203"), ("moment", "2001-13-03T04:05:06"), ("spot", [float("nan"), 1]), ("spot", [91, 1]), ("labels", [["a"]]), ("albums", [1]), ("more", 1)):
        row = json.loads(lines[at])
        row[-1][key] = wrong
        rich.file.write_bytes(gzip.compress(b"".join([*lines[:at], json.dumps(row).encode() + b"\n", *lines[at + 1:]])))
        with pytest.raises(backup.NotOurs):
            backup.load(rich.file)


def test_nothing_chosen(win):  # noqa: F811
    from ui.backup_page import BackupPage
    page = BackupPage(win)
    page.people.setChecked(False)
    assert page.b_save.isEnabled()
    page.marks.setChecked(False)
    assert not page.b_save.isEnabled() and page.b_load.isEnabled()
    page.deleteLater()


@pytest.mark.parametrize("people_first", [True, False])
def test_two_files_before_the_pictures_are_found(rich, tmp_path, people_first):
    """Each has its half, and neither pushes the other out."""
    files = [tmp_path / "people.immicasa-backup", tmp_path / "marks.immicasa-backup"]
    for file, people in zip(files, (True, False)):
        backup.save(rich, file, people=people, marks=not people)
    new = fresh(rich, tmp_path, scan=False)
    for file in (files if people_first else files[::-1]) * 2:
        backup.put(new, backup.load(file))
    assert new.db.execute("SELECT COUNT(*) FROM lost").fetchone()[0] == 4
    scanner.scan(new, lambda *_: None, threading.Event())
    assert marked(new) == marked(rich)
    same_as_before(new, rich)
    new.close()


def test_two_albums_with_the_same_name_stay_two(rich, tmp_path):
    rich.create_album("Sommer", [ident(rich, "3.jpg")])
    backup.save(rich, rich.file)
    for own in (False, True):
        new = fresh(rich, tmp_path)
        if own:
            new.create_album("Sommer", [])
        for _ in range(1 if own else 2):
            backup.put(new, backup.load(rich.file))
        assert sorted((a["albumName"], a["assetCount"]) for a in new.albums()) == [("Sommer", 1), ("Sommer", 2), ("Tomt", 0)]
        new.close()
        (tmp_path / "new.db").unlink()
