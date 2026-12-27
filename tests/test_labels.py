"""Labels: rules, the library on this PC, Immich (a fake one) and the dialog."""

import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

import ui.window as window_module
from core import metadata, transfer
from core.api import ImmichError
from core.catalog import ALWAYS, Catalog
from core.labels import rank, settle, sidecar
from test_local import jpeg, tiff, XMP
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui.dialogs import LabelDialog

K = Qt.Key


def test_a_label_is_spelled_as_before():
    known = ["Ferie/Italia", "Hytta", "Åse"]
    assert settle(" ferie / italia ", known) == "Ferie/Italia" and settle("FERIE", known) == "Ferie"
    assert settle("ferie/roma/vatikanet", known) == "Ferie/roma/vatikanet"
    assert settle("åse", known) == "Åse" and settle("/ /", known) == "" and settle("Ny  en", known) == "Ny en"


def test_the_best_answer_comes_first():
    labels = ["Bilferie", "Ferie", "Ferie/Italia", "Sommer ferie", "Feriehus"]
    assert sorted((x for x in labels if rank(x, "ferie") is not None), key=lambda x: rank(x, "ferie")) == [
        "Ferie", "Feriehus", "Ferie/Italia", "Sommer ferie", "Bilferie"]
    assert rank("Hytta", "ferie") is None and rank("Ferie/Italia", "ita") == 1


def test_the_sidecar_can_be_read_back():
    data = sidecar(["Ferie/Italia", "Åse & <Per>"], "Kaffe\x00 & kake")
    import xml.etree.ElementTree as ET
    words = [e.text for e in ET.fromstring(data.decode().replace("\ufeff", "")).iter() if e.tag.endswith("}li")]
    assert words == ["Ferie/Italia", "Åse & <Per>", "Kaffe & kake", "Kaffe & kake"]
    assert b"TagsList" not in sidecar([], "x") and b"description" not in sidecar(["x"])


# ---- the library on this PC
def library(tmp_path, *files):
    c = Catalog(tmp_path / "library.db", lambda p, s: b"", lambda p: True)
    (tmp_path / "Bilder").mkdir()
    for n, name in enumerate(files):
        path = tmp_path / "Bilder" / name
        path.write_bytes(jpeg(xmp=XMP, noise=name.encode()))
        os.utime(path, (1_700_000_000 + n, 1_700_000_000 + n))      # written in the same instant, they could not be told apart
    c.set_modes({str(tmp_path / "Bilder"): ALWAYS})
    search(c, tmp_path)
    return c


def search(c, tmp_path):
    from pathlib import Path
    here = {str(p): p.stat() for p in Path(tmp_path / "Bilder").iterdir()}
    old = [r[0] for r in c.db.execute("SELECT path FROM files")]
    c.store([c.describe(p, s.st_size, s.st_mtime) for p, s in here.items()])
    c.finish([p for p in old if p not in here])


def ids(c):
    return {r["name"]: r["id"] for r in c.db.execute("SELECT id, name FROM files")}


def test_own_labels_survive_a_search_and_a_move_and_never_touch_the_file(tmp_path):
    c = library(tmp_path, "a.jpg", "b.jpg")
    a, b = ids(c)["a.jpg"], ids(c)["b.jpg"]
    from_file = set(c.labels_of([a]))
    assert from_file
    gone = sorted(from_file)[0]
    before = (tmp_path / "Bilder" / "a.jpg").read_bytes()
    c.change_labels([a], ["Hytta/Påske"], [gone])
    want = from_file - {gone} | {"Hytta/Påske"}
    assert set(c.labels_of([a])) == want and set(c.labels_of([b])) == from_file
    search(c, tmp_path)
    assert set(c.labels_of([a])) == want
    os.rename(tmp_path / "Bilder" / "a.jpg", tmp_path / "Bilder" / "z.jpg")
    search(c, tmp_path)
    assert set(c.labels_of([ids(c)["z.jpg"]])) == want
    assert (tmp_path / "Bilder" / "z.jpg").read_bytes() == before
    assert [i["originalFileName"] for i in c.search("påske")["items"]] == ["z.jpg"]
    assert sum(x["count"] for x in c.buckets(tagId="Hytta")) == 1
    c.change_labels([ids(c)["z.jpg"]], [gone], ["Hytta/Påske"])
    assert set(c.labels_of([ids(c)["z.jpg"]])) == from_file
    c.close()


def test_a_library_from_before_labels_is_brought_along(tmp_path):
    c = library(tmp_path, "a.jpg")
    c.update_assets([ids(c)["a.jpg"]], isFavorite=True)
    with c.write() as db:
        db.execute("DROP TABLE labels")
        db.execute("ALTER TABLE lost DROP COLUMN labels")
    c.close()
    c = Catalog(tmp_path / "library.db", lambda p, s: b"", lambda p: True)
    c.change_labels([ids(c)["a.jpg"]], ["Ny"], [])
    c.set_modes({})
    c.set_modes({str(tmp_path / "Bilder"): ALWAYS})
    search(c, tmp_path)
    a = ids(c)["a.jpg"]
    assert "Ny" in c.labels_of([a]) and c.asset(a)["isFavorite"]
    c.close()


