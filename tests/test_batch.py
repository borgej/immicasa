"""The same change to many pictures, and new names for many files."""

import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from core import rename
from core.catalog import ident
from core.edits import Edits
from core.language import tr
from core.library import Asset
from core.problems import explain
from core.api import ImmichError
from core.rename import Folders, Wish, plan
from core.tone import Tone
from tests.test_ui import app, wait  # noqa: F401
from tests.test_ui_local import names, open_local, win  # noqa: F401
from ui import batch
from ui import window as window_module
from ui.batch import BatchDialog, Recipe, RenameDialog, spread


def answer(monkeypatch, kind, do, yes=1):
    """The dialog opens, and the user does something in it."""
    seen = []

    def run(self):
        seen.append(self)
        do(self)
        return yes
    monkeypatch.setattr(kind, "exec", run)
    return seen


def copies(d):
    d.look.setCurrentIndex(1)
    d.where.setCurrentIndex(1)


def pick(win, count=None):
    if count is None:
        win.box.select_all()
    else:
        win.box.selected.clear()
        for a in win.box.loaded_assets()[:count]:
            win.box.selected[a.id] = a
        win.box._changed()


def press(win, key, modifiers=Qt.KeyboardModifier.NoModifier):
    """A shortcut only works in the window in front."""
    win.activateWindow()
    win.box.setFocus()
    win.until(win.isActiveWindow)
    wait(50)
    QTest.keyClick(win.box, key, modifiers)


def test_a_few_from_all_over():
    assert spread([1, 2], 4) == [1, 2] and spread(list(range(10)), 4) == [0, 3, 6, 9]


def test_many_pictures_become_copies(win, monkeypatch):  # noqa: F811
    open_local(win)
    before = {p: Path(p).read_bytes() for p in win.paths}
    pick(win)

    def do(d):
        assert not d.ok.isEnabled()                         # nothing chosen yet
        win.until(lambda: all(pm is not None for pm in d.samples.before))
        d.b_right.click()
        d.where.setCurrentIndex(1)
        d.look.setCurrentIndex(d.look.findData("bw"))
        d.auto.setCurrentIndex(d.auto.findData("lucky"))
        win.until(lambda: all(pm is not None for pm in d.samples.after))
        assert d.samples.after[0].width() == d.samples.before[0].height()
        assert d.ok.isEnabled() and d.ok.text() == "&Lagre 4 kopier" and "urørt" in d.note.text()
        assert not d.look.itemIcon(3).isNull()
    answer(monkeypatch, BatchDialog, do)
    win.edit_many()
    win.until(lambda: win.box.view_data.total == 8)
    assert {p: Path(p).read_bytes() for p in win.paths} == before
    copy = QImage(str(win.pictures / "Ferie" / "IMG_20240510_120000 (redigert).jpg"))
    whole = QImage(win.paths[0])
    assert (copy.width(), copy.height()) == (whole.height(), whole.width())
    c = copy.pixelColor(20, 20)
    assert abs(c.red() - c.blue()) < 4 and win._toast.text() == "Lagret 4 nye kopier. Originalene er urørt."


def test_one_that_cannot_be_read_does_not_stop_the_others(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win)
    Path(win.paths[1]).write_bytes(b"not a picture")
    told = []
    monkeypatch.setattr(win, "_report", lambda *a: told.append(a))
    answer(monkeypatch, BatchDialog, copies)
    win.edit_many()
    win.until(lambda: told)
    assert told[0][1] == "Endret 3 av 4 bilder." and len(told[0][2]) == 1
    win.until(lambda: win.box.view_data.total == 7)


def test_a_cancelled_dialog_and_a_cancelled_job(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win)
    answer(monkeypatch, BatchDialog, lambda d: d.look.setCurrentIndex(1), yes=0)
    win.edit_many()
    assert len(list((win.pictures / "Ferie").iterdir())) == 3
    stop = threading.Event()
    stop.set()
    r = batch.carry_out(win.client, win.box.loaded_assets(), Recipe(90), lambda *a: None, stop)
    assert not r.done and not r.errors and len(list((win.pictures / "Ferie").iterdir())) == 3


def test_those_that_wait_for_room_are_stopped_too(win, monkeypatch):  # noqa: F811
    open_local(win)
    stop, made, real = threading.Event(), [], batch.render.save_copy
    monkeypatch.setattr(batch.config, "BATCH_PIXELS", 1)                    # one at a time
    monkeypatch.setattr(batch.render, "save_copy", lambda *a: (made.append(1), stop.set(), real(*a))[2])
    r = batch.carry_out(win.client, win.box.loaded_assets(), Recipe(90, Tone(look="bw"), over=False), lambda *a: None, stop)
    assert len(made) == len(r.done) == 1 and not r.errors


