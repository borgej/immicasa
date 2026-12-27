"""Duplicates among the files on the PC."""

import os
import random
import shutil
import sys
import threading
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

sys.path.insert(0, str(Path(__file__).parent))

from core import alike, twins
from core.catalog import ALWAYS, ident
from core.duplicates import CHECK, SERIES, SURE, Copy, make_group
from core.library import Asset
from test_ui import app  # noqa: F401 (a fixture)
from test_ui_local import win  # noqa: F401 (a fixture)


def scene(path: Path, seed: int, w=800, h=600, quality=92) -> str:
    rnd, image = random.Random(seed), QImage(800, 600, QImage.Format.Format_RGB32)
    image.fill(QColor.fromHsv(seed * 47 % 360, 90, 200))
    p = QPainter(image)
    for _ in range(14):
        p.fillRect(rnd.randrange(700), rnd.randrange(500), rnd.randrange(60, 300), rnd.randrange(60, 300), QColor.fromHsv(rnd.randrange(360), 160, rnd.randrange(30, 255)))
    p.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.scaled(w, h).save(str(path), quality=quality)
    os.utime(path, (1.6e9 + seed, 1.6e9 + seed))
    return str(path)


@pytest.fixture
def pc(win):  # noqa: F811
    top = win.pictures = win.pictures.parent / "Samling"
    win.a = scene(top / "Ferie" / "IMG_2001.jpg", 1)
    win.a2 = str(top / "Ferie" / "IMG_2001 (2).jpg")
    shutil.copy2(win.a, win.a2)
    win.a3 = str(top / "Sikring" / "helt annet navn.jpg")
    Path(win.a3).parent.mkdir()
    shutil.copy2(win.a, win.a3)
    win.b = scene(top / "Ferie" / "IMG_2002.jpg", 2)
    win.b2 = scene(top / "Sendt" / "IMG_2002.jpg", 2, 320, 240, 70)
    win.c = scene(top / "Ferie" / "IMG_2003.jpg", 3)
    for n in range(2):                          # as black as each other, and no duplicates
        scene(top / "Svart" / f"IMG_300{n}.jpg", 4)
        black = QImage(400 + n, 300, QImage.Format.Format_RGB32)
        black.fill(QColor(n, n, n))
        black.save(str(top / "Svart" / f"IMG_300{n}.jpg"))
    win._library().set_modes({str(top): ALWAYS})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 8 and not win.finder.running)
    win._show_duplicates()
    win.until(lambda: win.duplicates.groups)
    return win


def group_of(w, path):
    return next(g for g in w.duplicates.groups if ident(path) in {c.asset.id for c in g.copies})


def names(*paths) -> set:
    return {ident(p) for p in paths}


def settle(w, *groups):
    page = w.duplicates
    page._outbox.extend(groups)
    page._total += len(groups)
    page._take(list(groups))
    page._send()
    w.until(lambda: not page.working)


def test_what_is_found_and_what_is_best(pc):
    page = pc.duplicates
    assert len(page.groups) == 2
    same, sizes = group_of(pc, pc.a), group_of(pc, pc.b)
    assert (same.kind, same.why, len(same.copies)) == (SURE, "Nøyaktig samme fil", 3)
    assert same.keep == names(pc.a)             # not the one with (2), nor the longest place
    assert sizes.keep == names(pc.b) and sizes.kind in (SURE, CHECK)
    assert not pc.binned


def test_clearing_keeps_what_was_said_about_the_others(pc):
    c = pc.client
    c.update_assets([ident(pc.a2)], isFavorite=True)
    c.change_labels([ident(pc.a3)], ["Hytta"], [])
    album = c.create_album("Sommer", [ident(pc.a3)])["id"]
    settle(pc, group_of(pc, pc.a))
    assert os.path.exists(pc.a) and sorted(pc.binned) == sorted([pc.a2, pc.a3])
    kept = c.asset(ident(pc.a))
    assert kept["isFavorite"] and [t["value"] for t in kept["tags"]] == ["Hytta"]
    assert c.db.execute("SELECT 1 FROM album_files WHERE album = ? AND file = ?", (album, ident(pc.a))).fetchone()
    assert len(pc.duplicates.groups) == 1 and all(os.path.exists(p) for p in (pc.b, pc.b2, pc.c))


def test_those_that_are_kept_are_not_shown_again(pc):
    g = group_of(pc, pc.b)
    g.keep_all()
    settle(pc, g)
    assert not pc.binned
    pc.duplicates.fetch()
    pc.until(lambda: pc.duplicates.groups)
    assert len(pc.duplicates.groups) == 1 and group_of(pc, pc.a)


def test_nothing_goes_when_the_one_to_keep_is_gone_or_another(pc):
    same, sizes = group_of(pc, pc.a), group_of(pc, pc.b)
    os.remove(pc.a)
    with open(pc.b, "ab") as fh:
        fh.write(b"changed since")
    settle(pc, same, sizes)
    assert not pc.binned and all(os.path.exists(p) for p in (pc.a2, pc.a3, pc.b, pc.b2))
    assert len(pc.duplicates.groups) == 1       # the two that are left, to be looked at again