def test_only_what_the_file_does_not_say_needs_a_sidecar(tmp_path):
    c = library(tmp_path, "a.jpg")
    a = ids(c)["a.jpg"]
    assert c.sidecar(a) is None
    c.change_labels([a], ["Ny"], [])
    labels, note, spot, moment = c.sidecar(a)
    assert "Ny" in labels and len(labels) > 1 and note is spot is moment is None      # those in the file as well: it goes before the file
    c.close()


def test_a_corrected_date_keeps_the_labels_and_a_new_picture_does_not(tmp_path):
    c = library(tmp_path)
    path = tmp_path / "Bilder" / "a.jpg"
    path.write_bytes(jpeg(exif=tiff("2024:05:17 17:34:12"), noise=b"x" * 5000))
    search(c, tmp_path)
    a = ids(c)["a.jpg"]
    c.change_labels([a], ["Hytta"], [])
    path.write_bytes(jpeg(exif=tiff("2023:05:17 17:34:12"), noise=b"x" * 5000))
    search(c, tmp_path)
    assert "Hytta" in c.labels_of([a])
    os.rename(path, tmp_path / "Bilder" / "b.jpg")                  # renumbered: the old name has another picture
    path.write_bytes(jpeg(exif=tiff("2025:01:01 10:00:00"), noise=b"y" * 9000))
    search(c, tmp_path)
    assert "Hytta" in c.labels_of([ids(c)["b.jpg"]]) and "Hytta" not in c.labels_of([a])
    c.close()


def test_a_folder_taken_out_twice_gives_all_labels_back(tmp_path):
    c = library(tmp_path, "a.jpg")
    folder = {str(tmp_path / "Bilder"): ALWAYS}
    path = tmp_path / "Bilder" / "a.jpg"
    for label in ("En", "To"):
        c.change_labels([ids(c)["a.jpg"]], [label], [])
        c.set_modes({})
        c.set_modes(folder)
        c.store([c.describe(str(path), path.stat().st_size, path.stat().st_mtime)])
    c.finish([])
    assert {"En", "To"} <= set(c.labels_of([ids(c)["a.jpg"]]))
    c.close()


def test_a_picture_that_has_moved_is_reported(tmp_path):
    c = library(tmp_path, "a.jpg")
    a = ids(c)["a.jpg"]
    with pytest.raises(ValueError, match="1 av 2"):
        c.change_labels([a, "borte"], ["Hytta"], [])
    assert "Hytta" in c.labels_of([a]) and not c.labels_of(["borte"])
    c.change_labels([a], [], ["Hytta"])
    assert not c.search("hytta")["items"]                           # nor is it found any more
    c.close()


# ---- to Immich
class Server:
    def __init__(self, status):
        self.status, self.sidecar, self.changed, self.fail = status, None, [], False

    def upload_asset(self, name, fh, mime, created, sha1, sidecar=None):
        fh.read()
        self.sidecar = sidecar
        return {"id": "x", "status": self.status}

    def asset(self, i): return {}

    def change_labels(self, ids, add, remove):
        if self.fail:
            raise ImmichError("nei")
        self.changed.append((ids, add, remove))


def test_labels_go_along_to_immich(tmp_path):
    path = tmp_path / "a.jpg"
    path.write_bytes(jpeg())
    new, known = Server("created"), Server("duplicate")
    assert transfer.send(new, path, extra=(["Hytta"], None)) == ("new", "x")
    assert b"Hytta" in new.sidecar and not new.changed
    assert transfer.send(known, path, extra=(["Hytta"], None)) == ("known", "x")
    assert known.changed == [(["x"], ["Hytta"], [])]                # the server throws the sidecar away
    known.fail = True
    with pytest.raises(transfer.NotInAlbum, match="uten etikettene"):
        transfer.send(known, path, extra=(["Hytta"], None))
    transfer.send(new, path)
    assert new.sidecar is None


# ---- the dialog
@pytest.fixture
def dialog(app):  # noqa: F811
    d = LabelDialog(None, 2, ["Ferie/Italia", "Bilferie", "Hytta"], ["Hytta"])
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    yield d
    d.deleteLater()


def texts(d):
    return [d.list.item(i).text() for i in range(d.list.count())]


