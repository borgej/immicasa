"""Places and cameras in the list of sources, and searching for what is written in the pictures."""

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))

from test_ui import Fake, app, win  # noqa: F401 (a fixture)
from test_ui_local import open_local  # noqa: F401
from test_ui_local import win as local  # noqa: F401 (a fixture)
from ui.suggest import WHAT
from ui.window import COUNT

TOWNS = [("Norge", "Tromsø")] * 3 + [("Norge", "Oslo")] + [("Spania", "Alta")] * 2 + [(None, "Havet"), ("Norge", None)]


class Knows(Fake):
    towns = [{"id": str(n), "lat": 1, "lon": 1, "country": a, "city": b, "state": None} for n, (a, b) in enumerate(TOWNS)]

    def __call__(self, req):
        path, q = req.url.path.removeprefix("/api"), req.url.params
        if path == "/map/markers":
            return httpx.Response(200, json=self.towns)
        if path == "/server/features":
            return httpx.Response(200, json={"trash": True, "ocr": True})
        if path == "/search/suggestions":
            self.reads.append(path)
            assert q["includeNull"] == "true"
            return httpx.Response(200, json=[None, "Canon", "Apple"] if q["type"] == "camera-make" else
                                  {"Canon": ["EOS R6", "EOS 5D"], "Apple": ["iPhone 13", None]}[q["make"]])
        return super().__call__(req)


def rows(w, title) -> list:
    root = w.tree.invisibleRootItem()
    top = next((root.child(n) for n in range(root.childCount()) if root.child(n).text(0) == title), None)
    inside = lambda item: [(item.child(n).text(0), item.child(n).data(0, COUNT), inside(item.child(n))) for n in range(item.childCount())]
    return inside(top) if top else []


def item(w, *path):
    at = w.tree.invisibleRootItem()
    for name in path:
        at = next(at.child(n) for n in range(at.childCount()) if at.child(n).text(0) == name)
    return at


def knowing(w) -> None:
    w.fake.__class__ = Knows
    w.reload(tree_only=True)
    w.until(lambda: rows(w, "Kamera"))


def test_places_and_cameras_in_immich(win):  # noqa: F811
    assert not rows(win, "Steder") and win.mode.count() == 3
    knowing(win)
    assert rows(win, "Steder") == [("Norge", 4, [("Tromsø", 3, []), ("Oslo", 1, [])]), ("Spania", 2, [("Alta", 2, [])]), ("Havet", 1, [])]
    assert rows(win, "Kamera") == [("Apple", None, [("iPhone 13", None, [])]), ("Canon", None, [("EOS 5D", None, []), ("EOS R6", None, [])])]
    order = [win.tree.topLevelItem(n).text(0) for n in range(win.tree.topLevelItemCount())]
    assert order.index("Steder") == order.index("Kart") + 1 and order.index("Kamera") == order.index("År") - 1
    win.tree.setCurrentItem(item(win, "Steder", "Norge", "Tromsø"))
    win.until(lambda: win.view_title.text() == "Tromsø" and any((f.get("city"), f.get("country")) == ("Tromsø", "Norge") for f in win.fake.filters))
    win.tree.setCurrentItem(item(win, "Kamera", "Canon"))
    win.until(lambda: win.view_title.text() == "Canon" and any(f.get("make") == "Canon" for f in win.fake.filters))


def test_the_list_stays_as_it_was(win):  # noqa: F811
    knowing(win)
    win.tree.setCurrentItem(item(win, "Steder", "Spania"))
    item(win, "Steder", "Spania").setExpanded(True)
    win.until(lambda: win.view_title.text() == "Spania")
    asked = win.fake.reads.count("/search/suggestions")
    win.fake.towns = [*Knows.towns, {"id": "x", "lat": 1, "lon": 1, "country": "Spania", "city": "Alta"}]
    win.reload(tree_only=True)
    win.until(lambda: rows(win, "Steder")[1][1] == 3)
    assert win.tree.currentItem().text(0) == "Spania" and win.tree.currentItem().isExpanded()
    assert win.fake.reads.count("/search/suggestions") == asked                 # the cameras are asked for once

    win.refresh()                                               # F5: there may be a new camera
    win.until(lambda: win.fake.reads.count("/search/suggestions") == asked + 3)


def test_one_that_is_refused_does_not_take_the_others_along(win):  # noqa: F811
    class NoMap(Knows):
        def __call__(self, req):
            return httpx.Response(403, json={}) if req.url.path.endswith("/map/markers") else super().__call__(req)
    win.fake.__class__ = NoMap
    win.reload(tree_only=True)
    win.until(lambda: rows(win, "Kamera"))
    assert not rows(win, "Steder") and win.mode.count() == 4


def test_what_is_written_in_the_pictures(win):  # noqa: F811
    knowing(win)
    assert win.mode.count() == 4
    win.mode.setCurrentIndex(3)
    win.search.setText("kvittering")
    win._search()
    win.until(lambda: any(f.get("ocr") == "kvittering" for f in win.fake.filters))
    assert "originalFileName" not in next(f for f in win.fake.filters if "ocr" in f)
    win.search.setText("rød")                                   # on a sign, and not the colour
    win._search()
    win.until(lambda: any(f.get("ocr") == "rød" for f in win.fake.filters))
    win._use(win.client)
    assert win.mode.count() == 3 and win.mode.currentIndex() == 1


