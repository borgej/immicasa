"""The map. No test asks the real servers: the pieces come from a transport that answers here."""

import os
import time

import httpx
import pytest
from PySide6.QtCore import QBuffer, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from core import config
from core.atlas import Atlas
from core.places import to_world
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui import info


def piece() -> bytes:
    image = QImage(256, 256, QImage.Format.Format_RGB32)
    image.fill(QColor("#e8e0d0"))
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(b, "PNG")
    return bytes(b.data())


class World:
    def __init__(self):
        self.asked, self.status = [], 200
        self.png = piece()

    def __call__(self, request):
        self.asked.append(request)
        if request.url.path == "/search":
            return httpx.Response(200, json=[{"display_name": "Tromsø, Norge", "lat": "69.65", "lon": "18.96", "boundingbox": ["69.6", "69.7", "18.8", "19.1"]}])
        return httpx.Response(self.status, content=self.png)


@pytest.fixture
def world(tmp_path):
    w = World()
    w.atlas = Atlas(tmp_path / "map", transport=httpx.MockTransport(w))
    yield w
    w.atlas.close()


def test_a_piece_is_kept_for_a_week_and_an_old_one_is_better_than_none(world):
    a = world.atlas
    assert a.tile(3, 1, 2) == world.png == a.tile(3, 1, 2) and len(world.asked) == 1
    assert world.asked[0].headers["User-Agent"].startswith("ImmiCasa/") and "3/1/2" in str(world.asked[0].url)
    path = a.folder / "3" / "1" / "2.png"
    os.utime(path, (time.time() - 8 * 86400,) * 2)
    world.status = 304
    assert a.tile(3, 1, 2) == world.png and "If-Modified-Since" in world.asked[1].headers
    assert a.tile(3, 1, 2) and len(world.asked) == 2                # it is as good as new
    os.utime(path, (time.time() - 8 * 86400,) * 2)
    world.status = 500
    assert a.tile(3, 1, 2) == world.png
    with pytest.raises(httpx.HTTPError):
        a.tile(3, 1, 3)
    os.utime(path, (time.time() - 61 * 86400,) * 2)
    a.tidy()
    assert not path.exists()


def test_the_same_search_is_asked_once(world):
    assert world.atlas.search("Tromsø", "no")[0].name == world.atlas.search(" tromsø ", "no")[0].name == "Tromsø, Norge"
    assert len(world.asked) == 1


def test_a_little_map_comes_under_a_place(win, world, monkeypatch):
    dto = {"localDateTime": "2024-05-10T12:00:00", "originalFileName": "hemmelig.jpg", "width": 400, "height": 300,
           "exifInfo": {"latitude": 69.6492, "longitude": -18.9553}}
    win.viewer.facts._atlas = world.atlas
    win.viewer.facts.show_facts(info.describe(dto))
    cut = win.viewer.facts.findChild(info.Excerpt)
    assert cut is not None and cut.at == (69.6492, -18.9553) and not world.asked   # nothing is fetched until it is drawn
    cut.grab()                                                                     # as if it had been shown
    win.until(lambda: cut._pm is not None)
    assert any(f"/{config.MAP_EXCERPT_ZOOM}/" in r.url.path for r in world.asked)
    shown = []
    monkeypatch.setattr(win, "_show_map", lambda value, go_back=None: shown.append(value))
    QTest.mouseClick(cut, Qt.MouseButton.LeftButton)
    win.until(lambda: shown == [(69.6492, -18.9553)])
    shown.clear()
    QTest.keyClick(cut, Qt.Key.Key_Return)              # the keyboard does the same
    win.until(lambda: shown == [(69.6492, -18.9553)])


@pytest.fixture
def mapped(win, world):  # noqa: F811
    open_local(win)
    ids = [r[0] for r in win.client.db.execute("SELECT id FROM files ORDER BY taken DESC")]
    with win.client.write() as db:
        for n, i in enumerate(ids[:3]):
            db.execute("UPDATE files SET lat = ?, lon = ? WHERE id = ?", (*((69.65, 18.96), (69.651, 18.961), (59.9, 10.7))[n], i))
    win.map.pieces.atlas = win.map.atlas = world.atlas
    win._show_map()
    win.until(lambda: win.map.wall.points)
    return win, ids


