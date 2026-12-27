"""Only pictures with a certain colour, on the PC and in Immich."""

import base64
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest

from core import colours
from core.library import Asset, Section, View, count_colours, only_colour, whole
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import names, open_local, picture, win  # noqa: F401
from ui.colour_bar import BESIDE, points


def code(r: int, g: int, b: int) -> str:
    """The code Immich would send for a picture of one single colour."""
    light, one, two = (r + g + b) / 765, (r + g) / 510 - b / 255, (r - g) / 255
    a = round(light * 63) | round((one + 1) * 31.5) << 6 | round((two + 1) * 31.5) << 12
    return base64.b64encode(a.to_bytes(3, "little") + (5 | 1 << 15).to_bytes(2, "little") + bytes([0x88] * 20)).decode()


BLUE, RED = code(30, 90, 220), code(220, 25, 25)


@pytest.mark.parametrize("text, name", [(BLUE, "blue"), (RED, "red"), (code(40, 160, 60), "green"), (code(250, 250, 250), "white")])
def test_the_code_from_immich(text, name):
    assert colours.of_code(text) & colours.BITS[name]


# 40 x 40 points, made with the published encoder: green beside white, green over white, and grey getting lighter
LEFT_RIGHT, TOP_BOTTOM, GREY = "qYgZHxJwenaIiIiIiIiIiIh494h4cHgI", "qYgZHxJ4eHiAiHiHiKiIiIiGh/eIh4AI", "HwgSBwBwd3d4iIiIiIiHeIiIBwAAAAAA"


def test_the_same_picture_on_its_side_has_the_same_colours():
    assert colours.in_words(colours.of_code(LEFT_RIGHT)) == ["grønn", "hvit"]
    assert colours.of_code(TOP_BOTTOM) & colours.of_code(LEFT_RIGHT) == colours.of_code(LEFT_RIGHT)


def test_black_and_white_in_immich():
    assert colours.of_code(GREY) & colours.BITS["mono"] and not colours.of_code(LEFT_RIGHT) & colours.BITS["mono"]


def test_a_broken_code_has_no_colours():
    assert [colours.of_code(t) for t in (None, "", "AAAA", "ikke en kode")] == [0, 0, 0, 0]


def test_points_have_nothing_between_the_lines(app):  # noqa: F811
    image = QImage(401, 299, QImage.Format.Format_RGB32)
    image.fill(QColor(10, 20, 30))
    assert set(zip(*[iter(points(image))] * 3)) == {(10, 20, 30)}


def test_see_through_is_no_colour(app):  # noqa: F811
    image = QImage(400, 300, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    assert points(image) == b""
    p = QPainter(image)
    p.fillRect(100, 100, 200, 100, QColor(220, 25, 25))
    p.end()
    assert colours.in_words(colours.found(points(image))) == ["rød"]


def of_immich():
    months = {"2024-05-01": [Asset("a", "2024-05-02", thumbhash=BLUE), Asset("b", "2024-05-01", thumbhash=RED)],
              "2024-04-01": [Asset("c", "2024-04-01", thumbhash=RED)]}
    asked = []

    def load(section):
        asked.append(section.bucket)
        return months[section.bucket]
    return View("Alle bilder", [Section(m, len(a), m) for m, a in months.items()], load), asked


class Server:
    is_local = False


def test_immich_view_with_one_colour():
    view, asked = of_immich()
    every = whole(view)
    assert all(s.assets is None for s in view.sections)         # what is on the screen is not touched
    counts = count_colours(Server, every)
    assert (counts["blue"], counts["red"], counts["green"]) == (1, 2, 0)
    blue = only_colour(every, "blue")
    assert [(s.bucket, [a.id for a in s.assets]) for s in blue.sections] == [("2024-05-01", ["a"])] and blue.total == 1
    red = only_colour(blue, "red")                              # from one colour to another
    assert [a.id for s in red.sections for a in s.assets] == ["b", "c"]
    assert only_colour(red, "") is every and sorted(asked) == ["2024-04-01", "2024-05-01"]        # asked for once


def ready(win):
    return lambda: not win.counting.running and win.colours.counts["blue"] is not None


def test_on_the_pc(win):  # noqa: F811
    red = picture(win.pictures / "Ferie" / "IMG_20240513_120000.jpg", "#dc1919")
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 5 and not win.finder.running)
    assert win._library().without_colours(9)[1] == 5            # nothing is counted before the user wants it
    win.filter_colours()
    many = win.colours.counts
    win.until(lambda: many["blue"] == 4 and many["red"] == 1)
    row = win.colours.findData("red")
    assert win.colours.itemData(row, Qt.ItemDataRole.AccessibleTextRole) == "Rød: 1 bilde"
    QTest.keyClick(win.colours.view(), Qt.Key.Key_Down)         # as the user does it
    QTest.keyClick(win.colours.view(), Qt.Key.Key_Return)
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    assert win.colours.colour == "red" and not win.colours.view().isVisible() and win.focusWidget() is win.box
    win.colours.tell_left(1234)
    win.colours.tell_left(0)
    assert not win.colours.itemData(0, BESIDE)
    assert win._library().path(win.box.loaded_assets()[0].id) == red
    win.until(lambda: many["blue"] == 4)                        # still what is there to choose from
    win.colours.choose("green")
    win.until(lambda: win.box.view_data is not None and not win.box.loaded_assets())
    assert "fargen" in win.box.message
    win.colours.choose("")
    win.until(lambda: len(win.box.loaded_assets()) == 5)
    assert not win.colours.in_use and win.conf["colours"]