def test_cameras_on_this_pc(local):  # noqa: F811
    open_local(local)
    c = local.client
    with c.write() as db:
        ids = [r["id"] for r in db.execute("SELECT id FROM files ORDER BY taken")]
        db.executemany("UPDATE files SET make = ?, model = ? WHERE id = ?", [("Nikon", "D70", ids[0]), ("Nikon", "D70", ids[1]), ("Epson", None, ids[2]), ("Nikon", None, ids[3])])
    local.reload(tree_only=True)
    local.until(lambda: rows(local, "Kamera"))
    assert rows(local, "Kamera") == [("Nikon", 3, [("D70", 2, []), ("Ukjent modell", 1, [])]), ("Epson", 1, [])] and not rows(local, "Steder")
    local.tree.setCurrentItem(item(local, "Kamera", "Nikon", "D70"))
    local.until(lambda: local.view_title.text() == "D70" and len(local.box.loaded_assets()) == 2)
    local.tree.setCurrentItem(item(local, "Kamera", "Nikon", "Ukjent modell"))
    local.until(lambda: [a.id for a in local.box.loaded_assets()] == [ids[3]])


def test_a_place_with_very_many_pictures(monkeypatch):
    from core import config
    from core.library import filter_view
    monkeypatch.setattr(config, "FILTER_PAGE", 10)

    class Server:
        is_local, asked, hidden = False, [], ()

        def search(self, _query, _smart, page, size, **_f):
            self.asked.append(page)
            items = [{"id": str(n), "localDateTime": f"20{99 - n // 2:02}-01-01T00:00:00", "type": "IMAGE", "isFavorite": False, "ownerId": "me"}
                     for n in range((page - 1) * 10, min(page * 10, 63))]
            return {"items": items, "nextPage": str(page + 1) if page < 7 else None}
    s = Server()
    view = filter_view(s, "Hjemme", city="x")
    assert view.total == 63 and view.title == "Hjemme" and sorted(set(s.asked))[:7] == [1, 2, 3, 4, 5, 6, 7]
    assert [a.id for part in view.sections for a in part.assets] == [str(n) for n in range(63)]
    monkeypatch.setattr(config, "FILTER_LIMIT", 20)
    view = filter_view(s, "Hjemme", city="x")
    assert "20 nyeste" in view.title and view.total == 20


def test_all_videos_in_immich(win):  # noqa: F811
    from test_ui import wait
    win.fake.videos = {"12-1", "11-2"}
    real = Knows.__call__

    class Counts(Knows):
        def __call__(self, req):
            return httpx.Response(200, json={"videos": 2}) if req.url.path.endswith("/assets/statistics") else real(self, req)
    win.fake.__class__ = Counts
    win.reload(tree_only=True)
    win.until(lambda: rows(win, "Kamera") and item(win, "Alle videoer").data(0, COUNT) == 2)
    assert win.tree.topLevelItem(1).text(0) == "Alle videoer"
    win.tree.setCurrentItem(item(win, "Alle videoer"))
    win.until(lambda: win.view_title.text() == "Alle videoer" and {a.id for a in win.box.loaded_assets()} == win.fake.videos)
    assert win.kind.isHidden() and "2" in win.view_count.text() and "video" in win.view_count.text()
    win.tree.setCurrentItem(item(win, "Alle bilder"))
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert not win.kind.isHidden() and "bilder" in win.view_count.text()
    wait(20)


def test_all_videos_on_this_pc(local):  # noqa: F811
    open_local(local)
    with local.client.write() as db:
        gone = db.execute("SELECT id FROM files ORDER BY taken LIMIT 1").fetchone()["id"]
        db.execute("UPDATE files SET image = 0 WHERE id = ?", (gone,))
    local.reload(tree_only=True)
    local.until(lambda: item(local, "Alle videoer").data(0, COUNT) == 1)
    local.kind.setCurrentIndex(1)                               # only pictures: it does not count here
    local._arrange()
    local.tree.setCurrentItem(item(local, "Alle videoer"))
    local.until(lambda: [a.id for a in local.box.loaded_assets()] == [gone])


def test_suggestions_in_immich(win):  # noqa: F811
    knowing(win)
    win.mode.setCurrentIndex(3)
    win.search.setText("kvittering")
    win._search()
    assert win._searches() == win.conf["searches_immich"] == [["kvittering", 3]] and not win.conf["searches"]
    win.until(lambda: any(f.get("ocr") == "kvittering" for f in win.fake.filters) and not win._on_way)
    box, asked = win.suggestions, len(win.fake.filters)
    win.search.setFocus()
    for words, name, group in (("trom", "Tromsø", "Norge"), ("spa", "Spania", "Steder")):
        win.search.setText(words)
        box.offer()
        assert [(box.item(n).data(WHAT).name, box.item(n).data(WHAT).group) for n in range(box.count())] == [(name, group)]
    assert len(win.fake.filters) == asked                       # the server is not asked while the user types
    box.choose(box.item(0))
    win.until(lambda: win.view_title.text() == "Spania" and any(f.get("country") == "Spania" for f in win.fake.filters))
    win.mode.setCurrentIndex(0)
    win._to_search()
    box.choose(box.item(0))
    assert win.mode.currentIndex() == 3 and win.search.text() == "kvittering"
    win._use(win.client)                                        # one that does not read what is in the pictures
    win._search_again("kvittering", 3)
    assert win.mode.currentIndex() == 0
