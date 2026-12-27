"""The user is somewhere in the library, choosing, writing or on the way back, while something else happens."""

import ctypes
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

import httpx
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCloseEvent, QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from core import config, settings
from core.api import ImmichClient, ImmichError
from core.catalog import ALWAYS
from core.problems import explain
from core.tone import Tone
from tests.memory import Memory
from tests.test_batch import answer, press
from tests.test_ui import app, wait  # noqa: F401
from tests.test_ui_local import picture, win  # noqa: F401
from ui import shell
from ui import window as window_module
from ui.batch import BatchDialog, RenameDialog

FOLDERS = ("Ferie", "202405"), ("Ferie", "202406"), ("Jul", "202312"), ("Jul", "202201")
TROMSO = "filter", {"city": "Tromsø"}, "Tromsø"


def quiet(w, s=.12):
    """Nothing is under way any more. The window must have had its turn some times too: on a busy computer the time passes
    while what has arrived still waits to be shown, and that may start more."""
    since, turns = [time.time()], [0]

    def still():
        busy = w._pause.isActive() or w.box._settle.isActive() or w.box._arrived.isActive() or any(t.pool.activeThreadCount() for t in (
            w.tasks, w.viewer.details, w.viewer.ahead._quiet, w.sizes.tasks, w.uploads.tasks))
        since[0], turns[0] = (time.time(), 0) if busy else (since[0], turns[0] + 1)
        return time.time() - since[0] > s and turns[0] > 8
    w.box.viewport().update()               # Windows may be slow to ask for it, and months are fetched when they are drawn
    w.until(still)


def ids(w) -> list[str]:
    return [a.id for a in w.box.loaded_assets()]


def choose(w, *wanted) -> None:
    w.box.selected.clear()
    w.box.selected |= {a.id: a for a in w.box.loaded_assets() if a.id in wanted}
    w.box._changed()


def source(w, name) -> None:
    w.tree.setCurrentItem(next(i for path, i in w.tree._all(w.tree.invisibleRootItem()) if path[-1] == name))
    quiet(w)


def search(w, words) -> None:
    w.search.setFocus()
    QTest.keyClicks(w.search, words)
    w.until(w._on_hits)
    quiet(w)


def look_at(w, pos) -> str:
    w.until(lambda: w.box._asset(*pos))             # fetched when that part of the list is drawn
    w.box.go_to(pos)
    w._open_viewer()
    w.until(lambda: w.viewer.info and w.viewer._plain is not None)
    quiet(w)
    return w.viewer.asset.id


def viewing(w) -> bool:
    return w.pages.currentWidget() is w.viewer


def said(w) -> str:
    return w._toast.property("whole") or ""


@pytest.fixture
def pc(win, monkeypatch):  # noqa: F811
    """Sixteen pictures in two folders."""
    w = win
    monkeypatch.setattr(window_module, "REDRAW_MS", 30)
    for p in w.paths:
        os.remove(p)
    w.paths = [picture(w.pictures / folder / f"IMG_{month}{10 + n}_120000.png") for folder, month in FOLDERS for n in range(4)]
    w._library().set_modes({str(w.pictures): "always"})
    w.open_source("local")
    w.until(lambda: len(ids(w)) == 16 and not w.finder.running)
    quiet(w)
    yield w
    w.viewer._set_tone(Tone())


@pytest.fixture
def immich(win, monkeypatch):  # noqa: F811
    w, fake = win, Memory()
    simple = w.fake
    monkeypatch.setattr(type(simple), "__call__", lambda _self, req: fake(req) if _self is simple else SIMPLE(_self, req))
    monkeypatch.setattr(window_module, "REDRAW_MS", 30)
    monkeypatch.setattr(window_module.credentials, "save_key", lambda *a: None)
    w.fake, w.conf["read_only"] = fake, False
    w.connect_to("http://immich.test", "k")
    w.until(lambda: len(ids(w)) == 20)
    quiet(w)
    yield w
    fake.delay = lambda *a: 0
    w.viewer._set_tone(Tone())


SIMPLE = Memory.__mro__[1].__call__