def test_copies_there_were_from_before_are_not_called_new(win, monkeypatch):  # noqa: F811
    open_local(win)
    answer(monkeypatch, BatchDialog, copies)
    for count, said, total in ((2, "Lagret 2 nye kopier. Originalene er urørt.", 6), (2, "Begge kopiene fantes fra før.", 6)):
        choose_first(win, count)
        win.edit_many()
        win.until(lambda: win._toast.text() == said)
        win.until(lambda: win.box.view_data.total == total)
    assert win._copies(2, 1, 0) == "Lagret 2 nye kopier, og 1 fantes fra før. Originalene er urørt."


def test_a_copy_without_its_album_is_told_about(win, monkeypatch):  # noqa: F811
    open_local(win)
    told = []

    def refuse(*_a, **_k):
        raise ImmichError("opptatt")
    monkeypatch.setattr(win.client, "copy_details", refuse)
    monkeypatch.setattr(win, "_report", lambda *a: told.append(a))
    answer(monkeypatch, BatchDialog, copies)
    choose_first(win, 2)
    win.edit_many()
    win.until(lambda: told)
    assert told[0][1].startswith("Endret 2 av 2 bilder. På noen av kopiene fulgte ikke album") and told[0][2] == [] and len(told[0][3]) == 2


def choose_first(win, count):
    """The originals only: a copy has another name."""
    win.until(lambda: len(win.box.loaded_assets()) == win.box.view_data.total)
    win.box.selected.clear()
    win.box.selected.update([(a.id, a) for a in win.box.loaded_assets() if "redigert" not in win.catalog.path(a.id)][:count])
    win.box._changed()


def test_one_picture_opens_where_it_can_be_edited(win):  # noqa: F811
    open_local(win)
    pick(win, 1)
    win.edit_many()
    assert win.pages.currentWidget() is win.viewer and win.viewer.editing
    win.until(lambda: win.viewer.info and win.viewer.b_crop.isEnabled())


def test_light_and_effect_from_one_picture_to_others(win, monkeypatch):  # noqa: F811
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None and v.info)
    v.toggle_editing()
    assert not v.b_carry.isEnabled()
    v._change_tone(Tone(brightness=20, straighten=5, look="sepia", strength=60))
    v._auto("lucky")
    assert v.b_carry.isEnabled()
    v.b_carry.click()
    name, tone = win._carried
    assert name == v.info["originalFileName"] and tone == Tone(brightness=20, look="sepia", strength=60, auto="lucky")
    v._original()
    v.leave()
    pick(win)

    def do(d):
        assert d.use.isChecked() and d.recipe.tone == tone and d.strength.value() == 60 and d.auto.currentData() == "lucky"
        d.use.setChecked(False)
        assert d.recipe == Recipe() and not d.ok.isEnabled()
        d.use.setChecked(True)
        d.look.setCurrentIndex(0)
        assert d.recipe.tone == Tone(brightness=20, auto="lucky")
    answer(monkeypatch, BatchDialog, do, yes=0)
    win.edit_many()


def immich(win, monkeypatch, edited=()):
    """The library in Immich, unlocked."""
    win.conf["read_only"] = False
    win.connect_to("http://immich.test", "k")
    win.until(lambda: win.box.loaded_assets() and not win.locked)
    win.fake.asset = {"exifInfo": {"exifImageWidth": 400, "exifImageHeight": 300}}
    monkeypatch.setattr(window_module, "REDRAW_MS", 0)