def test_colour_and_folder_and_words(win):  # noqa: F811
    picture(win.pictures / "Ferie" / "IMG_20240513_120000.jpg", "#dc1919")
    picture(win.pictures / "IMG_20240514_120000.jpg", "#dc1919")
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 6 and not win.finder.running)
    win.filter_colours()
    win.until(lambda: win.colours.counts["red"] == 2)
    win.colours.choose("red")
    win.until(lambda: len(win.box.loaded_assets()) == 2)
    QTest.keyClicks(win.search, "ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    win.colours.choose("")                                      # every hit
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win.search.clear()
    QTest.keyClicks(win.search, "farge:rød ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 1)


def test_the_word_opens_the_row(win):  # noqa: F811
    open_local(win)
    win.search.setText("Farge")
    QTest.keyClick(win.search, Qt.Key.Key_Return)
    assert win.colours.view().isVisible() and not win.search.text()


def test_a_changed_file_is_looked_at_again(win):  # noqa: F811
    open_local(win)
    win.filter_colours()
    win.until(lambda: win.colours.counts["blue"] == 4)
    picture(win.pictures / "Ferie" / "IMG_20240510_120000.jpg", "#dc1919", w=500)
    win.find_pictures()
    win.until(lambda: win.colours.counts["red"] == 1 and win.colours.counts["blue"] == 3)


def test_in_immich(win):  # noqa: F811
    win.conf["server"] = "http://x"
    win.open_source("immich")
    win.until(lambda: win.immich and win.box.loaded_assets())
    everyone = win.box.view_data.total
    for section in win.box.view_data.sections:                  # the fake server has no codes
        for i, a in enumerate(section.assets or ()):
            a.thumbhash = BLUE if i % 2 else RED
    win.filter_colours()
    win.until(ready(win))
    n = win.colours.counts["blue"]
    assert 0 < n < everyone and not win._library().without_colours(1)[1]
    win.colours.choose("blue")
    win.until(lambda: win.box.view_data and win.box.view_data.total == n)
    win.colours.choose("")
    win.until(lambda: win.box.view_data and win.box.view_data.total == everyone)
    assert not win.fake.writes


def in_immich(win):
    win.conf["server"], win.conf["read_only"] = "http://x", False
    win.open_source("immich")
    win.until(lambda: win.immich and win.box.loaded_assets() and not win.locked)
    for section in win.box.view_data.sections:                  # the fake server has no codes
        for i, a in enumerate(section.assets or ()):
            a.thumbhash = BLUE if i % 2 else RED
    win.filter_colours()
    win.until(ready(win))


def select(win, asset):
    win.box.selected.clear()
    win.box.selected[asset.id] = asset
    win.box._changed()


def test_a_deleted_picture_does_not_return_with_another_colour(win):  # noqa: F811
    in_immich(win)
    all_, blue = win.box.view_data.total, win.colours.counts["blue"]
    first = next(a for a in win.box.loaded_assets() if a.thumbhash == BLUE)
    select(win, first)
    win.trash()
    win.until(lambda: win.colours.counts["blue"] == blue - 1)
    win.colours.choose("blue")
    win.until(lambda: win.box.view_data.base and win.box.view_data.total == blue - 1)
    second = win.box.loaded_assets()[0]
    select(win, second)
    win.trash()
    win.until(lambda: win.colours.counts["blue"] == blue - 2)
    win.colours.choose("")
    win.until(lambda: win.box.view_data and not win.box.view_data.base)
    assert win.box.view_data.total == all_ - 2 and not {first.id, second.id} & {a.id for a in win.box.loaded_assets()}


def test_a_disk_that_is_away_is_looked_at_when_it_is_back(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win.thumbs, "want", lambda *_a, **_k: None)      # the colours can be found from a miniature that was made in time
    red = picture(win.pictures / "Her" / "IMG_20240513_120000.jpg", "#dc1919")
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 5 and not win.finder.running)
    away, back = win.pictures.with_name("Borte"), win.pictures / "Ferie"
    back.rename(away)
    win.filter_colours()
    win.until(lambda: not win.counting.running)
    seen = dict(tuple(r) for r in win.catalog.db.execute("SELECT path, colours FROM files"))
    assert seen[red] and all(bits is None for path, bits in seen.items() if "Ferie" in path) and sum("Ferie" in p for p in seen) == 3
    away.rename(back)
    win._look_for_colours()
    win.until(lambda: win.colours.counts["blue"] == 4)


def test_the_word_farge_leaves_nothing_behind(win):  # noqa: F811
    open_local(win)
    QTest.keyClicks(win.search, "farge")
    win.until(lambda: win._on_hits() and win.box.view_data is not None)
    QTest.keyClick(win.search, Qt.Key.Key_Return)
    win.until(lambda: win.view_title.text() == "Alle bilder" and len(win.box.loaded_assets()) == 4)
    assert win.colours.view().isVisible() and not win.search.text()


def counted(win):
    """(colours, seen) for each file."""
    return {Path(r["path"]).name: r["colours"] for r in win._library().db.execute("SELECT path, colours FROM files")}


def test_a_full_disk_does_not_take_the_colours_away(win, monkeypatch):  # noqa: F811
    real = Path.write_bytes
    monkeypatch.setattr(Path, "write_bytes", lambda p, d: real(p, d) if p.suffix != ".tmp" else (_ for _ in ()).throw(OSError(28, "full")))
    open_local(win)
    win.filter_colours()
    win.until(lambda: win.colours.counts["blue"] == 4)


def test_what_fails_now_is_tried_the_next_time(win, monkeypatch):  # noqa: F811
    open_local(win)
    win.thumbs._memory.clear()
    monkeypatch.setattr(win.thumbs, "fetch", lambda *a: 1 / 0)
    win.filter_colours()
    win.until(lambda: not win.counting.running)
    assert set(counted(win).values()) == {None}
    monkeypatch.undo()
    win._look_for_colours()
    win.until(lambda: win.colours.counts["blue"] == 4)


def test_a_file_that_changed_while_it_was_looked_at_waits(win):  # noqa: F811
    open_local(win)
    c = win._library()
    (i, version), *rest = c.without_colours(9)[0]
    c.set_colours([(colours.BITS["blue"], i, "1-1.0")])
    assert c.without_colours(9)[1] == 4
    c.set_colours([(colours.BITS["blue"], i, version)])
    assert c.without_colours(9)[1] == 3


def test_a_file_in_the_cloud_is_not_fetched(win, monkeypatch):  # noqa: F811
    open_local(win)
    real, away = os.stat, win.paths[0]

    def stat(path, *a, **k):
        s = real(path, *a, **k)
        if str(path) == away:
            return type("Stat", (), {"st_file_attributes": 0x400000, "st_size": s.st_size, "st_mtime": s.st_mtime})()
        return s
    monkeypatch.setattr("ui.colour_bar.os.stat", stat)
    monkeypatch.setattr(win.thumbs, "_dir", win.pictures.parent / "tomt")      # no small picture from before
    win.filter_colours()
    win.until(lambda: not win.counting.running and win.colours.counts["blue"] == 3)
    assert counted(win)[Path(away).name] is None


def test_the_word_alone_starts_the_search_for_colours(win):  # noqa: F811
    open_local(win)
    QTest.keyClicks(win.search, "farge:blå")
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 4)
    assert not win.colours.in_use and win.conf["colours"]
    win.search.setText("farge:rød")
    win._look_up()
    win.until(lambda: win.box.message.startswith("Fant ingen"))