# ---- choosing pictures
def test_some_that_cannot_be_deleted_are_all_that_is_left_in_the_tray(pc, monkeypatch):
    w, real = pc, shell.recycle
    first = ids(w)[:4]
    choose(w, *first)
    w.hold()
    stuck = w.catalog.path(first[1])
    monkeypatch.setattr(w.catalog, "_recycle", lambda p: p != stuck and real(p))
    w.trash()
    quiet(w)
    assert "1 av 4 filer" in said(w) and list(w.held) == [first[1]] and len(ids(w)) == 13
    monkeypatch.setattr(w.catalog, "_recycle", real)
    w.trash()
    quiet(w)
    assert not os.path.exists(stuck) and not w.held and len(ids(w)) == 12


def test_new_files_show_when_one_is_chosen_and_wait_when_more_are(pc):
    w = pc
    one, two = ids(w)[:2]
    choose(w, one)
    picture(w.pictures / "Ferie" / "IMG_20250101_120000.png")
    w.find_pictures()
    w.until(lambda: len(ids(w)) == 17)
    assert list(w.box.selected) == [one]
    choose(w, one, two)
    picture(w.pictures / "Ferie" / "IMG_20250102_120000.png")
    w.find_pictures()
    w.until(lambda: not w.finder.running and w.catalog.total() == 18)
    quiet(w)
    assert len(ids(w)) == 17 and list(w.box.selected) == [one, two]
    w.box.clear_selection()
    w.until(lambda: len(ids(w)) == 18)


def test_an_upload_that_ends_leaves_what_is_chosen(immich):
    w = immich
    file = w.pictures.parent / "x.jpg"
    file.write_bytes(w.fake.jpeg)
    chosen = ids(w)[3:8]
    w.send_files([str(file)])
    choose(w, *chosen)
    w.until(lambda: any(i.startswith("new") for i in w.fake.all))
    quiet(w, .3)
    assert list(w.box.selected) == chosen and len(ids(w)) == 20
    w.box.clear_selection()
    w.until(lambda: len(ids(w)) == 21)


def test_the_arrows_go_on_from_where_a_picture_was_deleted(pc):
    w = pc
    w.zoom.setValue(300)
    w.resize(1000, 640)
    quiet(w)
    w.box.go_to((3, 1))
    there, after = ids(w)[13], ids(w)[14:16]
    assert list(w.box.selected) == [there]
    w.trash()
    quiet(w)
    assert there not in ids(w) and not w.box.selected
    QTest.keyClick(w.box, Qt.Key.Key_Right)
    assert list(w.box.selected)[0] in after and w.box.position()[0] == 3


def test_the_arrows_go_on_after_a_saved_copy(pc):
    w = pc
    w.zoom.setValue(300)
    w.resize(1000, 640)
    was = look_at(w, (3, 1))
    v = w.viewer
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    w.until(lambda: v._raw is not None)
    v._save_copy()
    w.until(lambda: not v._copies)
    v.leave()
    w.until(lambda: w.box.view_data.total == 17)
    quiet(w)
    assert w.box.find(was) == w.box.position() and w.box.position()[0] == 3
    QTest.keyClick(w.box, Qt.Key.Key_Right)
    assert w.box.position()[0] == 3


# ---- in the viewer
def test_the_keys_for_colours_ask_about_unsaved_edits(immich, monkeypatch):
    w, asked = immich, []
    look_at(w, (1, 0))
    v = w.viewer
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    assert v.unsaved
    monkeypatch.setattr(v, "may_close", lambda then: bool(asked.append(then)))
    w.filter_colours()
    assert len(asked) == 1 and viewing(w) and v.unsaved and not w.colours.in_use
    monkeypatch.undo()


@pytest.mark.parametrize("what", ["caption", "crop"])
def test_what_is_half_done_in_the_viewer_survives_a_turn_that_is_drawn_again(immich, what):
    w = immich
    look_at(w, (0, 0))
    v = w.viewer
    if what == "caption":
        v.caption.setFocus()
        QTest.keyClicks(v.caption, "Bestemor")
    else:
        v._set_editing(True)
        v.b_crop.click()
        w.until(lambda: v.canvas.crop is not None)
    assert v.half_done and not w._is_open({v.asset.id})
    w._turned(w.client, [v.asset])
    quiet(w, .2)
    assert v.caption.text() == "Bestemor" if what == "caption" else v.canvas.crop is not None
    if what == "crop":
        v._set_editing(False)