def test_the_pictures_are_on_the_map_and_open_from_it(mapped):
    win, ids = mapped                           # noqa: F811
    wall = win.map.wall
    assert sorted(len(g.ids) for g in wall.groups) == [1, 2] and wall.seen() == ids[:3] and win.map.b_here.isEnabled()
    two = wall.groups[-1]
    wall.viewport().grab()
    win.until(lambda: wall.pieces._memory)
    QTest.mouseClick(wall.viewport(), Qt.MouseButton.LeftButton, pos=wall._box(two).center().toPoint())
    win.until(lambda: win.middle.currentWidget() is win.library and win.box.loaded_assets())
    assert [a.id for a in win.box.loaded_assets()] == ids[:2]
    zoom, x = wall.zoom, wall.x
    win.b_back.click()
    assert win.middle.currentWidget() is win.map and (wall.zoom, wall.x) == (zoom, x)


def test_dragging_zooming_and_keys(mapped):
    win, _ids = mapped                          # noqa: F811
    wall, opened = win.map.wall, []
    wall.opened.connect(opened.append)
    at = QPointF(100, 300)
    world_at = lambda: (wall.x + (at.x() - wall.middle().x()) / wall.size_now, wall.y + (at.y() - wall.middle().y()) / wall.size_now)
    was = world_at()
    wall.nearer(2, at)
    assert world_at() == pytest.approx(was)
    start = wall.spot(*to_world(59.9, 10.7))
    v = wall.viewport()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
    wall.move_by(0, 0)
    wall.move_by(50, 0)
    assert wall.spot(*to_world(59.9, 10.7)).x() == pytest.approx(start.x() - 50)
    QTest.keyClick(wall, Qt.Key.Key_Plus)
    QTest.keyClick(wall, Qt.Key.Key_Left)
    for _ in range(30):
        wall.nearer(1)
    assert wall.zoom == config.MAP_MOST and not win.map.b_in.isEnabled() or win.until(lambda: not win.map.b_in.isEnabled()) is None
    assert not opened


def test_a_search_goes_there_and_a_place_beside_a_picture_too(mapped, world):
    win, _ids = mapped                          # noqa: F811
    m = win.map
    m.search.setText("Tromsø")
    m._search()
    win.until(lambda: m.wall.zoom > 8)
    assert (m.wall.x, m.wall.y) == pytest.approx(to_world(69.65, 18.95), abs=1e-3)
    win._show_people()
    win._follow(("map", (59.9, 10.7), ""))
    assert win.middle.currentWidget() is m and (m.wall.x, m.wall.y) == pytest.approx(to_world(59.9, 10.7))


def test_without_a_net_it_says_so(mapped, world):
    win, _ids = mapped                          # noqa: F811
    world.status = 503
    win.map.wall.nearer(3)
    win.map.wall.viewport().grab()
    win.until(lambda: win.map.pieces.failing and "nett" in win.map.status.text())


def test_what_is_not_a_piece_of_map_is_not_kept(world):
    good, world.png = world.png, b"<html>log in to the hotel</html>"
    with pytest.raises(httpx.HTTPError):
        world.atlas.tile(3, 1, 2)
    path = world.atlas.folder / "3" / "1" / "2.png"
    assert not path.exists()
    world.png = good
    world.atlas.tile(3, 1, 2)
    path.write_bytes(good[:40])                                     # damaged on the disk
    assert world.atlas.tile(3, 1, 2) == good == path.read_bytes()


def test_the_map_asks_again_by_itself(mapped, world, monkeypatch):
    win, _ids = mapped                          # noqa: F811
    pieces = win.map.pieces
    monkeypatch.setattr(config, "MAP_RETRY", .2)
    pieces._again.setInterval(250)
    world.status = 503
    win.map.wall.nearer(3)
    win.map.wall.viewport().grab()
    win.until(lambda: pieces.failing)
    world.status = 200
    pieces.changed.connect(win.map.wall.viewport().grab)            # the window of a test is not drawn by itself
    win.until(lambda: not pieces.failing and pieces._memory)