def slowly(win, monkeypatch):
    """One batch for each picture, and a word after each."""
    monkeypatch.setattr("ui.colour_bar.COLOUR_BATCH", 1)
    monkeypatch.setattr("ui.colour_bar.COLOUR_TELL_S", 0)
    real, gate = win.thumbs.fetch, []

    def fetch(client, *a):
        while client is not win.client and not gate:
            time.sleep(.005)
        if client is not win.client:
            gate.pop()
        return real(client, *a)
    monkeypatch.setattr(win.thumbs, "fetch", fetch)
    return gate


def test_the_first_ones_come_at_once(win, monkeypatch):  # noqa: F811
    open_local(win)
    gate = slowly(win, monkeypatch)
    win.filter_colours()
    win.colours.choose("blue")
    win.until(lambda: "Ser etter farger" in win.box.message)
    gate.append(1)
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    gate += [1, 1, 1]
    win.until(lambda: len(win.box.loaded_assets()) == 4)


def test_what_is_chosen_is_not_disturbed_and_the_rest_comes_after(win, monkeypatch):  # noqa: F811
    open_local(win)
    gate = slowly(win, monkeypatch)
    win.filter_colours()
    win.colours.choose("blue")
    gate.append(1)
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    a = win.box.loaded_assets()[0]
    win.box.selected |= {a.id: a, "another": a}             # the user is choosing
    gate += [1, 1, 1]
    win.until(lambda: not win._seeking and win.colours.counts["blue"] == 4)
    assert len(win.box.loaded_assets()) == 1
    select(win, a)                                          # one is only where the user is, and stays chosen
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert list(win.box.selected) == [a.id]
    win.box.clear_selection()
    win.until(lambda: len(win.box.loaded_assets()) == 4)