def test_undo_never_reaches_past_what_was_saved_in_the_viewer(pc, monkeypatch):
    w = pc
    choose(w, *ids(w)[:3])
    answer(monkeypatch, RenameDialog, lambda d: d.name.setText("Sommer"))
    w.rename_files()
    w.until(lambda: w._regret)
    quiet(w)
    w._end_toast()
    look_at(w, (3, 3))
    v = w.viewer
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    w.until(lambda: v._raw is not None)
    v._save_copy()
    w.until(lambda: not v._copies)
    v.leave()
    quiet(w)
    w.regret()
    quiet(w)
    assert len(list(w.pictures.rglob("Sommer*"))) == 3 and len(list(w.pictures.rglob("*(redigert)*"))) == 1


def test_pictures_are_never_swapped_under_the_viewer(immich):
    w = immich
    source(w, "Tur")
    before = ids(w)
    w.fake.delay = lambda _m, path: .3 if path == "/timeline/buckets" else 0
    w.refresh()
    w.until(lambda: w._on_way)                                  # the sources have come, and the album is on its way
    shown = w.box.view_data
    was = look_at(w, (0, 1))
    quiet(w, .4)
    assert w.box.view_data is shown and w.viewer.asset.id == was
    w.viewer.step(1)
    assert w.viewer.asset.id == before[before.index(was) + 1]


# ---- the way back
def test_the_place_is_kept_also_when_something_was_starred(pc):
    w = pc
    w.zoom.setValue(300)
    w.resize(1000, 640)
    quiet(w)
    bar = w.box.verticalScrollBar()
    bar.setValue(bar.maximum())
    place = w.box.place()
    search(w, "ferie")
    choose(w, ids(w)[0])
    w.star()
    quiet(w)
    w._drop_search()
    quiet(w)
    assert w.view_title.text() == "Alle bilder" and place[0].startswith("2022") and w.box.place()[:2] == pytest.approx(place[:2])


@pytest.mark.parametrize("where", ["Alle bilder", "Tur"])
def test_the_picture_opens_again_on_the_way_back(immich, where):
    w = immich
    source(w, where)
    was = look_at(w, (2, 1))
    w.viewer._follow(TROMSO)
    quiet(w)
    assert w.view_title.text() == "Tromsø" and {i[:7] for i in ids(w)} == {"2026-11"}
    choose(w, ids(w)[0])
    w.star()
    quiet(w)
    w.b_back.click()
    w.until(lambda: viewing(w))
    assert w.viewer.asset.id == was and w.view_title.text() == where


def test_a_date_leaves_the_album_or_person_one_came_from(immich):
    w = immich
    source(w, "Tur")
    was = look_at(w, (2, 1))
    w.viewer._follow(("day", w.viewer.asset.taken[:10], "En dag"))
    quiet(w)
    assert w.view_title.text() != "Tur" and not w.b_back.isHidden()
    w.b_back.click()
    quiet(w)
    assert not viewing(w) and w.view_title.text() == "Alle bilder" and w.b_back.isHidden()
    assert w.box.find(was) == w.box.position() and w.tree.currentItem().text(0) == "Alle bilder"


def test_an_album_has_what_was_put_in_it_meanwhile(immich, monkeypatch):
    w = immich
    source(w, "Tur")
    look_at(w, (0, 0))
    w.viewer._follow(TROMSO)
    quiet(w)
    w.box.select_all()
    monkeypatch.setattr(window_module, "pick", lambda *a: ("Tur", True))
    w.add_to_album()
    quiet(w)
    w.b_back.click()
    w.until(lambda: viewing(w))
    w.viewer.leave()
    quiet(w)
    assert set(ids(w)) == w.fake.in_album["A1"][1] and w.view_count.text() == f"{len(ids(w))} bilder"


@pytest.mark.parametrize("page", ["people", "duplicates"])
def test_back_to_the_page_one_came_from(immich, page):
    w = immich
    getattr(w, f"_show_{page}")()
    here = w.middle.currentWidget()
    w._visit("x.jpg", lambda: window_module.timeline_view(w.client, "x.jpg", albumId="A1"), None)
    quiet(w)
    assert w.middle.currentWidget() is w.library
    w.b_back.click()
    quiet(w)
    assert w.middle.currentWidget() is here