def test_back_from_the_place_of_a_picture(mapped):
    win, ids = mapped                           # noqa: F811
    m = win.map
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win._follow(("map", (59.9, 10.7), ""))
    assert not m.b_back.isHidden()
    m.opened.emit(ids[:1])
    win.until(lambda: win.middle.currentWidget() is win.library and len(win.box.loaded_assets()) == 1)
    win.go_back()
    assert win.middle.currentWidget() is m and not m.b_back.isHidden()
    win.go_back()
    assert win.middle.currentWidget() is win.library and len(win.box.loaded_assets()) == 4
    win._show_map()
    assert m.b_back.isHidden()


def test_many_places_are_quick(mapped):
    import random
    win, _ids = mapped                          # noqa: F811
    wall, r = win.map.wall, random.Random(1)
    points = [(str(n), r.random(), r.uniform(.2, .8)) for n in range(50_000)]
    wall.show_points(points, {i: "map-" + i for i, _x, _y in points})
    wall.x, wall.y, wall.zoom = .999, .5, 12
    wall._group()
    began = time.perf_counter()
    for _ in range(20):
        wall.group_at(QPointF(300, 300))
        near = wall.seen()
    assert time.perf_counter() - began < .2
    top, bottom = wall._pads
    room = wall.viewport().rect().adjusted(0, top, 0, -bottom)
    assert near == [i for i, x, y in points if room.contains(wall.spot(x, y).toPoint())]


def test_a_large_group_in_immich_is_read_once():
    from core.api import ImmichError
    from core.library import chosen_view

    class Server:
        is_local, asked = False, []

        def buckets(self, **_f):
            self.asked.append("all")
            return []

        def asset(self, i):
            self.asked.append(i)
            if i == "3":
                raise ImmichError("gone")
            return {"id": i, "localDateTime": "2025-05-01T10:00:00", "type": "IMAGE", "isFavorite": False, "ownerId": "me"}
    c, known, ids = Server(), {}, [str(n) for n in range(80)]
    assert chosen_view(c, "x", ids, known).total == 79 and c.asked.count("all") == 1
    c.asked.clear()
    assert chosen_view(c, "x", ids, known).total == 79 and c.asked == ["3"]


def test_a_place_is_chosen_with_a_click_and_can_be_undone(mapped):
    win, ids = mapped                           # noqa: F811
    m, wall = win.map, win.map.wall
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    chosen = [win.box.loaded_assets()[n] for n in (0, 3)]           # one with a place, and one without
    was = win.client.places_of([a.id for a in chosen])
    win.place_pictures(chosen)
    assert win.middle.currentWidget() is m and not m.b_set.isHidden() and m.b_here.isHidden() and not m.b_set.isEnabled()
    win.until(lambda: wall.points and wall.zoom > 8)                # it starts where they are now
    QTest.mouseClick(wall.viewport(), Qt.MouseButton.LeftButton, pos=wall.middle().toPoint() + QPoint(40, 0))
    assert wall.pin and win.middle.currentWidget() is m             # a click on pictures does not open them now
    win.until(m.b_set.isEnabled)
    m.b_set.click()
    win.until(lambda: win.middle.currentWidget() is win.library)
    now = {i: (lat, lon) for i, lat, lon, _k in win.client.located()}
    assert now[chosen[0].id] == now[chosen[1].id] != was[chosen[0].id]
    win.regret()
    win.until(lambda: win.client.places_of([a.id for a in chosen]) == was)
    win._show_map()
    assert not wall.choosing and m.b_set.isHidden() and not m.b_here.isHidden()


def test_a_place_without_a_mouse_and_a_change_of_mind(mapped, world):
    win, ids = mapped                           # noqa: F811
    m, wall = win.map, win.map.wall
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    last = win.box.loaded_assets()[3]
    win.place_pictures([last])
    m.search.setText("Tromsø")
    m._search()
    win.until(lambda: wall.pin)
    QTest.keyClick(wall, Qt.Key.Key_Escape)
    assert win.middle.currentWidget() is not m and last.id not in [r[0] for r in win.client.located()]
    win.until(lambda: win.middle.currentWidget() is win.library or win.pages.currentWidget() is win.viewer)
    win.place_pictures([last], (59.9, 10.7))
    wall.setFocus()
    QTest.keyClick(wall, Qt.Key.Key_Return)
    assert wall.pin == pytest.approx(to_world(59.9, 10.7))
    QTest.keyClick(wall, Qt.Key.Key_Return)
    win.until(lambda: last.id in [r[0] for r in win.client.located()])
    assert win.client.asset(last.id)["exifInfo"]["latitude"] == pytest.approx(59.9)