def test_an_old_count_does_not_replace_a_newer(win, monkeypatch):  # noqa: F811
    open_local(win)
    win.filter_colours()
    win.until(lambda: win.colours.counts["blue"] == 4 and not win.counting.running)
    answers = []
    monkeypatch.setattr(win.tasks, "run", lambda work, done, *a, **k: answers.append((done, work())))
    win._count_colours()
    old = answers.pop()
    win._library().db.execute("UPDATE files SET colours = 0")
    win._count_colours()
    new = answers.pop()
    new[0](new[1])
    old[0](old[1])
    assert win.colours.counts["blue"] == 0
    monkeypatch.undo()


def test_two_colours_in_immich(win):  # noqa: F811
    in_immich(win)
    win.search.setText("farge:rød farge:blå")
    QTest.keyClick(win.search, Qt.Key.Key_Return)
    assert "én farge om gangen" in win._toast.text() and win.colours.colour == "red"


def test_a_month_without_the_colour_says_so(win):  # noqa: F811
    picture(win.pictures / "IMG_20220514_120000.jpg", "#dc1919")
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 5 and not win.finder.running)
    win.filter_colours()
    win.until(lambda: win.colours.counts["blue"] == 4)
    win.colours.choose("blue")
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win._go_to_month("2022")
    assert "denne fargen" in win._toast.text()


def test_the_chosen_colour_is_seen_when_there_is_no_room_for_the_word(win):  # noqa: F811
    seen = []
    for name in ("", "blue", "red", "mono"):
        win.colours.choose(name)
        for short in (False, True):
            win.colours.shorten(short)
            win.colours.resize(win.colours.sizeHint())
            seen.append(win.colours.grab().toImage())
    assert all(a != b for n, a in enumerate(seen) for b in seen[:n])
    win.colours.choose("")