def test_searches_inside_each_other_lead_back_one_at_a_time(pc):
    w = pc
    search(w, "ferie")
    look_at(w, (0, 0))
    w.viewer._follow(("day", "2024-06-13", "13. juni 2024"))
    quiet(w)
    day = w.view_title.text()
    search(w, "2022")
    w._drop_search()
    quiet(w)
    assert w.view_title.text() == day and not w.search.text() and not w._on_hits()
    w.b_back.click()
    quiet(w)
    if viewing(w):
        w.viewer.leave()
        quiet(w)
    assert w._on_hits() and w.search.text() == "ferie" and len(ids(w)) == 8
    w._leave_hits()
    quiet(w)
    assert w.view_title.text() == "Alle bilder" and w.b_back.isHidden() and len(ids(w)) == 16


def test_a_new_search_while_the_folder_is_on_its_way(pc, monkeypatch):
    w, real = pc, pc.catalog.buckets
    source(w, "Ferie")
    search(w, "2024")
    choose(w, ids(w)[0])
    w.star()
    quiet(w)
    monkeypatch.setattr(w.catalog, "buckets", lambda *a, **k: (time.sleep(.3), real(*a, **k))[1])
    w._drop_search()
    wait(30)
    search(w, "2022")
    w._drop_search()
    quiet(w)
    assert w.view_title.text() == "Ferie" and len(ids(w)) == 8 and w._spec[:2] == ("timeline", "Ferie")


# ---- two things at once
def test_what_was_asked_for_comes_also_when_something_is_deleted_right_after(immich):
    w = immich
    w.fake.add("ny", "2026-12-29T10:00:00")
    w.fake.delay = lambda _m, path: .2 if path == "/timeline/buckets" else 0
    w.refresh()
    gone = ids(w)[4]
    choose(w, gone)
    w.trash()
    quiet(w, .4)
    assert "ny" in ids(w) and gone not in ids(w) and len(ids(w)) == 20


def test_a_star_set_while_the_pictures_are_fetched_again(immich):
    w = immich
    look_at(w, (0, 0))
    w.viewer._follow(TROMSO)
    quiet(w)
    wanted = ids(w)[1]
    w.fake.delay = lambda _m, path: (.3,) if path == "/search/metadata" else 0        # the answer was made before the star
    w.refresh()
    w.until(lambda: w._on_way)
    wait(100)
    choose(w, wanted)
    w.star()
    quiet(w, .4)
    assert w.fake.star(wanted) and next(a for a in w.box.loaded_assets() if a.id == wanted).favorite


# ---- connecting, starting and closing
def test_a_wrong_address_or_key_is_explained(immich):
    w = immich
    w.fake.page = True
    w.connect_to("http://immich.test", "k")
    w.until(lambda: "ikke Immich" in w.box.message)
    dialog = window_module.ConnectDialog("http://immich.test", w)
    dialog.key.setText("abc…")
    dialog._check()
    assert dialog.problem.text() and dialog.result() == 0
    dialog.deleteLater()


@pytest.mark.parametrize("exc", [json.JSONDecodeError("Expecting value", "<html>", 0), KeyError("assets"), MemoryError(),
                                 sqlite3.DatabaseError("database disk image is malformed"), ctypes.WinError(1117), ctypes.WinError(1392),
                                 sqlite3.OperationalError("attempt to write a readonly database")])
def test_nothing_is_said_in_english_only(exc):
    text = explain(exc)
    assert text[0].islower() or any(w in text for w in ("ikke", "skadet"))
    assert explain(ImmichError("Får ikke svar.")) == "Får ikke svar."


def test_settings_that_cannot_be_written_stop_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    assert settings.save(settings.load() | {"cell": 111})
    monkeypatch.setattr(settings.os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError(13, "in use")))
    assert settings.save(settings.load() | {"cell": 222}) is False
    monkeypatch.undo()
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    assert settings.load()["cell"] == 111


def test_the_lock_holds_although_it_cannot_be_remembered(immich, monkeypatch):
    w = immich

    def fails(_conf):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(settings, "save", fails)
    with pytest.raises(OSError):
        w._toggle_read_only(True)
    assert w.immich.read_only and w.locked
    monkeypatch.undo()


def test_the_window_closes_whatever_fails(pc, monkeypatch):
    def fails(_conf):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(settings, "save", fails)
    e = QCloseEvent()
    with pytest.raises(OSError):
        pc.closeEvent(e)
    assert e.isAccepted() and pc.isHidden()
    monkeypatch.undo()