def test_a_file_that_is_in_use_stays_in_the_list(pc, monkeypatch):
    c, real = pc.client, pc.client._recycle
    monkeypatch.setattr(c, "_recycle", lambda p: p != pc.a3 and real(p))
    settle(pc, group_of(pc, pc.a))
    assert pc.binned == [pc.a2] and os.path.exists(pc.a3)
    assert {x.asset.id for x in group_of(pc, pc.a).copies} == names(pc.a, pc.a3)


def test_the_second_search_reads_nothing(pc, monkeypatch):
    monkeypatch.setattr(twins, "read_sum", lambda *_: 1 / 0)
    monkeypatch.setattr("ui.duplicates.small_print", lambda *_: 1 / 0)
    # only what could not be compared the first time is tried again, and here there is nothing like that
    pc.duplicates.fetch()
    pc.until(lambda: len(pc.duplicates.groups) == 2)


def test_leaving_the_library_stops_the_search(pc):
    page, held = pc.duplicates, threading.Event()
    seen = []

    class Slow:
        waiting, client = "…", pc.client

        def find(self, tell, cancel):
            tell(1, 10)
            held.set()
            assert cancel.wait(5)
            seen.append(True)
            raise alike.Stopped
    page.source = Slow()
    page.fetch()
    pc.until(held.is_set)
    page.set_client(None)
    pc.until(lambda: seen)
    assert not page.groups


def test_no_pair_is_missed():
    rnd = random.Random(5)
    base = [bytes(rnd.randrange(256) for _ in range(256)) for _ in range(60)]
    soft = [bytes((sum(p[max(0, i - 9):i + 9]) // len(p[max(0, i - 9):i + 9])) for i in range(256)) for p in base]
    rows = [(f"{n}-{k}", 1.5, None, bytes(min(255, max(0, v + rnd.randint(-3 * k, 3 * k))) for v in p)) for n, p in enumerate(soft) for k in range(3)]
    slow = {(a[0], b[0]) for i, a in enumerate(rows) for b in rows[i + 1:] if alike.far(a[3], b[3]) <= 2}
    assert len(slow) > 40
    together = twins.Together(set())
    twins.join_near(rows, 2.0, together, threading.Event())
    assert all(together.root(a) == together.root(b) for a, b in slow)
    fewer = twins.Together({min(slow)})
    twins.join_near([r for r in rows if r[0] in min(slow)], 2.0, fewer, threading.Event())
    assert not fewer.groups()


def test_two_in_a_row_are_still_two_pictures():
    copies = [Copy(Asset(str(n), "2024-05-01T12:00:00"), f"IMG_{n}.jpg", 800, 600, 1000) for n in (1, 2)]
    assert make_group("x", copies).kind == SERIES and make_group("x", copies).keep == {"1", "2"}


def test_a_file_that_is_there_by_two_ways_is_one(pc):
    page, a = pc.duplicates, pc.a
    os.remove(pc.a2)
    os.link(a, pc.a2)                           # the same file, as by a drive and its place in the network
    source = page.source
    some = list(source._copies([ident(a), ident(pc.a2), ident(pc.a3)]).values())
    assert len(source._one_each(some)) == 2
    settle(pc, group_of(pc, a))
    assert not pc.binned and os.path.exists(a) and os.path.exists(pc.a2)


def test_one_that_was_moved_meanwhile_is_asked_about_again(pc):
    g = group_of(pc, pc.b)
    g.copies[1].folder = str(pc.pictures / "Et annet sted")
    settle(pc, g)
    assert not pc.binned and group_of(pc, pc.b) is not g


def test_kept_ones_are_not_joined_by_a_third():
    together = twins.Together({("a", "b")})
    for one, other in (("a", "c"), ("b", "c"), ("c", "b")):
        if together.may(one, other):
            together.join(one, other)
    assert [sorted(g) for g in together.groups()] == [["a", "c"]]


def test_only_what_is_just_like_the_kept_one_is_suggested():
    def copy(n, name, shade, image=True, width=800, **more):
        return Copy(Asset(str(n), "2024-05-01T12:00:00", image), name, width, 600, 1000 - n, print=bytes([shade] * 256), **more)
    chain = twins.OnPC._group("x", [copy(1, "IMG_1.jpg", 100), copy(2, "IMG_1.jpg", 101), copy(3, "IMG_1.jpg", 104)])
    assert chain.keep == {"1", "3"} and [c.asset.id for c in chain.trash] == ["2"]
    films = [copy(1, "a.mp4", 100, False), copy(2, "a.mp4", 100, False, 400)]
    assert not twins.OnPC._group("x", films).trash
    for f in films:
        f.sha = "same"
    assert len(twins.OnPC._group("x", films).trash) == 1
