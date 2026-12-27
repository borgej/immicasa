"""When pictures were taken, as the user says."""

import os
from datetime import datetime

from PySide6.QtCore import QDate, QTime

from core.labels import sidecar
from tests.test_labels import ids as named
from tests.test_labels import library, search
from tests.test_stays import app, choose, ids, immich, look_at, pc, quiet, said, win  # noqa: F401
from ui.moment import MomentDialog, shifted


def dates(c, *idents):
    return [c.moments_of([i])[i] for i in idents]


def test_the_others_keep_their_distance_or_get_the_same():
    before = {"a": "2024-05-17T10:00:00", "b": "2024-05-18T11:30:00"}
    assert shifted(before, "a", datetime(1985, 7, 1, 12), False) == {"a": "1985-07-01T12:00:00", "b": "1985-07-02T13:30:00"}
    assert set(shifted(before, "a", datetime(1985, 7, 1, 12), True).values()) == {"1985-07-01T12:00:00"}
    far = shifted({"a": "2024-05-17T10:00:00.250+02:00", "b": "2024-01-17T10:00:00.000+01:00"}, "a", datetime(2024, 5, 17, 11), False)
    assert far == {"a": "2024-05-17T11:00:00.250+02:00", "b": "2024-01-17T11:00:00.000+01:00"}      # each in its own time zone


def test_a_date_the_user_gives_goes_before_the_one_in_the_file(tmp_path):
    c = library(tmp_path, "a.jpg", "b.jpg")
    a, b = named(c)["a.jpg"], named(c)["b.jpg"]
    file, was = tmp_path / "Bilder" / "a.jpg", dates(c, a, b)
    data, stat = file.read_bytes(), file.stat()
    c.put_moments({a: "1985-07-01T12:00:00"})
    month = lambda: c.db.execute("SELECT month FROM files WHERE id = ?", (a,)).fetchone()[0]
    assert dates(c, a, b) == ["1985-07-01T12:00:00", was[1]] and month() == "1985-07-01" and c.asset(a)["localDateTime"][:4] == "1985"
    assert c.moments_given([a, b]) == {a: "1985-07-01T12:00:00", b: None}
    assert (file.read_bytes(), file.stat().st_mtime) == (data, stat.st_mtime)
    said = sidecar(*c.sidecar(a))
    assert b"<exif:DateTimeOriginal>1985-07-01T12:00:00</exif:DateTimeOriginal>" in said and c.sidecar(b) is None
    os.utime(file, (1_600_000_000, 1_600_000_000))              # the file is read again
    search(c, tmp_path)
    assert dates(c, a) == ["1985-07-01T12:00:00"] and month() == "1985-07-01"
    file.rename(file.with_name("c.jpg"))                        # and follows it to another name
    search(c, tmp_path)
    moved_to = named(c)["c.jpg"]
    assert dates(c, moved_to) == ["1985-07-01T12:00:00"]
    c.copy_details(moved_to, b)
    assert dates(c, b) == ["1985-07-01T12:00:00"]
    c.put_moments({b: None})
    assert dates(c, b) == was[1:]
    c.close()


def test_a_library_from_before_gets_the_columns(tmp_path):
    from core.catalog import Catalog
    c = library(tmp_path, "a.jpg")
    with c.write() as db:
        db.execute("ALTER TABLE marks DROP COLUMN at_time")
        db.execute("ALTER TABLE marks DROP COLUMN was_time")
        db.execute("ALTER TABLE lost DROP COLUMN moment")
    c.close()
    c = Catalog(tmp_path / "library.db", lambda p, s: b"", lambda p: True)
    c.put_moments({(a := named(c)["a.jpg"]): "1985-07-01T12:00:00"})
    assert dates(c, a) == ["1985-07-01T12:00:00"]
    c.close()


def answers(monkeypatch, day=None, same=False, own=False, seen=None):
    def run(dialog):
        if seen is not None:
            seen.append((dialog.shift.isHidden(), dialog.b_own.isHidden()))
        if day:
            dialog.day.setDate(QDate(*day))
            dialog.time.setTime(QTime(12, 0))
        dialog.alike.setChecked(same)
        dialog.own = own
        return True
    monkeypatch.setattr(MomentDialog, "exec", run)


def test_several_local_ones_are_moved_put_back_and_as_in_the_files(pc, monkeypatch):
    w, c = pc, pc.catalog
    a, b = ids(w)[1], ids(w)[0]                                 # the newest are first
    was = dates(c, a, b)
    choose(w, a, b)
    answers(monkeypatch, (1985, 7, 1))
    w.change_moment()
    w.until(lambda: "endret på 2 bilder" in said(w))
    quiet(w)
    assert set(w.box.selected) == {a, b}                        # still chosen, in another month
    now = [datetime.fromisoformat(x) for x in dates(c, a, b)]
    assert now[0] == datetime(1985, 7, 1, 12) and now[1] - now[0] == datetime.fromisoformat(was[1]) - datetime.fromisoformat(was[0])
    assert ids(w)[-2:] == [b, a]                                # among the oldest
    w._moments_back(c, {a: None, b: None})
    quiet(w)
    assert dates(c, a, b) == was and ids(w)[:2] == [b, a]
    choose(w, a, b)
    answers(monkeypatch, (1985, 7, 1), same=True)
    w.change_moment()
    w.until(lambda: dates(c, a, b) == ["1985-07-01T12:00:00"] * 2)
    quiet(w)
    choose(w, a, b)
    answers(monkeypatch, own=True)
    w.change_moment()
    w.until(lambda: dates(c, a, b) == was)
    quiet(w)