def test_a_library_in_use_does_not_stop_the_window(win, monkeypatch):  # noqa: F811
    w, real, calls = win, window_module.Catalog, []

    def busy(*a):
        calls.append(1)
        time.sleep(.3)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*a)
    monkeypatch.setattr(window_module, "Catalog", busy)
    began = time.time()
    w.open_source("local")
    assert time.time() - began < .2                             # it is opened behind the window
    w.until(lambda: "Trykk F5" in w.box.message)
    assert "Kunne ikke åpne biblioteket" in w.box.message and w.catalog is None
    monkeypatch.setattr(w, "_ask_folders", lambda then: calls.append("asked"))
    w.refresh()
    w.until(lambda: "asked" in calls)
    assert w.catalog


def test_a_window_that_is_closed_asks_about_nothing(win, monkeypatch):  # noqa: F811
    w, real, asked = win, window_module.Catalog, []
    monkeypatch.setattr(window_module, "Catalog", lambda *a: (time.sleep(.2), real(*a))[1])
    monkeypatch.setattr(w, "_ask_folders", asked.append)
    w.open_source("local")
    w.close()
    wait(300)
    assert not asked


def test_the_window_fits_the_screen_and_remembers_its_place(pc, monkeypatch):
    w = pc
    room = w.screen().availableGeometry()
    monkeypatch.setattr(window_module, "WINDOW", (room.width() + 400, room.height() + 400))
    w.conf["window"] = ""
    w._take_place()
    assert w.width() <= room.width() and w.height() <= room.height() and w.windowState() & Qt.WindowState.WindowMaximized
    w.setWindowState(Qt.WindowState.WindowNoState)
    w.setGeometry(60, 70, 1010, 660)
    w.conf["window"] = bytes(w.saveGeometry().toBase64()).decode()
    w.setGeometry(0, 40, 1200, 700)
    w._take_place()
    assert (w.width(), w.height()) == (1010, 660)


def test_a_server_that_disappears_is_not_asked_about_the_rest(immich, monkeypatch):
    w, asked = immich, []
    choose(w, *ids(w)[:12])

    def gone(_method, path):
        if path.endswith("/edits"):
            asked.append(path)
            time.sleep(.05)
            raise httpx.ConnectError("down")
        return False
    w.fake.broken = gone
    told = []
    monkeypatch.setattr(w, "_report", lambda *a: told.append(a))
    answer(monkeypatch, BatchDialog, lambda d: d.b_left.click())
    w.edit_many()
    quiet(w, .3)
    failed = len(told[0][2])
    assert told[0][1] == f"Endret 0 av 12 bilder. {12 - failed} bilder ble ikke prøvd, fordi serveren ikke svarer."
    assert 0 < len(set(asked)) < 12 and not any(a["edits"] for a in w.fake.all.values())


def test_escape_among_the_hits(pc):
    search(pc, "ferie")
    press(pc, Qt.Key.Key_Escape)
    quiet(pc)
    assert pc.view_title.text() == "Alle bilder" and len(ids(pc)) == 16


def test_files_that_wait_are_sent_also_when_their_folder_leaves_the_library(pc, monkeypatch):
    w, c, go, sent = pc, pc.client, threading.Event(), []
    for i in ids(w):
        c.update_assets([i], description="Bestemor")

    def upload(_self, name, _fh, _mime, _created, _sha, notes=None):
        go.wait(20)
        sent.append(b"Bestemor" in notes)
        return {"id": f"x-{name}", "status": "created"}
    monkeypatch.setattr(ImmichClient, "upload_asset", upload)
    w.conf["server"], w.conf["read_only"] = "http://immich.test", False
    choose(w, *ids(w))
    w.upload_tray()
    w.until(lambda: w.uploads._sending == config.UPLOADS_AT_ONCE)
    c.set_modes({})
    go.set()
    w.until(lambda: not w.uploads.left)
    assert w.uploads.title.text() == "16 lastet opp" and sent == [True] * 16


def test_files_that_wait_to_be_uploaded_can_get_new_names(pc, monkeypatch):
    w, c, go, sent = pc, pc.client, threading.Event(), {}
    for i in ids(w):
        c.update_assets([i], description=f"tekst {i}")

    def upload(_self, name, fh, _mime, _created, _sha, notes=None):
        go.wait(20)
        i = c.at(fh.name)
        sent[i] = name == Path(c.path(i)).name and f"tekst {i}".encode() in notes
        return {"id": f"x-{i}", "status": "created"}
    monkeypatch.setattr(ImmichClient, "upload_asset", upload)
    every = ids(w)
    w.conf["server"], w.conf["read_only"] = "http://immich.test", False
    choose(w, *every)
    w.upload_tray()
    w.until(lambda: w.uploads._sending == config.UPLOADS_AT_ONCE)
    waiting = [f.here[1] for f in w.uploads.files if f.state == "waiting"]
    places = [c.path(i) for i in waiting]
    c.rename(list(zip(waiting, places[1:] + places[:1])))       # every one of them gets the name of the next
    go.set()
    w.until(lambda: not w.uploads.left)
    assert sorted(sent) == sorted(every) and all(sent.values()) and w.uploads.title.text() == "16 lastet opp"
    assert [f.path.name for f in w.uploads.files] == [Path(c.path(f.here[1])).name for f in w.uploads.files]


