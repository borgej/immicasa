"""Which pictures on the PC Immich has already."""

import hashlib
import json
import sys
import threading
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import core.api
import ui.window as window_module
from core import alike, present
from core.catalog import ident
from test_ui import Fake, app  # noqa: F401 (a fixture)
from test_ui_local import open_local, pick, win  # noqa: F401 (a fixture)


def sha(path) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


class Has(Fake):
    """An Immich that knows files by what is in them."""

    def __call__(self, req):
        if req.url.path.endswith("/assets/bulk-upload-check"):
            asked = json.loads(req.content)["assets"]
            self.asked = [*getattr(self, "asked", []), len(asked)]
            return httpx.Response(200, json={"results": [
                {"id": a["id"], "action": "reject", "reason": "duplicate", "assetId": "x", "isTrashed": self.has[a["checksum"]]}
                if a["checksum"] in self.has else {"id": a["id"], "action": "accept"} for a in asked]})
        if (req.method, req.url.path) == ("POST", "/api/assets"):
            self.has[req.headers["x-immich-checksum"]] = False
        return super().__call__(req)


@pytest.fixture
def both(win):  # noqa: F811
    for n, path in enumerate(win.paths):
        with open(path, "ab") as fh:            # each is a file of its own
            fh.write(bytes([n]) * 9)
    win.fake.__class__ = Has
    win.fake.has = {sha(win.paths[0]): False, sha(win.paths[1]): True}
    win.conf["server"], win.conf["read_only"] = "http://immich.test", True
    open_local(win)
    return win


def shown(w) -> list:
    view = w.box.view_data
    return [(s.title, sorted(a.id for a in s.assets)) for s in view.sections] if view else []


def ids(w, *numbers) -> list[str]:
    return sorted(ident(w.paths[n]) for n in numbers)


def test_a_folder_and_what_lies_below_it(both, monkeypatch):
    w = both
    w.find_present(str(w.pictures))
    w.until(lambda: len(shown(w)) == 4)
    assert shown(w) == [("Mangler i Immich: Bilder", ids(w, 3)), ("Mangler i Immich: Ferie", ids(w, 2)),
                        ("I papirkurven i Immich", ids(w, 1)), ("Finnes i Immich", ids(w, 0))]
    assert w.b_missing.isVisible() and w.b_back.isVisible() and not w.fake.writes
    read = []
    monkeypatch.setattr(present, "checksum", lambda *a: read.append(a) or alike.checksum(*a))
    w._back()
    w.until(lambda: w.box.view_data and len(w.box.loaded_assets()) == 4 and w.view_title.text() != "Finnes det i Immich?")
    assert w.b_missing.isHidden()
    w.find_present(str(w.pictures / "Ferie"))
    w.until(lambda: len(shown(w)) == 3 and shown(w)[0][0] == "Mangler i Immich")
    assert not read                             # the files are only read once


def test_what_is_missing_is_sent(both):
    w = both
    pick(w, ident(w.paths[0]), ident(w.paths[2]))
    w.find_present()
    w.until(lambda: len(shown(w)) == 2)
    w.b_missing.click()                         # Immich is locked
    assert "skrivebeskyttet" in w._toast.text() and not w.fake.uploads
    w.conf["read_only"] = False
    w.b_missing.click()
    w.until(lambda: shown(w) == [("Finnes i Immich", ids(w, 0, 2))])
    assert len(w.fake.uploads) == 1 and w.b_missing.isHidden() and w.b_back.isVisible()


def test_what_is_missing_when_a_part_is_emptied(both):
    w = both
    w.find_present(str(w.pictures))
    w.until(lambda: len(shown(w)) == 4)
    assert {a.id for a in w._missing()} == set(ids(w, 2, 3))
    w.box.remove_assets(set(ids(w, 2, 3)))
    assert len(shown(w)) == 2 and not w._missing()


def test_an_upload_does_not_fetch_the_user_back(both):
    w = both
    w.find_present(str(w.pictures))
    w.until(lambda: len(shown(w)) == 4)
    w._show_people()
    page = w.middle.currentWidget()
    asked = len(w.fake.asked)
    w._sent(False)
    from test_ui import wait
    wait(150)
    assert w.middle.currentWidget() is page is not w.library and len(w.fake.asked) == asked


def test_the_list_returns_to_its_part(both):
    w = both
    w.find_present(str(w.pictures))
    w.until(lambda: len(shown(w)) == 4)
    assert len({s.bucket for s in w.box.view_data.sections}) == 4 and not w.timeline.sections
    assert w.order.isHidden() and w.b_missing.text()
    w._back()
    w.until(lambda: w.view_title.text() != "Finnes det i Immich?")
    assert not w.order.isHidden() and not w.b_newest.isHidden()


def test_the_right_button_does_not_open_a_folder(both, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = both
    tree, before = w.tree, w.tree.currentItem()
    heading = next(tree.topLevelItem(n) for n in range(tree.topLevelItemCount()) if tree.topLevelItem(n).text(0) == "Mapper")
    heading.setExpanded(True)
    at = tree.visualItemRect(heading.child(0)).center()
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.RightButton, pos=at)
    assert tree.currentItem() is before
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert tree.currentItem() is heading.child(0)


def test_a_file_that_cannot_be_read(both, monkeypatch):
    w = both

    def refuse(path, cancel):
        if path == str(w.paths[3]):
            raise PermissionError(path)
        return alike.checksum(path, cancel)
    monkeypatch.setattr(present, "checksum", refuse)
    w.find_present(str(w.pictures))
    w.until(lambda: len(shown(w)) == 4)
    assert ("Ikke sjekket, for filen kunne ikke leses", ids(w, 3)) in shown(w)
    assert sum(w.fake.asked) == 3


def test_a_file_that_was_changed_is_read_again(both):
    w, c = both, both.client
    look = lambda: present.in_immich(c, core.api.ImmichClient("http://immich.test", "k", True, httpx.MockTransport(w.fake)), str(w.pictures / "Ferie"),
                                     "", lambda *_: None, threading.Event())
    assert look().sections[0].count == 1
    with c.write() as db:
        db.execute("UPDATE files SET mtime = mtime + 1 WHERE id = ?", (ident(w.paths[0]),))
    assert [r[4] is None for r in c.sums([ident(w.paths[0])])] == [True]
    look()                                      # the library does not know the file as it is now, so the answer is not kept
    assert [r[4] is None for r in c.sums([ident(w.paths[0])])] == [True]


def test_without_immich(win, monkeypatch):  # noqa: F811
    open_local(win)
    monkeypatch.setattr(window_module.credentials, "load_key", lambda s: None)
    win.find_present(str(win.pictures))
    assert "Koble til Immich" in win._toast.text()


def test_the_menu_of_a_folder(both, monkeypatch):
    from PySide6.QtCore import QPoint
    seen = []
    monkeypatch.setattr(window_module.Menu, "exec", lambda self, _at: seen.extend(a.text() for a in self.actions()))
    both._source_menu(("timeline", "Ferie", {"folder": str(both.pictures)}), QPoint())
    assert seen == ["Finnes det i Immi&ch?", "Vis i &Utforsker"]
    both._source_menu(("timeline", "Alle bilder", {}), QPoint())
    both._source_menu(("people",), QPoint())
    assert len(seen) == 2


def test_folders_with_the_same_name():
    assert present._names([r"C:\a\Ferie", r"C:\b\Ferie", r"C:\b\Jul", "D:\\"]) == {
        r"C:\a\Ferie": r"a\Ferie", r"C:\b\Ferie": r"b\Ferie", r"C:\b\Jul": "Jul", "D:\\": "D:\\"}
