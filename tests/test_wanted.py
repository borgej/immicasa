"""All that Immich can search in: the window, what is sent, and the way back."""

import json

import httpx
import pytest

from core import wanted as W
from core.api import ImmichClient
from tests.test_ui import app, win  # noqa: F401
from ui import window as window_module
from ui.search_dialog import SearchDialog
from ui.storage import Storage, room


def test_everything_is_said_in_the_words_of_immich():
    all_of_it = {"people": {"p1": "Kari"}, "labels": {"t1": "Ferie"}, "country": "Norge", "city": "Tromsø", "make": "Nikon", "lensModel": "24-120",
                 "from": "2024-05-01", "to": "2024-05-17", "stars": 5, "favorite": True, "no_album": True, "archive": True}
    f = W.fields(all_of_it)
    assert f["takenAfter"].startswith("2024-05-01T00:00:00.000") and f["takenBefore"].startswith("2024-05-17T23:59:59.999")
    assert {k: v for k, v in f.items() if not k.startswith("taken")} == {
        "personIds": ["p1"], "tagIds": ["t1"], "country": "Norge", "city": "Tromsø", "make": "Nikon", "lensModel": "24-120", "rating": 5,
        "isFavorite": True, "isNotInAlbum": True, "visibility": "archive"}
    assert W.fields({"stars": W.NO_STARS, "no_label": True, "labels": {"t": "x"}}) == {"rating": None, "tagIds": None} and W.fields({}) == {}
    assert W.count(all_of_it) == 9 and W.count({}) == 0
    assert W.told(all_of_it).startswith("Kari, Ferie, Tromsø, Nikon, 24-120, 01.05.2024–17.05.2024, ★★★★★")


def use(win, monkeypatch, do):  # noqa: F811
    def run(dialog):
        do(dialog)
        dialog.accept()
        return dialog.result()
    monkeypatch.setattr(SearchDialog, "exec", run)
    win.ask_wanted()


@pytest.fixture
def server(win):  # noqa: F811
    win.connect_to("http://immich.test", "k")
    win.until(lambda: win._online and win.box.loaded_assets())
    return win


def test_the_window_asks_and_the_button_remembers(server, monkeypatch):
    w = server
    w.viewer.people = [{"id": "p1", "name": "Kari"}, {"id": "p2", "name": "Ola"}, {"id": "p3", "name": ""}]
    monkeypatch.setattr(ImmichClient, "suggestions", lambda _c, kind, **about: {"country": ["Norge"], "city": ["Bodø"] if about else ["Bodø", "Roma"]}.get(kind, []))
    asked = []
    monkeypatch.setattr(ImmichClient, "search", lambda _c, query, smart, page, size, **f: asked.append((query, smart, f)) or {"items": [], "nextPage": None})

    def fill(d):
        d.people.field.setText("ka")
        assert d.people.list.count() == 1
        d.people._turn(d.people.list.item(0))
        w.until(lambda: d.lists["country"].count() == 2 and d.lists["city"].count() == 3)
        d.lists["country"].setCurrentIndex(1)
        d.lists["country"].activated.emit(1)
        w.until(lambda: d.lists["city"].count() == 2)
        d.lists["city"].setCurrentIndex(1)
        d.stars.setCurrentIndex(d.stars.findData(4))
    w.kind.setCurrentIndex(w.kind.findData("video"))         # above the pictures, and not in the window
    w._arrange()
    use(w, monkeypatch, fill)
    w.until(lambda: asked and not w._on_way)
    assert asked[-1] == ("", False, {"type": "VIDEO", "personIds": ["p1"], "country": "Norge", "city": "Bodø", "rating": 4})
    assert w.kind.currentData() == "video" and "(3)" in w.b_filters.text() and "Kari, Bodø" in w.view_title.text()
    w.search.setText("strand")                  # words beside it, and by content
    w._search()
    w.until(lambda: asked[-1][0] == "strand" and not w._on_way)
    assert asked[-1][1] and asked[-1][2]["personIds"] == ["p1"]
    w.mode.setCurrentIndex(window_module.DESCRIBED)
    w._search()
    w.until(lambda: "description" in asked[-1][2] and not w._on_way)
    assert asked[-1][0] == "" and not asked[-1][1] and asked[-1][2]["description"] == "strand"
    w._select_source(("timeline", "Alle bilder", {}))
    w._open_item(w.tree.currentItem())
    assert not w.wanted and "(" not in w.b_filters.text()
    w.go_back()
    assert list(w.wanted["people"]) == ["p1"] and "(3)" in w.b_filters.text()


def test_reset_leaves_nothing(server, monkeypatch):
    server._want({"people": {"p1": "Kari"}, "no_label": True, "from": "2024-01-01", "archive": True, "stars": 3, "city": "Bodø"})
    seen = []
    use(server, monkeypatch, lambda d: (seen.append(d.wanted), d._reset(), seen.append(d.wanted)))
    assert seen[0] == {"people": {"p1": "Kari"}, "no_label": True, "from": "2024-01-01", "archive": True, "stars": 3, "city": "Bodø"} and seen[1] == {}
    assert not server.wanted and "(" not in server.b_filters.text()


@pytest.mark.parametrize("me, disk, found", [
    ({"id": "a", "isAdmin": True, "quotaSizeInBytes": None, "quotaUsageInBytes": 5}, {"diskUseRaw": 7, "diskSizeRaw": 9}, (7, 9)),
    ({"id": "a", "isAdmin": True, "quotaSizeInBytes": 8, "quotaUsageInBytes": 5}, {}, (5, 8)),
    ({"id": "a", "isAdmin": False, "quotaSizeInBytes": None, "quotaUsageInBytes": 5}, {}, (5, None)), ({"id": "a"}, {}, None)])
def test_storage_is_that_of_the_user_or_the_disk(me, disk, found):
    c = ImmichClient("http://immich.test", "k", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=json.dumps(me if r.url.path.endswith("/users/me") else disk))))
    assert c.storage() == found


def test_storage_is_shown_as_immich_writes_it(app):  # noqa: F811
    s = Storage()
    s.tell((569_500_000_000, 3_958_000_000_000))
    assert s.text.text() == "530,4 GiB av 3,6 TiB brukt" and s.bar.value() == 144
    s.tell((5 * 2**20, None))
    assert s.text.text() == "5 MiB brukt" and s.bar.isHidden() and room(2**40) == "1,0 TiB"
    s.tell(None)
    assert s.isHidden()
    s.deleteLater()


def test_old_photos_can_be_searched_by_date():
    from core.wanted import fields
    assert fields({"from": "1955-06-01"})["takenAfter"].startswith("1955-06-01T00:00:00.000")