def mouse_back(w, window=None) -> None:
    """The button on the side of the mouse, the way Windows sends it: to the window, not to a widget."""
    window = window or w.windowHandle()
    QTest.mouseClick(window, Qt.MouseButton.BackButton, Qt.KeyboardModifier.NoModifier, QPoint(window.width() // 2, window.height() // 2))


def test_the_mouse_goes_back_through_the_sources(immich):
    w = immich
    source(w, "Tur")
    was = look_at(w, (2, 1))
    w.viewer._follow(TROMSO)
    quiet(w)
    source(w, "Alle bilder")
    w._show_people()
    mouse_back(w)                               # to Tromsø, which one came to from a picture
    quiet(w)
    assert w.view_title.text() == "Tromsø" and not w.b_back.isHidden() and not w.box.selected
    mouse_back(w)
    w.until(lambda: viewing(w))
    assert w.viewer.asset.id == was and w.view_title.text() == "Tur"
    w.viewer._set_editing(True)
    mouse_back(w)
    assert viewing(w) and not w.viewer.editing
    mouse_back(w)
    assert not viewing(w) and w.view_title.text() == "Tur"
    mouse_back(w)
    quiet(w)
    assert w.view_title.text() == "Alle bilder" and w.tree.currentItem().text(0) == "Alle bilder"
    mouse_back(w)                               # nothing before this
    quiet(w)
    assert w.view_title.text() == "Alle bilder" and not w._trail


def test_the_mouse_does_not_go_back_to_the_other_library(immich):
    w = immich
    source(w, "Tur")
    assert w._trail
    w._library().set_modes({str(w.pictures): ALWAYS})
    w.open_source("local")
    w.until(lambda: w.local and w.box.view_data)
    assert not w._trail


def test_two_quick_presses_are_two_steps(immich):
    w, steps = immich, []
    w._mouse._back = lambda: steps.append(1)
    mouse_back(w)
    mouse_back(w)                               # Qt makes a double-click of this one
    assert len(steps) == 2


def test_the_mouse_goes_back_from_a_window_inside_the_window(immich):
    """As a video has, and the bars in full screen."""
    w, steps = immich, []
    w._mouse._back = lambda: steps.append(1)
    inside = QWidget(w.root)
    inside.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
    inside.resize(50, 50)
    inside.show()
    own = inside.windowHandle()
    assert isinstance(own, QWindow) and own is not w.windowHandle()
    mouse_back(w, own)
    assert steps == [1]


def test_the_mouse_goes_back_from_a_search_in_immich(immich):
    w = immich
    source(w, "Alle bilder")
    source(w, "Tur")
    for words in ("strand", "fjell"):
        w.search.setText(words)
        w._search()
        quiet(w)
    mouse_back(w)
    quiet(w)
    assert w.search.text() == "strand" and w.view_title.text() == "Søk: strand"
    mouse_back(w)
    quiet(w)
    assert w.view_title.text() == "Tur" and not w.search.text()


def test_the_mouse_goes_back_from_the_bars_and_the_video(immich):
    w, steps = immich, []
    source(w, "Alle bilder")
    look_at(w, (0, 0))
    v = w.viewer
    v._plain_video()                            # the one that is used when the graphics card cannot be
    v.video.winId()                             # it gets its own when a video plays
    v.toggle_full()
    w.until(lambda: v.full.on)
    quiet(w)
    w._mouse._back = lambda: steps.append(1)
    inside = w.windowHandle().findChildren(QWindow)
    assert len(inside) >= 2
    for window in inside:
        window.resize(max(window.width(), 9), max(window.height(), 9))
        mouse_back(w, window)
    print("vinduer", len(inside))
    assert len(steps) == len(inside)
    v.leave_full()