def test_a_few_letters_and_enter(dialog):
    d = dialog
    d.show_current({"Ferie/Italia": 1, "Bilferie": 2})
    assert texts(d)[:2] == ["Bilferie", "Ferie/Italia"]
    QTest.keyClicks(d.name, "hyt")
    QTest.keyClick(d.name, K.Key_Return)
    assert d.name.text() == "" and d.isVisible()
    QTest.keyClicks(d.name, "ita")
    QTest.keyClick(d.name, K.Key_Return)
    QTest.keyClicks(d.name, "bilf")                                 # on already, and stays on
    QTest.keyClick(d.name, K.Key_Return)
    QTest.keyClicks(d.name, "ferie/roma")
    assert texts(d) == ["Ny etikett: Ferie/roma"]
    QTest.keyClick(d.name, K.Key_Return)
    QTest.keyClick(d.name, K.Key_Return)
    assert d.result() == QDialog.DialogCode.Accepted
    assert d.add == ["Hytta", "Ferie/Italia", "Ferie/roma"] and d.remove == []


def test_a_click_takes_a_label_off(dialog):
    d = dialog
    d.show_current({"Bilferie": 2, "Ferie/Italia": 1})
    for label, times in (("Bilferie", 1), ("Ferie/Italia", 2), ("Hytta", 2)):
        for _ in range(times):
            item = d.list.item(texts(d).index(label))
            QTest.mouseClick(d.list.viewport(), Qt.MouseButton.LeftButton, pos=d.list.visualItemRect(item).center())
    d._accept()
    assert d.add == [] and sorted(d.remove) == ["Bilferie", "Ferie/Italia"]


def test_the_arrow_keys_choose_and_escape_changes_nothing(dialog):
    d = dialog
    QTest.keyClick(d.name, K.Key_Down)
    QTest.keyClick(d.name, K.Key_Down)
    QTest.keyClick(d.name, K.Key_Return)
    assert list(d.state) == [texts(d)[1]] and d.isVisible()
    QTest.keyClick(d.name, K.Key_Escape)
    assert not d.isVisible() and d.add == []


def test_nothing_typed_is_lost_and_cancel_is_cancel(dialog):
    d = dialog
    QTest.keyClicks(d.name, "hyt")
    d.ok.click()
    assert d.add == ["Hytta"]
    d.show()
    d.add, d.state = [], {}
    from PySide6.QtWidgets import QPushButton
    cancel = next(b for b in d.findChildren(QPushButton) if b is not d.ok)
    cancel.setFocus()
    QTest.keyClick(cancel, K.Key_Return)
    assert d.result() == QDialog.DialogCode.Rejected and d.add == []


def test_a_late_answer_does_not_move_the_choice(dialog):
    d = dialog
    d.waiting = True
    QTest.keyClicks(d.name, "ferie")
    QTest.keyClick(d.name, K.Key_Down)
    chosen = d.list.currentItem().text()
    d.show_current({"Bilferie": 2, "Ferie/Norge": 1})
    assert d.list.currentItem().text() == chosen
    QTest.keyClick(d.name, K.Key_Return)
    assert d.state == {chosen: True}


# ---- the window
def answer(monkeypatch, add=(), remove=(), seen=None):
    def run(self):
        (seen if seen is not None else []).append(self)
        self.add, self.remove = list(add), list(remove)
        return 1
    monkeypatch.setattr(window_module.LabelDialog, "exec", run)


def test_labels_on_many_pictures_on_the_pc(win, monkeypatch):  # noqa: F811
    open_local(win)
    win.box.select_all() if hasattr(win.box, "select_all") else win.box.selected.update({a.id: a for a in win.box.loaded_assets()})
    win._selection()
    answer(monkeypatch, ["Hytta"])
    all_ids = [a.id for a in win.tray()]
    assert len(all_ids) > 1
    win.label()
    win.until(lambda: win.client.labels_of(all_ids) == {"Hytta": len(all_ids)} and win._labels == ["Hytta"])
    assert win._recent_labels == ["Hytta"] and not win.fake.writes


def test_labels_beside_an_open_picture(win, monkeypatch):  # noqa: F811
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v.info and v.b_label.isEnabled())
    answer(monkeypatch, ["Hytta"])
    QTest.keyClick(v, K.Key_T)
    win.until(lambda: [t["value"] for t in v.info["tags"]] == ["Hytta"])


def test_immich_gets_the_right_calls_and_nothing_when_locked(win, monkeypatch):  # noqa: F811
    from core.api import ImmichClient
    import httpx
    from test_ui import Fake
    fake = Fake()
    fake.tags = [{"id": "1", "value": "Gammel"}, {"id": "2", "value": "Annen"}]
    c = ImmichClient("http://x", "k", False, httpx.MockTransport(fake))
    c.change_labels(["a", "b"], ["Ferie/Italia"], ["Gammel"])
    assert fake.writes == [("PUT", "/tags", {"tags": ["Ferie/Italia"]}),
                           ("PUT", "/tags/assets", {"tagIds": ["id-Ferie/Italia"], "assetIds": ["a", "b"]}),
                           ("DELETE", "/tags/1/assets", {"ids": ["a", "b"]})]
    c.read_only = True
    with pytest.raises(ImmichError):
        c.change_labels(["a"], ["x"], [])
    assert len(fake.writes) == 3