def test_immich_gets_the_same_place_in_one_request():
    import json
    from core.api import ImmichClient
    asked = []

    def answer(request):
        asked.append((request.method, json.loads(request.content)))
        return httpx.Response(204)
    c = ImmichClient("http://immich.test", "k", read_only=False, transport=httpx.MockTransport(answer))
    c.put_places({"a": (1.0, 2.0), "b": (1.0, 2.0), "c": (3.0, 4.0), "d": None})
    assert asked == [("PATCH", {"ids": ["a", "b"], "latitude": 1.0, "longitude": 2.0}), ("PATCH", {"ids": ["c"], "latitude": 3.0, "longitude": 4.0})]


def test_the_name_of_the_picture_is_not_said_to_be_that_of_the_sidecar():
    """Immich 4.0.1 refuses the whole upload then."""
    import io
    from core.api import ImmichClient
    seen = []

    def answer(request):
        seen.append(request.read())
        return httpx.Response(201, json={"id": "a", "status": "created"})
    c = ImmichClient("http://immich.test", "k", read_only=False, transport=httpx.MockTransport(answer))
    for extra in (None, b"<x/>"):
        c.upload_asset("a.jpg", io.BytesIO(b"x"), "image/jpeg", "2024-05-17T15:34:12.000Z", "0" * 40, extra)
    assert [b'name="filename"' in x for x in seen] == [True, False] and b'filename="a.jpg.xmp"' in seen[1]


def test_it_is_stored_once_and_the_pictures_stay_chosen(mapped, monkeypatch):
    import threading
    win, _ids = mapped                          # noqa: F811
    m, wall, gate, asked = win.map, win.map.wall, threading.Event(), []
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win.box.select_all()
    chosen = list(win.box.selected)
    win.place_pictures()
    assert not win.box.selected
    m.cancel()
    assert list(win.box.selected) == chosen and win.focusWidget() is win.box
    win.place_pictures()
    m.replaced({chosen[0]: "new"})
    assert m._for == ["new", *chosen[1:]]
    m._for = chosen
    real = win.client.places_of
    monkeypatch.setattr(win.client, "places_of", lambda ids: (asked.append(ids), gate.wait(10), real(ids))[2])
    wall.put_pin(.5, .5)
    m._set()
    m._set()
    m.cancel()
    assert win.middle.currentWidget() is m and not m.b_cancel.isEnabled() and not m.b_set.isEnabled()
    gate.set()
    win.until(lambda: win.middle.currentWidget() is win.library)
    assert len(asked) == 1 and list(win.box.selected) == chosen


def test_the_pin_follows_the_keys(mapped):
    win, ids = mapped                           # noqa: F811
    m, wall = win.map, win.map.wall
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win.place_pictures(win.box.loaded_assets()[:1], (59.9, 10.7))
    wall.setFocus()
    QTest.keyClick(wall, Qt.Key.Key_Return)
    first = wall.pin
    QTest.keyClick(wall, Qt.Key.Key_Right)
    QTest.keyClick(wall, Qt.Key.Key_Return)
    assert wall.pin[0] > first[0] and win.middle.currentWidget() is m and not m._busy


@pytest.mark.parametrize("there, put", [(None, 1), (10.0, 0)])
def test_a_picture_immich_has_gets_the_place_if_it_has_none(tmp_path, there, put):
    from core import transfer
    path, places = tmp_path / "a.jpg", []
    path.write_bytes(b"x")

    class Server:
        def upload_asset(self, *_a):
            return {"id": "a", "status": "duplicate"}

        def asset(self, _i):
            return {"isTrashed": False, "exifInfo": {"latitude": there}}

        def put_places(self, p):
            places.append(p)
    assert transfer.send(Server(), path, extra=([], None, (1.0, 2.0))) == ("known", "a")
    assert places == [{"a": (1.0, 2.0)}] * put