def test_the_open_picture_shows_its_new_date_and_nothing_happens_without_a_change(pc, monkeypatch):
    w, seen = pc, []
    i = look_at(w, (0, 0))
    was = dates(w.catalog, i)
    answers(monkeypatch, seen=seen)
    w.viewer._follow(("moment", None, ""))
    w.until(lambda: seen)
    quiet(w)
    assert dates(w.catalog, i) == was and w.catalog.moments_given([i]) == {i: None}
    assert seen == [(True, True)]
    answers(monkeypatch, (1985, 7, 1))
    w.viewer._follow(("moment", None, ""))
    w.until(lambda: w.viewer.info and w.viewer.info["localDateTime"] == "1985-07-01T12:00:00")
    quiet(w)
    assert w.viewer.asset.id == i


def test_in_immich_only_when_changes_are_allowed(immich, monkeypatch):
    w, seen = immich, []
    a = ids(w)[0]
    was = w.fake.all[a]["taken"]
    choose(w, a)
    answers(monkeypatch, (1985, 7, 1), seen=seen)
    w._toggle_read_only(True)
    w.change_moment()
    quiet(w)
    assert not seen and not w.fake.writes
    w._toggle_read_only(False)
    w.change_moment()
    w.until(lambda: "endret på" in said(w))
    quiet(w)
    assert w.fake.writes == [("PATCH", "/assets", {"ids": [a], "dateTimeOriginal": "1985-07-01T12:00:00.000+00:00"})]
    assert ids(w)[-1] == a
    w._moments_back(w.client, {a: was + ".000+00:00"})
    quiet(w)
    assert w.fake.all[a]["taken"] == was and ids(w)[0] == a


def test_a_folder_outside_the_library_is_only_told(pc, monkeypatch):
    seen = []
    answers(monkeypatch, seen=seen)
    monkeypatch.setattr(pc.catalog, "is_loose", True, raising=False)
    choose(pc, ids(pc)[0])
    pc.change_moment()
    quiet(pc)
    assert not seen and "ikke med i biblioteket" in said(pc)


def test_what_the_date_came_from_may_be_gone(tmp_path):
    c = library(tmp_path, "a.jpg")
    a = named(c)["a.jpg"]
    with c.write() as db:                                       # from a name the app has changed since
        db.execute("UPDATE files SET shot = '', taken = '2020-09-16T12:27:44' WHERE id = ?", (a,))
    for day in ("1985-07-01T12:00:00", "1986-07-01T12:00:00", None):
        c.put_moments({a: day})
        assert dates(c, a) == [day or "2020-09-16T12:27:44"]
    c.close()


def test_what_failed_halfway_can_be_undone(immich, monkeypatch):
    w = immich
    a, b = ids(w)[1], ids(w)[0]
    was = {i: w.fake.all[i]["taken"] for i in (a, b)}
    choose(w, a, b)
    answers(monkeypatch, (1985, 7, 1))
    calls = []
    w.fake.broken = lambda method, path: method == "PATCH" and (calls.append(1) or len(calls) == 2)
    w.change_moment()
    w.until(lambda: "kanskje ikke ny dato" in said(w))
    quiet(w)
    assert sum(w.fake.all[i]["taken"] != was[i] for i in was) == 1
    w._toggle_read_only(True)
    w._regret()
    assert "Skrivebeskyttet" in said(w)
    w._toggle_read_only(False)
    w.fake.broken = lambda method, path: method == "PATCH"      # and again
    w._moments_back(w.client, {i: t + ".000+00:00" for i, t in was.items()})
    w.until(lambda: "tilbake datoen" in said(w))
    quiet(w)
    w.fake.broken = lambda method, path: False
    w._regret()
    w.until(lambda: "som før" in said(w))
    quiet(w)
    assert {i: w.fake.all[i]["taken"] for i in was} == was


def test_those_that_are_gone_are_not_counted(pc, monkeypatch):
    w, c = pc, pc.catalog
    a, b = ids(w)[1], ids(w)[0]
    was = dates(c, a)
    real = c.moments_of
    monkeypatch.setattr(c, "moments_of", lambda some: {i: t for i, t in real(some).items() if i != b})
    for own in (False, True):
        choose(w, a, b)
        answers(monkeypatch, (1985, 7, 1), own=own)
        w.change_moment()
        w.until(lambda: "endret på 1 bilde. 1 bilde var" in said(w) and (dates(c, a) == was) == own)
        quiet(w)
    assert c.moments_given([a, b]) == {a: None, b: None}