def test_a_turn_in_immich_stays_on_the_picture_and_can_be_undone(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    pick(win, 3)
    ids = {a.id for a in win.tray()}

    def do(d):
        d.b_left.click()
        assert d.ok.text() == "&Lagre roteringen" and "kan angre" in d.note.text()
    answer(monkeypatch, BatchDialog, do)
    win.edit_many()
    win.until(lambda: win._regret)
    asked = [w for w in win.fake.writes if w[1].endswith("/edits")]
    assert {w[1].split("/")[2] for w in asked} == ids and not win.fake.uploads
    assert all(w[0] == "PUT" and w[2] == {"edits": [{"action": "rotate", "parameters": {"angle": 270}}]} for w in asked)
    assert win._b_regret.isVisible() and win._toast.geometry().contains(win._b_regret.geometry())
    win.fake.writes.clear()
    win._b_regret.click()
    win.until(lambda: len(win.fake.writes) == 3)
    assert {(w[0], w[1].split("/")[2]) for w in win.fake.writes} == {("DELETE", i) for i in ids}
    win.until(lambda: win._toast.text() == "Bildene er som før.")
    assert win._regret is None and not win._b_regret.isVisible()


def test_an_effect_in_immich_becomes_copies(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    pick(win, 2)
    answer(monkeypatch, BatchDialog, copies)
    win.edit_many()
    win.until(lambda: len(win.fake.uploads) == 2)
    assert not [w for w in win.fake.writes if w[1].endswith("/edits")]


def test_an_effect_in_the_place_of_the_pictures_in_immich(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    pick(win, 1)
    answer(monkeypatch, BatchDialog, lambda d: d.look.setCurrentIndex(1))
    old = win.tray()[0].id
    r = batch.carry_out(win.client, win.tray(), Recipe(tone=Tone(look="bw")), lambda *a: None, threading.Event())
    win._replaced(win.client, r.over)
    assert [w[0] for w in win.fake.writes][-1] == "DELETE" and win.fake.writes[-1][2]["ids"] == [old]
    assert win.box.find("new") and not win.box.find(old) and [a.id for a in win.tray()] == ["new"]


def test_light_on_the_files_themselves(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win)
    before = {p: Path(p).read_bytes() for p in win.paths}
    keys = {a.id: a.cache_key for a in win.box.loaded_assets()}

    def do(d):
        d.look.setCurrentIndex(d.look.findData("sepia"))
        assert d.ok.text() == "&Lagre på 4 bilder" and "tas vare på" in d.note.text()
    answer(monkeypatch, BatchDialog, do)
    win.edit_many()
    win.until(lambda: win._toast.text() == "Lagret 4 bilder. Originalene er tatt vare på.")
    assert all(Path(p).read_bytes() != b for p, b in before.items()) and win.box.view_data.total == 4
    assert all(a.cache_key != keys[a.id] for a in win.box.loaded_assets())
    for p in win.paths:
        win.client.bring_back(win.client.at(p))
    assert {p: Path(p).read_bytes() for p in win.paths} == before


def asked(monkeypatch, answer):
    """The question about saving, answered. What it said."""
    from PySide6.QtWidgets import QMessageBox
    from ui.glass import Message
    said = []

    def run(self):
        said.append((self.text(), {b.text() for b in self.buttons()}))
        return getattr(QMessageBox.StandardButton, answer)
    monkeypatch.setattr(Message, "exec", run)
    return said


def test_turned_from_the_wall_and_saved_on_the_picture(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win, 1)
    said, (one,) = asked(monkeypatch, "Cancel"), win.tray()
    path = Path(win.client.path(one.id))
    before, was = path.read_bytes(), {p: Path(p).read_bytes() for p in win.paths}
    size = win.client.asset(one.id)["exifInfo"]["exifImageWidth"], win.client.asset(one.id)["exifInfo"]["exifImageHeight"]
    win.turn(90)
    assert said[0][1] == {"&Lagre", "Lagre &som kopi", "&Avbryt"} and "originalen" in said[0][0]
    wait(50)
    assert path.read_bytes() == before
    asked(monkeypatch, "Save")
    win.turn(90)
    win.until(lambda: win._toast.text() == "Lagret. Originalen er tatt vare på.")
    now = win.client.asset(one.id)["exifInfo"]
    assert path.read_bytes() != before and (now["exifImageHeight"], now["exifImageWidth"]) == size
    win.client.bring_back(one.id)
    assert {p: Path(p).read_bytes() for p in win.paths} == was


def test_turned_from_the_wall_as_a_copy(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win, 1)
    asked(monkeypatch, "SaveAll")
    was = {p: Path(p).read_bytes() for p in win.paths}
    win.turn(270)
    win.until(lambda: win._toast.text() == "Lagret 1 ny kopi. Originalen er urørt.")
    assert {p: Path(p).read_bytes() for p in win.paths} == was
    win.until(lambda: win.box.view_data.total == len(win.paths) + 1)


def test_turned_from_the_wall_in_immich(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    pick(win, 2)
    said = asked(monkeypatch, "Save")
    win.turn(270)
    win.until(lambda: win._regret)
    edits = [w for w in win.fake.writes if w[1].endswith("/edits")]
    assert len(edits) == 2 and all(w[2]["edits"][0]["parameters"]["angle"] == 270 for w in edits) and "Originalene beholdes i Immich." in said[0][0]
    win.conf["read_only"] = True
    win.turn(90)
    assert len(said) == 1


def test_the_date_of_many_from_the_same_place(win, monkeypatch):  # noqa: F811
    from datetime import datetime
    from ui.moment import MomentDialog
    open_local(win)
    pick(win)
    ids = [a.id for a in win.tray()]

    def do(d):
        d.b_right.click()
        assert not d.b_when.isEnabled()         # there is something to save
        d.b_left.click()
        d.b_when.click()
    answer(monkeypatch, BatchDialog, do, yes=0)

    def when(d):
        d.alike.setChecked(True)
        d.day.setDate(d.day.date().addYears(-30))
        to.append(d.moment)
    to = []
    answer(monkeypatch, MomentDialog, when)
    win.edit_many()
    win.until(lambda: "Datoen er endret" in win._toast.text())
    assert len(ids) == 4 and {datetime.fromisoformat(m).replace(tzinfo=None) for m in win.client.moments_of(ids).values()} == set(to)


def test_nothing_happens_when_locked(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    win.conf["read_only"] = True
    seen = answer(monkeypatch, BatchDialog, lambda d: None)
    pick(win, 2)
    assert not win.b_many.isEnabled()
    win.edit_many()
    assert not seen and not win.fake.writes


def test_a_turn_can_be_undone_also_when_some_failed(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    told = []
    monkeypatch.setattr(win, "_report", lambda *a: told.append(a))
    answer(monkeypatch, BatchDialog, lambda d: d.b_left.click())
    pick(win, 2)
    win.edit_many()
    win.until(lambda: win._regret)
    items = win.box.loaded_assets()[2:5]
    win.box.selected.clear()
    win.box.selected.update({a.id: a for a in items})
    win.box._changed()
    win.fake.refuse = (f"/assets/{items[0].id}/edits",)
    win.edit_many()
    win.until(lambda: told)
    assert told[0][1] == "Endret 2 av 3 bilder."
    win.fake.writes.clear()
    win.regret()
    win.until(lambda: len(win.fake.writes) == 2)
    assert {w[1].split("/")[2] for w in win.fake.writes} == {a.id for a in items[1:]}


class Server:
    """Edits for each picture; says stop after `stops` of them."""

    def __init__(self, edits, stops=99):
        self.kept, self.stops, self.saved, self.stop = dict(edits), stops, [], threading.Event()

    def asset(self, i):
        return {"originalFileName": f"{i}.jpg", "isEdited": bool(self.kept[i]), "width": 400, "height": 300}

    def edits(self, i): return self.kept[i]

    def set_edits(self, i, edits):
        self.kept[i] = edits
        self.saved.append(i)
        if len(self.saved) == self.stops:
            self.stop.set()


TURNED = [{"action": "rotate", "parameters": {"angle": 90}}]
CROP = {"action": "crop", "parameters": {"x": 0, "y": 0, "width": 200, "height": 300}}


def test_undoing_can_be_stopped_and_taken_up_again():
    server = Server({str(n): TURNED for n in range(5)}, stops=2)
    before = [batch.Turn(Asset(str(n), "2024-05-10T10:00:00"), [], 90) for n in range(5)]
    r = batch.take_back(server, before, lambda *a: None, server.stop)
    assert [a.id for a in r.done] == ["0", "1"] and r.before == before[2:]
    assert len(batch.take_back(server, r.before, lambda *a: None, threading.Event()).done) == 3
    assert not any(server.kept.values())


@pytest.mark.parametrize("before, now, after", [
    ([], TURNED, []), ([CROP], [CROP, *TURNED], [CROP]),
    ([], [CROP, *TURNED], [CROP]),                                              # cropped since
    ([], [], None),                                                             # taken back already
    ([], [{"action": "rotate", "parameters": {"angle": 180}}], TURNED)])        # turned once more since
def test_only_the_turn_is_undone(before, now, after):
    server = Server({"a": now})
    batch.take_back(server, [batch.Turn(Asset("a", "2024-05-10T10:00:00"), before, 90)], lambda *a: None, threading.Event())
    assert server.kept["a"] == (now if after is None else after) and len(server.saved) == (after is not None)


def turn_two(win, monkeypatch):
    immich(win, monkeypatch)
    pick(win, 2)
    answer(monkeypatch, BatchDialog, lambda d: d.b_left.click())
    win.edit_many()
    win.until(lambda: win._regret)
    return [a.id for a in win.tray()]


def test_an_undo_that_is_refused_can_be_tried_again(win, monkeypatch):  # noqa: F811
    ids = turn_two(win, monkeypatch)
    win.conf["read_only"] = win.immich.read_only = True
    win.regret()
    assert "Skrivebeskyttet" in win._toast.text() and win._b_regret.isVisible()
    win.conf["read_only"] = win.immich.read_only = False
    win.regret()
    win.until(lambda: win._toast.text() == "Bildene er som før.")
    assert [win.fake.edited[i] for i in ids] == [[], []]


def test_an_open_picture_hears_that_its_turn_was_undone(win, monkeypatch):  # noqa: F811
    ids = turn_two(win, monkeypatch)
    win.box.go_to(win.box.find(ids[0]))
    win._open_viewer()
    win.until(lambda: win.viewer.saved.angle == 270)
    win.regret()
    win.until(lambda: win.viewer.saved.angle == 0 and win.viewer.info)
    assert not win.viewer.unsaved


def test_one_picture_that_does_not_answer_does_not_stop_the_others(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    a, b = win.box.loaded_assets()[:2]
    real = win.client.asset
    monkeypatch.setattr(win.client, "asset", lambda i: 1 / 0 if i == a.id else real(i))
    win.fake.asset = {"thumbhash": "NEW", "width": 300, "height": 400}
    win._picture_changed(a, b)
    win.until(lambda: b.thumbhash == "NEW")
    assert a.thumbhash is None


def test_turned_in_an_album_is_turned_everywhere(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    everything = win._all
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Tur", album_id="x"), "Tur")
    win.until(lambda: win.box.view_data is not everything and win.box.loaded_assets())
    win.fake.asset = {"thumbhash": "NEW", "width": 300, "height": 400}
    win._picture_changed(win.box.loaded_assets()[0])
    i = win.box.loaded_assets()[0].id
    win.until(lambda: next(a for s in everything.sections for a in s.assets or () if a.id == i).thumbhash == "NEW")


def test_a_turn_shows_on_every_copy_of_the_picture(win, monkeypatch):  # noqa: F811
    immich(win, monkeypatch)
    pick(win, 1)
    win.hold()
    kept, old = next(iter(win.held.values())), win.box.view_data
    win.refresh()                                               # the library now has other objects for the same pictures
    win.until(lambda: win.box.view_data is not old and win.box.find(kept.id))
    win.fake.asset = {"thumbhash": "NEW", "width": 300, "height": 400}
    win._picture_changed(kept)
    win.until(lambda: kept.thumbhash == "NEW")
    assert next(a for a in win.box.loaded_assets() if a.id == kept.id).thumbhash == "NEW"


# ---- new names
def test_new_names_bring_everything_along_and_can_be_undone(win, monkeypatch):  # noqa: F811
    open_local(win)
    c = win.client
    first = ident(win.paths[0])
    c.update_assets([first], isFavorite=True, description="Hei")
    c.change_labels([first], ["Hytta"], [])
    album = c.create_album("Tur", [first])["id"]
    dates = sorted(a.taken for a in win.box.loaded_assets())
    pick(win)

    def do(d):
        assert not d.ok.isEnabled()
        d.name.setText("Sommer?")
        assert not d.ok.isEnabled() and "?" in d.preview.text()
        d.name.setText("Sommer")
        assert d.ok.isEnabled() and "IMG_20230102_030405.png  →  Sommer-001.png" in d.preview.text()
    answer(monkeypatch, RenameDialog, do)
    press(win, Qt.Key.Key_F2)
    win.until(lambda: win._regret and not win._copied and len(win.box.loaded_assets()) == 4)
    new = c.at(str(win.pictures / "Ferie" / "Sommer-002.jpg"))
    assert new == first and win.box.find(new)
    assert sorted(names(win)) == ["Sommer-001.png", "Sommer-002.jpg", "Sommer-003.jpg", "Sommer-004.jpg"]
    info = c.asset(new)
    assert info["isFavorite"] and [t["value"] for t in info["tags"]] == ["Hytta"] and info["exifInfo"]["description"] == "Hei"
    assert [a["assetCount"] for a in c.albums() if a["id"] == album] == [1]
    assert sorted(a.taken for a in win.box.loaded_assets()) == dates        # also those that only the old name told
    assert c.search("sommer-002")["items"] and not c.search("img_20240510")["items"]
    win.find_pictures()
    win.until(lambda: not win.finder.running)
    assert c.total() == 4 and c.asset(new)["isFavorite"]
    press(win, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    win.until(lambda: "igjen" in win._toast.text() and not win._copied and len(win.box.loaded_assets()) == 4)
    assert all(os.path.exists(p) for p in win.paths) and c.asset(first)["isFavorite"]
    assert win._regret is None


def rename_all(win, monkeypatch, name="Sommer"):
    pick(win)
    answer(monkeypatch, RenameDialog, lambda d: d.name.setText(name))
    win.rename_files()
    win.until(lambda: win._regret and not win._copied and len(win.box.loaded_assets()) == 4
              and win.client.at(str(win.pictures / "Ferie" / f"{name}-002.jpg")))


def test_undo_of_names_can_be_tried_again(win, monkeypatch):  # noqa: F811
    open_local(win)
    rename_all(win, monkeypatch)
    monkeypatch.setattr(rename.config, "RENAME_WAITS", ())
    with open(win.pictures / "Ferie" / "Sommer-003.jpg", "rb"):
        win.regret()
        win.until(lambda: "nye navnene" in win._toast.text())
        assert "«Sommer-003.jpg» er i bruk" in win._toast.text() and win._b_regret.isVisible()
    os.remove(win.pictures / "Ferie" / "Sommer-002.jpg")
    win.regret()
    win.until(lambda: "3 filer har de gamle navnene igjen. 1 fil finnes ikke lenger." in win._toast.text())
    assert [os.path.exists(p) for p in win.paths] == [False, True, True, True] and win._regret is None


def test_undo_of_names_while_one_is_open(win, monkeypatch):  # noqa: F811
    open_local(win)
    rename_all(win, monkeypatch)
    win.box.go_to((0, 0))
    win._open_viewer()
    win.until(lambda: win.viewer.info and "Sommer" in win.windowTitle())
    win.regret()
    win.until(lambda: win.viewer.info and "IMG_" in win.windowTitle())
    ids = {ident(p) for p in win.paths}
    assert win.viewer.asset.id in ids and {a.id for a in win.box.loaded_assets()} == ids >= set(win.box.selected)
    win.viewer.step(1)
    win.until(lambda: win.viewer.info and win.viewer.info["id"] == win.viewer.asset.id)
    win._close_viewer()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert {a.id for a in win.box.loaded_assets()} == ids


def test_a_video_that_is_open_is_let_go_and_opened_again(win, monkeypatch):  # noqa: F811
    open_local(win)
    rename_all(win, monkeypatch)
    let_go, again = [], []
    monkeypatch.setattr(win.viewer, "let_go", lambda ids: let_go.append(ids) or True)
    monkeypatch.setattr(win.viewer, "play_again", again.append)
    win.viewer.asset = win.box.loaded_assets()[0]
    win.regret()
    win.until(lambda: again)
    assert let_go[0] == {ident(p) for p in win.paths} > again[0]


def test_the_way_back_after_new_names(win, monkeypatch):  # noqa: F811
    open_local(win)
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Ferie", folder=str(win.pictures / "Ferie")), "Ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    win.search.setText("img")
    win._look_up()
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 4)
    rename_all(win, monkeypatch)
    press(win, Qt.Key.Key_Escape)
    win.until(lambda: win.view_title.text() == "Ferie" and len(win.box.loaded_assets()) == 3)
    assert all(c.asset(a.id) for a in win.box.loaded_assets()) and not win.search.text()


def test_ctrl_z_never_undoes_something_older(win, monkeypatch):  # noqa: F811
    open_local(win)
    rename_all(win, monkeypatch)
    pick(win, 1)
    win.star()
    win.until(lambda: win.box.loaded_assets()[0].favorite)
    assert win._regret and win._b_regret.isVisible()            # as long as the button is there, it means the names
    win._toast_off.timeout.emit()
    assert win._regret is None and win._b_regret.isHidden()
    win.regret()
    assert (win.pictures / "Ferie" / "Sommer-002.jpg").exists()


def test_the_message_at_the_bottom(win, monkeypatch):  # noqa: F811
    win.resize(1400, 900)
    win.toast("Fire filer har fått nytt navn.", lambda: None)
    win.resize(960, 620)
    win.until(lambda: win.rect().contains(win._toast.geometry()) and win._toast.geometry().contains(win._b_regret.geometry()))
    win.activateWindow()
    win.box.setFocus()
    win.until(win.box.hasFocus)
    QTest.mouseClick(win._b_regret, Qt.MouseButton.LeftButton)
    assert win.box.hasFocus() and win._toast.isHidden()
    win.toast("Igjen.", lambda: None)
    win._b_regret.setFocus()
    win._toast_off.timeout.emit()
    assert win.box.hasFocus()


def test_enter_on_cancel_cancels(win):  # noqa: F811
    open_local(win)
    items = win.box.loaded_assets()
    from ui.settings_dialog import SettingsDialog
    for d in (BatchDialog(win, win.client, win.tasks, items), RenameDialog(win, [(win.paths[0], "")]), SettingsDialog(win, win.conf)):
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        no = next(b for b in d.findChildren(QPushButton) if b.text() == tr("&Avbryt"))
        said = []
        d.accepted.connect(lambda: said.append("ja"))
        d.rejected.connect(lambda: said.append("nei"))
        d.activateWindow()
        no.setFocus()
        win.until(no.hasFocus)
        QTest.keyClick(no, Qt.Key.Key_Return)
        assert said == ["nei"]
        d.deleteLater()


def test_dialogs_have_a_letter_for_each_choice(win):  # noqa: F811
    from PySide6.QtGui import QKeySequence as Q
    from PySide6.QtWidgets import QAbstractButton, QLabel
    from ui.anim import AnimDialog
    from ui.dialogs import LabelDialog, PersonDialog
    from ui.folders import FolderDialog, Welcome
    from ui.export import ExportDialog
    from ui.settings_dialog import SettingsDialog
    open_local(win)
    items = win.box.loaded_assets()
    for d in (BatchDialog(win, win.client, win.tasks, items, ("a.jpg", Tone(look="sepia"))), RenameDialog(win, [(win.paths[0], "")]),
              SettingsDialog(win, win.conf), ExportDialog(win, win.client, win.tasks, items), LabelDialog(win, 2, ["Ferie"], []), PersonDialog(win, [], win.thumbs),
              window_module.ConnectDialog("", win), Welcome(win), FolderDialog(win, {}, win.tasks), AnimDialog(win, items)):
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        texts = [b.text() for b in d.findChildren(QAbstractButton) if b.isVisible()] + [x.text() for x in d.findChildren(QLabel) if x.buddy()]
        keys = [k for k in (Q.mnemonic(x).toString() for x in texts) if k]
        assert len(set(keys)) == len(keys) and (keys or isinstance(d, Welcome)), (type(d).__name__, texts)
        d.deleteLater()


@pytest.mark.parametrize("action", ["Rydd alle", "Avslutt", "Flytt til papirkurven", "Last opp", "Prøv igjen", "Fjern fra bildet", "Tillat endringer"])
def test_a_question_has_a_letter_for_each_answer(win, monkeypatch, action):  # noqa: F811
    from PySide6.QtGui import QKeySequence as Q
    from ui import dialogs
    seen = []
    monkeypatch.setattr(dialogs.Message, "exec", lambda self: seen.extend(Q.mnemonic(b.text()).toString() for b in self.buttons()))
    dialogs.ask(win, "Sikker?", "", tr(action))
    assert len(seen) == 2 and all(seen) and seen[0] != seen[1]


def test_the_menu_of_a_picture_has_a_letter_for_each_choice(win, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QKeySequence as Q
    win.conf["server"] = "http://immich.test"
    open_local(win)
    seen = []
    monkeypatch.setattr(window_module.Menu, "exec", lambda self, _pos: seen.extend(Q.mnemonic(a.text()).toString() for a in self.actions() if not a.isSeparator()))
    win.resize(1000, 600)                       # the buttons at the bottom are without words, but not the menu
    assert not win.b_hold.text()
    win._context_menu(QPoint())
    assert len(seen) == 22 and all(seen) and len(set(seen)) == 22, seen
    seen.clear()
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None and v.info)
    monkeypatch.setattr("ui.viewer.Menu.exec", lambda self, _pos: seen.extend(Q.mnemonic(a.text()).toString() for a in self.actions() if not a.isSeparator()))
    from PySide6.QtGui import QContextMenuEvent
    v.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(), QPoint()))
    assert len(seen) == 20 and all(seen) and len(set(seen)) == 20, seen


def test_words_for_one_and_a_long_name(win, monkeypatch):  # noqa: F811
    open_local(win)
    one = win.box.loaded_assets()[:1]
    d = BatchDialog(win, win.client, win.tasks, one, ("Mor&Far " + "x" * 250 + ".jpg", Tone(look="sepia")))
    assert "Mor&&Far" in d.use.text() and d.use.toolTip().endswith(".jpg") and "…" in d.use.text()
    assert d.sizeHint().width() < 720 and "Originalen tas" in d.note.text()
    d.use.setChecked(False)
    assert d.note.text() == "Velg det som skal endres på bildet."
    d.b_right.click()
    assert "90° mot høyre" in d.b_left.accessibleDescription()
    d.done(0)
    d.deleteLater()
    monkeypatch.setattr(batch.config, "TITLE_BAR", d.screen().availableGeometry().height() - 600)
    low = BatchDialog(win, win.client, win.tasks, win.box.loaded_assets(), ("a.jpg", Tone(look="sepia")))
    assert low.sizeHint().height() <= 600 and low.samples.side >= batch.config.SAMPLE_LEAST
    low.done(0)
    low.deleteLater()


def test_what_went_wrong_is_said_in_norwegian(tmp_path):
    path = str(tmp_path / "Mor.jpg")
    with pytest.raises(OSError) as gone:
        open(path, "rb")
    assert explain(gone.value) == "«Mor.jpg» finnes ikke lenger."
    assert "i bruk" in explain(PermissionError(13, "Permission denied", path)) and "Mor.jpg" in explain(PermissionError(13, "x", path))
    assert explain(OSError(28, "No space left on device", path)) == "Disken er full."
    assert "opptatt" in explain(sqlite3.OperationalError("database is locked"))
    assert explain(FileExistsError(17, "«b.jpg» finnes fra før.")) == "«b.jpg» finnes fra før." and explain(ValueError("Hei")) == "Hei"


def test_the_report_names_the_file(win):  # noqa: F811
    open_local(win)
    os.remove(win.paths[0])
    asset = next(a for a in win.box.loaded_assets() if a.id == ident(win.paths[0]))
    r = batch.carry_out(win.client, [asset], Recipe(90), lambda *a: None, threading.Event())
    assert r.errors == [f"{Path(win.paths[0]).name}: «{Path(win.paths[0]).name}» finnes ikke lenger."]


def test_new_names_while_the_folders_are_searched(win, monkeypatch):  # noqa: F811
    open_local(win)
    c, ids = win.client, [ident(p) for p in win.paths]
    c.update_assets(ids, isFavorite=True)
    pick(win)
    real = os.rename

    def slow(a, b):
        win.finder.start(win.catalog, True)                     # as F5 again and again
        real(a, b)
        time.sleep(.05)
    monkeypatch.setattr(rename.os, "rename", slow)
    answer(monkeypatch, RenameDialog, lambda d: d.name.setText("Sommer"))
    win.rename_files()
    win.until(lambda: win._regret and not win.finder.running)
    monkeypatch.setattr(rename.os, "rename", real)
    win.find_pictures(everything=True)
    win.until(lambda: not win.finder.running)
    assert c.total() == 4 == len(c.search("", isFavorite=True)["items"])


def test_what_is_said_when_some_files_kept_their_new_names(win, monkeypatch):  # noqa: F811
    open_local(win)
    c = win.client
    c.update_assets([ident(p) for p in win.paths], isFavorite=True)
    pick(win)
    real = os.rename

    def stubborn(a, b):
        if Path(b).name in ("Sommer-004.jpg", "IMG_20240510_120000.jpg"):
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(rename.config, "RENAME_WAITS", ())
    monkeypatch.setattr(rename.os, "rename", stubborn)
    answer(monkeypatch, RenameDialog, lambda d: d.name.setText("Sommer"))
    win.rename_files()
    win.until(lambda: "1 fil får det gamle navnet tilbake" in win._toast.text(), 25)
    win.until(lambda: not win.finder.running and len(win.box.loaded_assets()) == 4)
    assert "Ingen" not in win._toast.text() and len(c.search("", isFavorite=True)["items"]) == 4
    assert c.search("sommer-002")["items"]                      # for so long
    monkeypatch.setattr(rename.os, "rename", real)
    win.find_pictures(True)
    win.until(lambda: not win.finder.running and all(os.path.exists(p) for p in win.paths))
    assert len(c.search("", isFavorite=True)["items"]) == 4 == c.total()


def test_two_files_that_swap_names(win):  # noqa: F811
    open_local(win)
    c, (a, b) = win.client, win.paths[:2]
    c.update_assets([ident(a)], isFavorite=True)
    was = Path(a).read_bytes()
    c.rename([(c.at(a), b), (c.at(b), a)])
    assert Path(b).read_bytes() == was
    assert c.asset(c.at(b))["isFavorite"] and not c.asset(c.at(a))["isFavorite"] and c.total() == 4


def test_the_files_get_their_names_back_when_the_library_fails(win, monkeypatch):  # noqa: F811
    open_local(win)
    c = win.client
    real, tries = c._find_words, []
    monkeypatch.setattr(c, "_find_words", lambda *a: real(*a) if tries else tries.append(a) or 1 / 0)
    files = c.listed([ident(p) for p in win.paths])
    with pytest.raises(ZeroDivisionError):
        c.rename([(i, new) for (i, *_), (_old, new) in zip(files, plan([f[1:] for f in files], Wish("X")))])
    assert all(os.path.exists(p) for p in win.paths) and c.total() == 4 and c.asset(ident(win.paths[0]))


def test_a_file_somebody_is_reading_is_tried_again(tmp_path, monkeypatch):
    a, b, tries, real = tmp_path / "a.jpg", tmp_path / "b.jpg", [], os.rename
    a.write_text("x")

    def busy(x, y):
        tries.append(x)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        real(x, y)
    monkeypatch.setattr(rename.config, "RENAME_WAITS", (0, 0, 0))
    monkeypatch.setattr(rename.os, "rename", busy)
    rename.move(str(a), str(b))
    assert b.read_text() == "x" and len(tries) == 3
    monkeypatch.setattr(rename.os, "rename", lambda *_: (_ for _ in ()).throw(PermissionError(13, "in use")))
    with pytest.raises(PermissionError):
        rename.move(str(b), str(a))


def test_the_first_few_know_about_the_rest(tmp_path):
    files = []
    for n in (*range(1, 13), 500):
        (tmp_path / f"Tur-{n:03}.jpg").write_text("x")
        files.append((str(tmp_path / f"Tur-{n:03}.jpg"), "2024-01-01T00:00:00"))
    every = plan(files, Wish("Tur"))
    assert plan(files[:5], Wish("Tur"), Folders([p for p, _t in files])) == every[:5]
    assert [Path(b).name for _a, b in every][-1] == "Tur-013.jpg"


def test_one_file_starts_with_the_name_it_has(app, tmp_path):  # noqa: F811
    d = RenameDialog(None, [(str(tmp_path / "Bilde av katt.jpg"), "2024-05-10T10:00:00")])
    assert d.name.text() == "Bilde av katt" and d.name.selectedText() == "Bilde av katt" and d.first.isHidden()
    assert not d.ok.isEnabled()                                 # that is its name
    d.date.setChecked(True)
    assert "2024-05-10 Bilde av katt.jpg" in d.preview.text() and d.ok.isEnabled()
    d.deleteLater()


def test_the_turns_add_up():
    assert Edits().turned(270).angle == 270 and batch.TURNS[270] == "90° mot venstre"
    assert batch.day_of(type("A", (), {"taken": "2024-05-10T10:00:00"})) == "Bildet fra 2024-05-10 10:00"


def test_a_picture_that_is_still_being_saved_is_left_alone(win, monkeypatch):  # noqa: F811
    open_local(win)
    pick(win, 1)
    said, (one,) = asked(monkeypatch, "Save"), win.tray()
    path = Path(win.client.path(one.id))
    before = path.read_bytes()
    win.viewer._changing.add(one.id)                            # the viewer was closed with Save a moment ago
    win.turn(90)
    win._carry_out(win.client, [one], batch.Recipe(angle=90, over=True))        # or it was chosen for editing just before
    wait(50)
    assert not said and path.read_bytes() == before and win._toast.text() == "Bildet lagres fortsatt. Prøv igjen om et øyeblikk."
    win.viewer._changing.clear()
