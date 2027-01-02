"""The whole window against a fake server. Nothing here can reach a real one."""

import json
import threading
import time

import httpx
import pytest
from PySide6.QtCore import QBuffer, QEvent, QEventLoop, QIODevice, QPoint, QPointF, QTimer, QUrl, Qt
from PySide6.QtGui import QFocusEvent, QIcon, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

import core.api
from core.config import GAP, ROW_FIT, TEXT_H
from core.tone import Tone
from ui import render
from ui import window as window_module
from ui.glass import Message


def jpeg():
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.darkCyan)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "JPG")
    return bytes(buf.data())


def tile():
    """A piece of map, so the atlas in a test window never asks the real OpenStreetMap."""
    image = QImage(64, 64, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.gray)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


class Fake:
    def __init__(self):
        self.writes, self.jpeg = [], jpeg()
        self.albums, self.asset, self.gate, self.fail, self.down, self.reads = [], {}, None, False, False, []
        self.people, self.counts, self.faces, self.filters, self.uploads = [], {}, [], [], []
        self.tags, self.duplicates, self.trash_on = [], [], True
        self.videos: set[str] = set()                   # ids like "12-3"
        self.refuse, self.status = (), "created"        # paths that fail; the answer to an upload
        self.edited: dict[str, list] = {}               # edits that were saved on each picture

    def __call__(self, req):
        path, q = req.url.path.removeprefix("/api"), req.url.params
        if not core.api.is_read(req.method, path):
            upload = (req.method, path) == ("POST", "/assets")
            if upload:
                self.uploads.append(req.read())
            self.writes.append((req.method, path, None if upload else json.loads(req.content or b"null")))
            if self.gate:
                assert self.gate.wait(5)
            if path in self.refuse:
                return httpx.Response(500, json={})
            if path == "/duplicates/resolve":
                return httpx.Response(500 if self.fail else 200, json=[
                    {"id": g["duplicateId"], "success": g["duplicateId"] not in self.refuse, "error": "unknown"}
                    for g in json.loads(req.content)["groups"]])
            if path == "/tags":
                return httpx.Response(500 if self.fail else 200, json=[
                    {"id": "id-" + v, "value": v, "name": v} for v in json.loads(req.content)["tags"]])
            if path.endswith("/edits") and not self.fail:
                self.edited[path.split("/")[2]] = (json.loads(req.content or b"{}") or {}).get("edits", [])
            made = {"id": "new", "status": self.status} if path in ("/assets", "/people") else []
            return httpx.Response(500 if self.fail else 200, json=made)
        self.reads.append(path)
        if path == "/timeline/buckets":
            self.filters.append(dict(q))
            return httpx.Response(200, json=[{"timeBucket": "2026-12-01", "count": 5}, {"timeBucket": "2026-11-01", "count": 3}])
        if path == "/timeline/bucket":
            n, m = (5, "12") if q["timeBucket"].startswith("2026-12") else (3, "11")
            return httpx.Response(200, json={
                "id": [f"{m}-{i}" for i in range(n)], "fileCreatedAt": ["2026-12-01T00:00:00"] * n,
                "isImage": [f"{m}-{i}" not in self.videos for i in range(n)], "isFavorite": [False] * n, "ratio": [4 / 3] * n, "duration": [None] * n,
                "thumbhash": [None] * n, "ownerId": ["me"] * n})
        if path.endswith("/thumbnail"):
            if self.down:
                raise httpx.ConnectError("down")
            return httpx.Response(200, content=self.jpeg)
        if path.endswith("/original"):
            return httpx.Response(200, content=self.jpeg)
        if path.startswith("/people/") and path.endswith("/statistics"):
            return httpx.Response(200, json={"assets": self.counts.get(path.split("/")[2], 0)})
        if path == "/faces":
            if path in self.refuse:
                return httpx.Response(403, json={})
            return httpx.Response(200, json=self.faces)
        if path == "/search/metadata":
            asked = json.loads(req.content)
            self.filters.append(asked)
            return httpx.Response(200, json={"assets": {"items": [
                {"id": i, "localDateTime": f"2026-{i[:2]}-01T00:00:00", "type": "VIDEO", "isFavorite": False, "ownerId": "me"}
                for i in sorted(self.videos, reverse=True)] if asked.get("type") == "VIDEO" else [], "nextPage": None}})
        if path == "/users/me":
            return httpx.Response(200, json={"id": "me"})
        if path.endswith("/edits"):
            return httpx.Response(200, json={"edits": self.edited.get(path.split("/")[2], getattr(self, "edits", []))})
        if path.startswith("/assets/"):
            return httpx.Response(200, json={
                "id": path.split("/")[2], "originalFileName": "x.jpg", "fileCreatedAt": "2026-12-01T09:00:00Z", "localDateTime": "2026-12-01T10:00:00",
                "width": 400, "height": 300, "isEdited": False, "thumbhash": None,
                "exifInfo": {"exifImageWidth": 400, "exifImageHeight": 300, "orientation": "1",
                             "description": "KAMERA   "}, **self.asset} | (
                {"isEdited": True} if self.edited.get(path.split("/")[2]) else {}))
        if path == "/people":
            return httpx.Response(200, json={"people": self.people, "hasNextPage": False})
        if path == "/albums":
            return httpx.Response(200, json=self.albums)
        if path == "/duplicates":
            return httpx.Response(200, json=self.duplicates)
        if path == "/server/features":
            return httpx.Response(200, json={"trash": self.trash_on})
        if path == "/server/media-types":
            return httpx.Response(200, json={"image": [".jpg", ".png"], "video": [".mp4"]})
        return httpx.Response(200, json=self.tags if path == "/tags" else {})


def wait(ms: int) -> None:
    """As in the app. QTest.qWait keeps Python's lock while it waits, so the other threads stand still."""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    fake = Fake()
    real = core.api.ImmichClient
    monkeypatch.setattr(window_module, "ImmichClient",
                        lambda s, k, ro: real(s, k, ro, httpx.MockTransport(fake)))
    real_atlas, piece = window_module.Atlas, tile()
    monkeypatch.setattr(window_module, "Atlas",
                        lambda folder, tiles="", search="": real_atlas(folder, tiles, search,
                                                                       transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=piece))))
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: True)
    w = window_module.Window(QIcon())
    for unseen in (w, w.colours.view().window()):
        unseen.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    w.fake = fake

    def until(check):
        end = time.time() + 15          # the parts of the suite run at the same time
        while not check():
            app.processEvents()
            assert time.time() < end, "timed out"
            time.sleep(0.002)
    w.until = until
    w.connect_to("http://immich.test", "k")
    until(lambda: len(w.box.loaded_assets()) == 8)
    yield w
    fake.gate = None
    w.viewer.edits = w.viewer.saved
    w.close()


def pick(w, *ids):
    w.box.selected.clear()
    w.box.selected.update((a.id, a) for a in w.box.loaded_assets() if a.id in ids)
    w.box.selection_changed.emit()


def test_starts_read_only_and_nothing_is_written(win):
    pick(win, "12-0")
    assert not win.b_trash.isEnabled() and not win.b_star.isEnabled() and not win.b_import.isEnabled()
    win.star(), win.trash(), win.add_to_album(), win.import_files()
    win.box.go_to((0, 0))
    win._open_viewer()
    win.until(lambda: win.viewer.info)
    win.viewer._apply(win.viewer.edits.turned(90))
    win.until(lambda: win.viewer._raw)
    assert not win.viewer.b_save.isEnabled()
    win.viewer.leave()
    assert win.pages.currentIndex() == 0 and win.fake.writes == []


def test_star_and_trash_with_held_pictures(win):
    win._toggle_read_only(False)
    pick(win, "12-0")
    win.hold()
    pick(win, "11-1")
    win.star()
    win.until(lambda: win.fake.writes)
    assert win.fake.writes.pop() == ("PATCH", "/assets", {"ids": ["12-0", "11-1"], "isFavorite": True})
    win.trash()
    win.until(lambda: len(win.box.loaded_assets()) == 6)
    assert win.fake.writes == [("DELETE", "/assets", {"ids": ["12-0", "11-1"], "force": False})]
    assert not win.held and win.tray() == []


def test_viewer_edits_only_the_open_picture(win):
    win._toggle_read_only(False)
    pick(win, "11-1")
    win.hold()
    win.box.go_to((0, 4))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v.info)
    v.step(1)                                   # crosses into the next month
    win.until(lambda: v.info and v.asset.id == "11-0")
    v._set_editing(True)
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    v.canvas.crop.setRight(0.5)
    v._crop_done()
    v._apply(v.edits.turned(90))
    assert (v.canvas.image.width(), v.canvas.image.height()) == (300, 200)
    v._save()
    win.until(lambda: v.saved == v.edits)
    assert win.fake.writes.pop() == ("PUT", "/assets/11-0/edits", {"edits": [
        {"action": "crop", "parameters": {"x": 0, "y": 0, "width": 200, "height": 300}},
        {"action": "rotate", "parameters": {"angle": 90}}]})
    win.trash([v.asset])
    win.until(lambda: v.asset and v.asset.id == "11-1")
    assert win.fake.writes == [("DELETE", "/assets", {"ids": ["11-0"], "force": False})]


# ---- regressions from the first code review

def open_viewer(w, pos):
    w.box.go_to(pos)
    w._open_viewer()
    w.until(lambda: w.viewer.info)
    end = time.time() + 5                       # some of them have no picture to wait for
    w.until(lambda: w.viewer._base is not None or w.viewer.showing_video or time.time() > end)
    return w.viewer


def test_read_only_switched_on_while_connecting(win):
    win._toggle_read_only(False)
    win.connect_to("http://immich.test", "k")
    win._toggle_read_only(True)
    old = win.client
    win.until(lambda: win.client is not old and win.box.loaded_assets())
    assert win.client.read_only


def test_menus_survive_many_background_tasks(win):
    for _ in range(300):
        win.tasks.run(lambda: None)
        QMenu().addAction("x", win.hold)
    win.tasks.pool.waitForDone()


@pytest.mark.parametrize("answer,closes,writes", [("Cancel", False, 0), ("Discard", True, 0), ("Save", True, 1)])
def test_closing_asks_about_unsaved_edits(win, monkeypatch, answer, closes, writes):
    win._toggle_read_only(False)
    v = open_viewer(win, (0, 0))
    v._apply(v.edits.turned(90))
    monkeypatch.setattr(v, "_ask_save", lambda: getattr(QMessageBox.StandardButton, answer))
    win.close()
    if closes:
        win.until(lambda: not win.isVisible())
    assert win.isVisible() is not closes and len(win.fake.writes) == writes


def test_caption_is_sent_only_when_typed_and_can_be_retried(win, monkeypatch):
    monkeypatch.setattr(Message, "warning", lambda *a: None)
    win._toggle_read_only(False)
    v = open_viewer(win, (0, 0))
    v._save_caption()
    assert win.fake.writes == []
    win.fake.fail = True
    v.caption.setText("Jul")
    v.caption.setModified(True)
    v._save_caption()
    win.until(lambda: v.caption.isModified())
    win.fake.fail = False
    v._save_caption()
    win.until(lambda: v.info["exifInfo"]["description"] == "Jul")
    assert win.fake.writes == [("PATCH", "/assets", {"ids": ["12-0"], "description": "Jul"})] * 2


def test_late_trash_keeps_the_open_picture_and_its_edits(win):
    win._toggle_read_only(False)
    v = open_viewer(win, (0, 0))
    win.fake.gate = threading.Event()
    win.trash([v.asset])
    v.step(1)
    win.until(lambda: v.info)
    edits = v.edits.turned(90)
    v._apply(edits)
    win.fake.gate.set()
    win.until(lambda: len(win.box.loaded_assets()) == 7)
    assert v.asset.id == "12-1" and v.pos == (0, 0) and v.edits == edits


def test_late_restore_leaves_another_view_alone(win):
    win._toggle_read_only(False)
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Papirkurv", trash=True), "x")
    win.until(lambda: win.box.view_data and win.box.view_data.trash and len(win.box.loaded_assets()) == 8)
    pick(win, "12-0")
    win.fake.gate = threading.Event()
    win.trash()
    win._open_all()
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    win.fake.gate.set()
    win.until(lambda: win._stale)
    assert len(win.box.loaded_assets()) == 8


def test_all_pictures_are_refetched_after_a_change_elsewhere(win):
    win._toggle_read_only(False)
    c, old = win.client, win._all
    win._fetch_view(lambda: window_module.timeline_view(c, "Med stjerne", isFavorite=True), "x")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    pick(win, "12-0")
    win.trash()
    win.until(lambda: len(win.box.loaded_assets()) == 7)
    win._open_all()
    win.until(lambda: win.box.view_data is win._all)
    assert win._all is not old


def test_reload_does_not_swap_pictures_under_the_viewer(win):
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Med stjerne", isFavorite=True), "x")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    view, _v = win.box.view_data, open_viewer(win, (1, 1))
    win.reload()
    win.until(lambda: win._copied)
    assert win.box.view_data is view


def test_thumbnails_come_back_after_an_outage(win):
    a = win.box.loaded_assets()[0]
    win.thumbs._memory.clear()
    win.fake.down = True
    key = a.cache_key + "x"                     # not in the disk cache
    win.thumbs.want([(key, "asset", a.id)])
    win.until(lambda: key in win.thumbs._failed)
    win.fake.down = False
    win.thumbs.forget_failures()
    win.thumbs.want([(key, "asset", a.id)])
    win.until(lambda: win.thumbs.get(key))


def test_viewer_in_the_trash_says_restore(win):
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Papirkurv", trash=True), "x")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert open_viewer(win, (0, 0)).b_trash.text().replace("&", "") == "Gjenopprett"


def test_turn_then_crop_before_the_original_arrives(win):
    win.fake.asset = {"isEdited": True}
    win.fake.edits = [{"action": "crop", "parameters": {"x": 0, "y": 0, "width": 200, "height": 300}}]
    v = open_viewer(win, (0, 0))
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    assert (v.canvas.image.width(), v.canvas.image.height()) == (300, 400)


def test_the_crop_frame_shows_what_it_will_become(win):
    v = open_viewer(win, (0, 0))
    v._set_editing(True)
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    assert v.canvas._crop_words() == "400 x 300"             # the whole picture
    v.canvas.crop.setRight(0.5)
    assert v.canvas._crop_words() == "200 x 300"
    v.canvas.grab()                                          # and it is drawn without trouble


def test_albums_with_the_same_name(win, monkeypatch):
    win._toggle_read_only(False)
    win.albums = [{"id": i, "albumName": "Ferie", "assetCount": n} for i, n in (("A1", 3), ("A2", 9))]
    pick(win, "12-0")
    monkeypatch.setattr(window_module, "pick", lambda _s, _t, _l, items: (items[1], True))
    win.add_to_album()
    win.until(lambda: win.fake.writes)
    assert win.fake.writes == [("PUT", "/albums/A2/assets", {"ids": ["12-0"]})]


def test_slideshow_without_pictures_closes(win):
    for a in win.box.loaded_assets():
        a.is_image = False
    from ui.slideshow import Slideshow
    show = Slideshow(win.client, win.tasks, win.box, (0, 0))
    show.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    show.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    show.start()
    assert not show.isVisible()


# ---- the wall of pictures

def test_rows_fill_the_width_and_keep_every_picture(win):
    box = win.box
    for a, ratio in zip(box.loaded_assets(), (0.75, 1.5, 9.0, 0.1, 1.0, 1.33, 0.66, 1.78)):
        a.ratio = ratio
    for cell in (110, 190, 360):
        box.set_cell(cell)
        for si, s in enumerate(box._sections()):
            rows = box._rows_of(si)
            assert sum(n for _y, _h, _first, n, _scale in rows) == s.count
            for n, row in enumerate(rows):
                h, cells = row[1], box._cells_of(si, row)
                right = cells[-1][0] + cells[-1][1]
                assert h <= cell * ROW_FIT + 1 and right <= box._width() + 20 + 2
                if n < len(rows) - 1:
                    assert abs(right - (box._width() + 20)) <= 2
        for pos in ((0, 0), (0, 4), (1, 2)):
            r = box._cell_rect(*pos)
            assert pos in [(si, i) for si, i, _r in box._cells(r.top(), r.bottom())]


def test_arrow_keys_reach_every_row_and_stop_at_the_ends(win):
    box = win.box
    box.resize(500, 500)
    box.go_to((0, 0))
    seen = [box.position()]
    for _ in range(30):
        box._move("down", False)
        seen.append(box.position())
    assert seen == sorted(seen) and seen[-1][0] == 1
    for _ in range(30):
        box._move("up", False)
    assert box.position()[0] == 0 and box._place(*box.position())[0] == 0


def test_ticks_collect_pictures_and_the_tray_follows(win):
    from PySide6.QtTest import QTest
    box = win.box
    assert not win.tray_bar.isVisible()
    for i in (0, 2):
        corner = box._cell_rect(0, i).topLeft()
        QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, pos=corner + QPoint(12, 12))
    assert list(box.selected) == ["12-0", "12-2"]
    win.until(win.tray_bar.isVisible)
    win.clear_tray()
    assert not win.tray_bar.isVisible()


def test_long_file_names_do_not_widen_the_panel(win):
    win.fake.asset = {"originalFileName": "x" * 200 + ".jpg"}
    v = open_viewer(win, (0, 0))
    v._set_editing(True)
    QApplication.processEvents()
    assert v.facts.sizeHint().width() <= 260 and v.b_crop.mapTo(v.side, QPoint(34, 0)).x() <= 272


def test_leaving_for_the_faces_page_drops_a_late_view(win):
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Med stjerne", isFavorite=True), "x")
    win._show_people()
    win.tasks.pool.waitForDone()
    QApplication.processEvents()
    assert win.middle.currentWidget() is win.people
    win._open_all()
    assert win.middle.currentIndex() == 0 and win.box.view_data is win._all


# ---- found in review of the new interface

def test_the_tray_never_catches_a_double_click(win):
    from PySide6.QtTest import QTest
    guard = Qt.WidgetAttribute.WA_TransparentForMouseEvents
    corner = win.box._cell_rect(0, 1).center()
    QTest.mouseClick(win.box.viewport(), Qt.MouseButton.LeftButton, pos=corner)
    assert not win.tray_bar.isVisible()             # not until a second click can no longer be a double-click
    win.until(win.tray_bar.isVisible)
    assert win.tray_bar.testAttribute(guard)
    win.until(lambda: not win.tray_bar.testAttribute(guard))


def test_moving_into_a_loading_month_drops_the_old_selection(win):
    box = win.box
    section = box._sections()[1]
    assets, section.assets, section.loading = section.assets, None, True
    box.section_loaded(section)
    box.go_to((0, 4))
    box._move(1, False)
    assert box.position() == (1, 0) and not box.selected and win.tray() == []
    section.assets = assets
    box.section_loaded(section)
    assert list(box.selected) == ["11-0"]


def test_a_month_that_shrank_does_not_break_the_cursor(win):
    box = win.box
    section = box._sections()[1]
    first = section.assets[:1]
    section.assets = None
    box._cursor = (1, 2)
    section.assets, section.count = first, 1
    box.section_loaded(section)
    assert box.position() == (1, 0)
    box._move("up", False)
    assert box.position()[0] == 0


def test_layout_settles_at_every_height(win):
    box = win.box
    for a in box.loaded_assets():
        a.ratio = 1.5
    count, real = [0], box._relayout

    def counted():
        count[0] += 1
        real()
    box._relayout = counted
    for height in range(560, 1000, 4):
        win.resize(1360, height)
        QApplication.processEvents()
        count[0] = 0
        for _ in range(8):
            QApplication.processEvents()
        assert count[0] <= 1, height


def test_no_stars_in_the_trash(win):
    win.resize(win._tray_needs(), 800)                  # room for the words
    win._toggle_read_only(False)
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Papirkurv", trash=True), "Papirkurv")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    pick(win, "12-0")
    win.star()
    win.tasks.pool.waitForDone()
    assert win.fake.writes == [] and win.b_trash.text().replace("&", "") == "Gjenopprett" and "tilbake" in win.b_trash.toolTip()


def test_f5_recovers_a_blank_library_and_keeps_the_month(win):
    win._blank("Alle bilder", "Kunne ikke koble til")
    assert win.view_count.text() == ""
    win.reload()
    win.until(lambda: win.box.view_data is not None)
    assert win.view_count.text() == "8 bilder"
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    win.resize(1000, 600)
    win.box.set_cell(360)
    win.box.scroll_to_bucket("2026-11")
    before = win.box.place()[0]
    shown = win.box.view_data
    win.reload()
    win.until(lambda: win.box.view_data not in (None, shown))
    assert win.box.place()[0] == before


def test_f5_stays_on_the_faces_page(win):
    win._show_people()
    old = win._all
    win.reload()
    win.until(lambda: win._all is not old)
    assert win.middle.currentWidget() is win.people


def test_clicking_the_chosen_year_again_goes_back_to_it(win):
    from PySide6.QtTest import QTest
    win.resize(1000, 600)
    win.box.set_cell(360)
    item = win._item_for(win.tree.invisibleRootItem(), ("jump", "2026-11"))
    win.tree.expandAll()
    win.tree.scrollToItem(item)
    for _ in range(2):
        QTest.mouseClick(win.tree.viewport(), Qt.MouseButton.LeftButton, pos=win.tree.visualItemRect(item).center())
        there = win.box.verticalScrollBar().value()
        assert there > 0
        win.box.verticalScrollBar().setValue(0)


def test_counts_follow_the_trash(win):
    win._toggle_read_only(False)
    pick(win, "11-0", "11-1", "11-2")
    win.search.setFocus()
    win.trash()
    win.until(lambda: len(win.box.loaded_assets()) == 5)
    assert win.view_count.text() == "5 bilder" and len(win.timeline.sections) == 1


def test_viewer_buttons_wait_for_the_picture(win):
    win._toggle_read_only(False)
    v = open_viewer(win, (0, 0))
    v.asset = None
    v._refresh()
    assert not v.b_star.isEnabled() and not v.b_trash.isEnabled()


def test_every_full_row_follows_the_size_slider(win):
    box = win.box
    heights = []
    for cell in (120, 150, 200):
        box.set_cell(cell)
        heights.append([row[1] for si, _s in enumerate(box._sections()) for row in box._rows_of(si)[:-1]])
        assert set(heights[-1]) <= {cell}
    assert any(heights)


def test_newest_button_leads_to_the_top(win):
    win.resize(700, 420)
    win.box.set_cell(360)
    QApplication.processEvents()
    bar = win.box.verticalScrollBar()
    assert bar.maximum() > 0 and not win.b_newest.isEnabled()
    bar.setValue(bar.maximum())
    assert win.b_newest.isEnabled()
    win.b_newest.click()
    assert bar.value() == 0 and win.box.at_newest() and not win.b_newest.isEnabled()


# ---- people

def person(ident, name):
    return {"id": ident, "name": name, "isHidden": False, "isFavorite": False}


def face(ident="f1", who=None):
    return {"id": ident, "person": who, "imageWidth": 400, "imageHeight": 300,
            "boundingBoxX1": 40, "boundingBoxY1": 30, "boundingBoxX2": 120, "boundingBoxY2": 120}


def test_people_and_labels_come_before_the_folders_in_the_side_list(win, monkeypatch):
    real = win.client.folder_tree
    monkeypatch.setattr(win.client, "folder_tree", lambda: real() or [{"id": "/a", "name": "a", "parent": None, "count": 1}])
    monkeypatch.setattr(win.client, "tags", lambda: [{"id": "t", "name": "Tur", "value": "Tur", "parentId": None}])
    win.reload(tree_only=True)
    root = win.tree.invisibleRootItem()
    order = lambda: [root.child(i).text(0) for i in range(root.childCount())]
    win.until(lambda: "Etiketter" in order() and "Mapper" in order())
    assert order()[:5] == ["Alle bilder", "Alle videoer", "Med stjerne", "Denne dagen", "Personer"]
    assert order()[order().index("Kart"):order().index("Mapper") + 1] in (["Kart", "Etiketter", "Mapper"], ["Kart", "Steder", "Etiketter", "Mapper"])


def test_people_in_the_side_list(win):
    win.conf["people_by"] = "name"
    win.fake.people = [person("a", "Åse"), person("b", "bo"), person("c", "Carl"), person("d", "")]
    win.reload()
    top = lambda: next(i for _p, i in win.tree._all(win.tree.invisibleRootItem()) if i.data(0, window_module.ROLE) == ("people",))
    win.until(lambda: win.people.list.count() == 3)
    names = lambda: [top().child(n).text(0) for n in range(top().childCount())]
    assert names() == ["bo", "Carl", "Åse"] and not top().isExpanded()
    top().setExpanded(True)
    win.tree.setCurrentItem(top().child(1))
    win.until(lambda: not win._on_way)
    assert win.view_title.text() == "Carl" and win.middle.currentWidget() is win.library
    assert any("c" == f.get("personId") for f in win.fake.filters)
    win.fake.people[2]["name"] = "Anne"         # a new name: still chosen, and in its new place
    win.reload()
    win.until(lambda: names() == ["Anne", "bo", "Åse"])
    assert win.tree.currentItem() is top().child(0) and top().isExpanded()
    win.until(lambda: win.view_title.text() == "Anne")


def test_people_are_sorted_by_pictures_and_by_name(win):
    win.fake.people = [person("a", "Åse"), person("b", "Bo"), person("c", "Carl")]
    win.fake.counts = {"a": 2, "b": 5, "c": 9}
    win.reload(tree_only=True)
    win.until(lambda: win.people.list.count() == 3)
    win._show_people()
    win.until(lambda: win.people.counts)
    names = lambda: [win.people.list.item(i).text() for i in range(3)]
    assert names() == ["Carl", "Bo", "Åse"]
    win.people.order.setCurrentIndex(1)
    assert names()[:2] == ["Bo", "Carl"] and win.conf["people_by"] == "name"


def viewing(win, writable=False, **asset):
    win.fake.asset = asset
    if writable:
        win.client.read_only = False
    win.box.go_to((0, 1))
    win._open_viewer()
    win.until(lambda: win.viewer.info and win.viewer._plain is not None)
    return win.viewer


def test_links_beside_the_picture_and_the_way_back(win):
    bo = person("b", "Bo")
    win.fake.faces = [face(who=bo)]
    v = viewing(win)
    assert [f["id"] for f in v.faces.faces] == ["f1"]
    v.linked.emit(("person", "b", "Bo"))
    win.until(lambda: any(f.get("personId") == "b" for f in win.fake.filters))
    win.until(lambda: win.box.view_data is not None and win.box.view_data is not win._all)
    assert win.pages.currentWidget() is not v and not win.b_back.isHidden()
    win.b_back.click()
    win.until(lambda: win.pages.currentWidget() is v)
    assert v.asset.id == "12-1" and win.box.view_data is win._all
    v.linked.emit(("filter", {"city": "Tromsø"}, "Tromsø"))
    win.until(lambda: any(f.get("city") == "Tromsø" for f in win.fake.filters))
    assert not win.fake.writes


def test_the_name_is_shown_where_the_mouse_is(win):
    from PySide6.QtTest import QTest
    small = {**face("f2"), "boundingBoxX1": 60, "boundingBoxX2": 100, "boundingBoxY1": 50, "boundingBoxY2": 90}
    win.fake.faces = [face(who=person("b", "Bo")), small, {**face("f3", {**person("h", "Hemmelig"), "isHidden": True}), "boundingBoxX1": 300, "boundingBoxX2": 390}]
    v = viewing(win)
    c = v.canvas

    def over(x, y):
        t = c.target()
        at = QPointF(t.x() + x * t.width(), t.y() + y * t.height())
        QApplication.sendEvent(c, QMouseEvent(QEvent.Type.MouseMove, at, at, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        return c.focus_name
    assert over(.12, .12) == "Bo" and c.focus_box.left() == .1
    c.grab()                                            # it can be drawn
    assert over(.2, .22) == "Ukjent"                    # the smallest one, and nobody knows who it is
    assert over(.6, .6) == "" and c.focus_box is None
    assert over(.85, .2) == ""                          # hidden
    assert over(-.01, .12) == ""                        # beside the picture
    over(.12, .12)
    QApplication.sendEvent(c, QEvent(QEvent.Type.Leave))
    assert c.focus_box is None
    over(.12, .12)
    v.step(1)
    assert c.focus_box is None                          # another picture
    win.until(lambda: v.info and v.faces.faces)
    win.fake.faces = [face(who=person("b", "Bo"))]
    v.faces.show_faces(win.fake.faces, False)
    assert over(.12, .12) == "Bo"
    c.zoom(2)                                           # with the keyboard: something else may be there now
    assert c.focus_box is None
    c.zoom(0)
    over(.12, .12)
    v.toggle_editing()                                  # with the keyboard, and the mouse has not moved
    assert v.editing and c.focus_box is None and over(.12, .12) == ""


def test_faces_can_be_added_named_and_removed(win, monkeypatch):
    from PySide6.QtCore import QRectF
    from ui import viewer as viewer_module
    monkeypatch.setattr(viewer_module, "ask", lambda *a, **_: True)
    win.fake.faces = [face(who=person("u", ""))]
    v = viewing(win, writable=True)
    monkeypatch.setattr(v, "_ask_person", lambda _box, *_a: (None, "Kari"))
    v.b_person.click()
    assert v.canvas.marking
    v.canvas.marked.emit(QRectF(.1, .2, .5, .4))
    win.until(lambda: len(win.fake.writes) == 2)
    assert win.fake.writes[0] == ("POST", "/people", {"name": "Kari"})
    assert win.fake.writes[1] == ("POST", "/faces", {
        "assetId": "12-1", "personId": "new", "x": 40, "y": 60, "width": 200, "height": 120,
        "imageWidth": 400, "imageHeight": 300})
    v._name_face(win.fake.faces[0])             # Kari was just made, so this is her
    win.until(lambda: len(win.fake.writes) == 3)
    assert win.fake.writes.pop() == ("PUT", "/faces/new", {"id": "f1"})
    monkeypatch.setattr(v, "_ask_person", lambda _box, *_a: (None, "Siri"))
    v._name_face(win.fake.faces[0])
    win.until(lambda: len(win.fake.writes) == 3)
    assert win.fake.writes[2] == ("PATCH", "/people/u", {"name": "Siri"})
    monkeypatch.setattr(v, "_ask_person", lambda _box, *_a: ("b", "Bo"))
    v._name_face(win.fake.faces[0])
    win.until(lambda: len(win.fake.writes) == 4)
    assert win.fake.writes[3] == ("PUT", "/faces/b", {"id": "f1"})
    v._remove_face(win.fake.faces[0])
    win.until(lambda: len(win.fake.writes) == 5)
    assert win.fake.writes[4] == ("DELETE", "/faces/f1", {"force": False})


def test_read_only_locks_faces_and_copies(win):
    win.fake.faces = [face()]
    v = viewing(win)
    v._auto("lucky")
    assert v.tone != Tone() and not v.b_person.isEnabled() and not v.b_copy.isEnabled()
    v._set_tone(Tone())
    assert not win.fake.writes


# ---- light, colour and effects

def test_light_is_saved_as_a_copy_and_the_original_is_left_alone(win):
    v = viewing(win, writable=True)
    v.sliders["brightness"].setValue(40)
    v._look("bw")
    assert not v.b_copy.isHidden() and not v.b_save.isHidden()
    v.b_copy.click()
    win.until(lambda: v.tone == Tone() and not v._copies)
    assert [w[:2] for w in win.fake.writes] == [("POST", "/assets"), ("PUT", "/assets/copy"), ("PATCH", "/assets")]
    assert win.fake.writes[1][2]["sourceId"] == "12-1" and win.fake.writes[1][2]["targetId"] == "new"
    body = win.fake.uploads[0]
    assert b"x (redigert).jpg" in body
    start = body.index(b"\xff\xd8")
    image = QImage.fromData(body[start:body.rindex(b"\xff\xd9") + 2])
    c = image.pixelColor(200, 150)
    assert (image.width(), image.height()) == (400, 300) and max(c.getRgb()[:3]) - min(c.getRgb()[:3]) < 6


def test_light_can_be_saved_in_the_place_of_the_picture(win):
    v = viewing(win, writable=True, visibility="archive", tags=[{"id": "t", "value": "Tur"}])
    v._set_editing(True)
    v.sliders["brightness"].setValue(40)
    v.b_save.click()
    win.until(lambda: not v._copies)
    writes = win.fake.writes
    assert [w[:2] for w in writes] == [("POST", "/assets"), ("PUT", "/assets/copy"), ("PATCH", "/assets"), ("PUT", "/tags"),
                                       ("PUT", "/tags/assets"), ("DELETE", "/assets")]
    assert writes[1][2]["sharedLinks"] and writes[2][2]["visibility"] == "archive" and writes[5][2] == {"ids": ["12-1"], "force": False}
    assert b"x.jpg" in win.fake.uploads[0] and b"redigert" not in win.fake.uploads[0]
    assert v.asset.id == "new" and win.box.find("new") == (0, 1) and win.box.find("12-1") is None and v.editing
    win.until(lambda: v.info and v._plain is not None)
    assert v.info["id"] == "new" and not v.unsaved and list(win.box.selected) == ["new"]


@pytest.mark.parametrize("what", ["/assets/copy", "/tags", "trash"])
def test_the_old_picture_stays_until_the_new_one_has_everything(win, monkeypatch, what):
    told = []
    monkeypatch.setattr(Message, "warning", lambda *a: told.append(a))
    v = viewing(win, writable=True, tags=[{"id": "t", "value": "Tur"}])
    win.viewer.notice.connect(told.append)
    if what == "trash":
        win.fake.trash_on = False
    else:
        win.fake.refuse = (what,)
    v.sliders["brightness"].setValue(40)
    v.b_save.click()
    win.until(lambda: not v._copies)
    assert not any(w[0] == "DELETE" for w in win.fake.writes) and v.asset.id == "12-1" and len(told) == 2
    assert bool(win.fake.uploads) == (what != "trash")
    v._set_tone(Tone())


@pytest.mark.parametrize("facts", [{"originalFileName": "x.dng"}, {"originalFileName": "x.heic"}, {"originalFileName": "x.webp"}, {"originalFileName": "x.gif"}, {"livePhotoVideoId": "film"}])
def test_what_would_be_lost_can_only_be_saved_as_a_copy(win, facts):
    v = viewing(win, writable=True, **facts)
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    assert not v.b_save.isHidden() and v.b_save.isEnabled()         # Immich keeps the original of these itself
    v.sliders["brightness"].setValue(40)
    assert v.b_save.isHidden() and v.b_copy.isEnabled() and "kopi" in v.hint.text()
    v._discard()


def test_what_is_said_about_the_old_picture_meanwhile_follows(monkeypatch):
    """A caption or a label from another window, a phone, or the one who waits."""
    said = [{"tags": [{"id": "a", "value": "Tur"}], "exifInfo": {"description": "Før"}},
            {"tags": [], "exifInfo": {"description": "Ny tekst"}}]
    told = []

    class Client:
        def asset(self, _id):
            return {"fileCreatedAt": "2024-01-01T10:00:00.000Z", "localDateTime": "2024-01-01T10:00:00.000Z",
                    **(said.pop(0) if len(said) > 1 else said[0])}

        def __getattr__(self, name):
            return lambda *a, **k: told.append((name, a, k))
    render._hand_over(Client(), "old", "new")
    assert [n for n, *_ in told] == ["copy_details", "update_assets", "change_labels"] * 2
    assert told[-2][2]["description"] == "Ny tekst" and told[-1][1] == (["new"], [], ["Tur"])


def test_the_same_day_every_year_by_the_clock_where_it_was_taken():
    class Client:
        is_local, asked, hidden = False, [], ()

        def me(self):
            return {"id": "me"}

        def search(self, _words, _smart, _page, _size, **_f):
            return {"items": [{"id": "2026b", "ownerId": "me", "originalFileName": "Screenshot 1.png", "localDateTime": "2026-12-26T11:00:00.000Z"}]}

        def buckets(self, **_f):
            return [{"timeBucket": m, "count": 2} for m in ("2026-12-01", "2026-11-01", "2020-12-01", "2018-12-01")]

        def bucket(self, month, **_f):
            self.asked.append(month)
            days = {"2026": ("26T23:30", "26T10:00"), "2020": ("25T23:30", "24T10:00"), "2018": ("01T00:00", "02T00:00")}[month[:4]]
            return {"id": [month[:4] + "a", month[:4] + "b"], "fileCreatedAt": [f"{month[:8]}{d}:00.000Z" for d in days], "isImage": [True, False],
                    "isFavorite": [False] * 2, "ratio": [1] * 2, "duration": [None] * 2, "thumbhash": [None] * 2, "ownerId": ["me"] * 2,
                    "localOffsetHours": [1, 1]}
    c = Client()
    found = window_module.yearly_view(c, "2026-12-26")
    assert [(s.title, [a.id for a in s.assets]) for s in found.sections] == [("26. desember 2026", ["2026b"]), ("26. desember 2020", ["2020a"])]
    assert not any(s.count for s in window_module.yearly_view(c, "2026-12-26", colour="red").sections)      # they have no colours
    c.asked.clear()
    assert [s.title for s in window_module.yearly_view(c, "2026-12-26", ago=True).sections] == ["I dag, 26. desember 2026", "6 år siden, 26. desember 2020"]
    assert sorted(c.asked) == ["2018-12-01", "2020-12-01", "2026-12-01"]       # only the months it can be in
    assert [s.bucket[:4] for s in window_module.yearly_view(c, "2026-12-26", by="oldest").sections] == ["2020", "2026"]
    assert [s.bucket[:4] for s in window_module.yearly_view(c, "2026-12-26", kind="video").sections] == ["2026"]
    c.hidden = ("screenshot*",)
    ids = lambda view: [a.id for s in view.sections for a in s.assets]
    assert ids(window_module.yearly_view(c, "2026-12-26", ago=True)) == ["2020a"] and not ids(window_module.day_view(c, "2026-12-26"))
    assert ids(window_module.yearly_view(c, "2026-12-26", of="2026b")) == ["2026b", "2020a"]     # asked from the screenshot itself
    assert ids(window_module.yearly_view(c, "2026-12-26", of="2020a")) == ["2020a"]


def test_a_failed_copy_keeps_the_changes(win, monkeypatch):
    monkeypatch.setattr(Message, "warning", lambda *a: None)
    v = viewing(win, writable=True)
    v.sliders["gamma"].setValue(30)
    win.fake.fail = True
    v.b_copy.click()
    win.until(lambda: not v._copies)
    assert v.tone.gamma == 30 and v.unsaved
    v._set_tone(Tone())


def test_undo_and_redo_cover_light_and_turns(win):
    v = viewing(win)
    for value in (5, 10, 20):
        v.sliders["contrast"].setValue(value)
    v._apply(v.edits.turned(90))
    v._look("sepia")
    v._undo_one()
    assert v.tone.look == "" and v.edits.angle == 90
    v._undo_one()
    assert v.edits.angle == 0 and v.tone.contrast == 20
    v._undo_one()
    assert v.tone == Tone()
    for _ in range(3):
        v._redo_one()
    assert v.tone.look == "sepia" and v.edits.angle == 90 and v.tone.contrast == 20
    v._original()
    assert v.tone == Tone() and v.edits.angle == 0
    v._forget()


def test_crop_keeps_the_chosen_shape(win):
    v = viewing(win)
    v._set_editing(True)
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    for index, wanted in ((2, 1.0), (9, 16 / 9), (1, 4 / 3)):
        v.shape.setCurrentIndex(index)
        v._shape_chosen(index)
        for grip in ((1, 1), (-1, 0), (0, 1), (-1, -1)):
            box = v.canvas._shaped(v.canvas.crop, grip)
            assert abs(box.width() * 400 / (box.height() * 300) - wanted) < .01
            assert box.left() > -1e-6 and box.top() > -1e-6 and box.right() < 1 + 1e-6 and box.bottom() < 1 + 1e-6
    v._crop_cancel()


def test_a_new_face_after_a_saved_turn_uses_the_turned_picture(win, monkeypatch):
    from PySide6.QtCore import QRectF
    v = viewing(win, writable=True)
    v._apply(v.edits.turned(90))
    win.until(lambda: v._raw is not None)
    v.b_save.click()
    win.until(lambda: v.saved.angle == 90)
    assert (v._plain.width(), v._plain.height()) == (300, 400)
    monkeypatch.setattr(v, "_ask_person", lambda _box, *_a: ("b", "Bo"))
    v._marked(QRectF(.1, .2, .5, .4))
    win.until(lambda: win.fake.writes[-1][1] == "/faces")
    sent = win.fake.writes[-1][2]
    assert (sent["imageWidth"], sent["imageHeight"], sent["x"], sent["y"]) == (300, 400, 30, 80)


def test_no_marking_on_a_straightened_picture(win):
    v = viewing(win, writable=True)
    assert v.b_person.isEnabled()
    v.sliders["straighten"].setValue(50)
    assert not v.b_person.isEnabled()
    v._set_tone(Tone())


def test_light_waits_for_the_facts(win):
    v = viewing(win)
    info, v.info = v.info, None
    v._refresh()
    assert not v.sliders["gamma"].isEnabled() and not v.looks["bw"].isEnabled()
    v.info = info


def test_no_access_to_faces_still_allows_editing(win):
    win.fake.refuse = ("/faces",)
    v = viewing(win)
    assert v.b_crop.isEnabled() and v.faces.faces == []


def test_a_failed_face_makes_the_person_only_once(win, monkeypatch):
    told = []
    monkeypatch.setattr(Message, "warning", lambda *a: told.append(a))
    v = viewing(win, writable=True)
    win.fake.refuse = ("/faces",)
    for n in (1, 2):
        v._change_people(lambda: win.client.add_face("12-1", v._person_id((None, "Kari")), (0, 0, 9, 9), (400, 300)), "")
        win.until(lambda: len(told) == n)
    assert sum(w[1] == "/people" for w in win.fake.writes) == 1


def test_tools_rest_while_a_copy_is_saved(win):
    v = viewing(win, writable=True)
    v.sliders["gamma"].setValue(30)
    win.fake.gate = threading.Event()
    v.b_copy.click()
    assert not v.b_crop.isEnabled() and not v.sliders["gamma"].isEnabled() and not v.b_undo.isEnabled()
    win.close()                                 # waits, and keeps the changes until the copy has arrived
    assert v.tone.gamma == 30 and win.isVisible()
    win.fake.gate.set()
    win.until(lambda: not v._copies)
    assert v.tone == Tone() and not win.isVisible()


def test_a_copy_that_fails_after_moving_on_can_be_tried_again(win, monkeypatch):
    from ui import viewer as viewer_module
    asked = []

    def ask(*a, **_):
        asked.append(a)
        win.fake.fail = False
        return True
    monkeypatch.setattr(viewer_module, "ask", ask)
    monkeypatch.setattr(win.viewer, "_ask_save", lambda: QMessageBox.StandardButton.Save)
    v = viewing(win, writable=True)
    v.sliders["gamma"].setValue(30)
    win.fake.fail = True
    v.step(1)
    win.until(lambda: asked and not v._copies)
    assert v.asset.id == "12-2" and sum(w[1] == "/assets" and w[0] == "POST" for w in win.fake.writes) == 2


def test_a_copy_found_in_the_trash_is_restored(win):
    v = viewing(win, writable=True, isTrashed=True)
    win.fake.status = "duplicate"
    v.sliders["gamma"].setValue(30)
    v.b_copy.click()
    win.until(lambda: not v._copies)
    assert win.fake.writes[-1] == ("POST", "/trash/restore/assets", {"ids": ["new"]})


def test_the_copy_gets_the_date_and_place_from_immich(win):
    v = viewing(win, writable=True, localDateTime="1985-06-01T14:00:00.000Z", exifInfo={
        "exifImageWidth": 400, "exifImageHeight": 300, "orientation": "1", "latitude": 69.6, "longitude": 18.9,
        "dateTimeOriginal": "1985-06-01T12:00:00.000Z"})
    v.sliders["gamma"].setValue(30)
    v.b_copy.click()
    win.until(lambda: not v._copies)
    assert win.fake.writes[-1][2] == {"ids": ["new"], "latitude": 69.6, "longitude": 18.9,
                                      "dateTimeOriginal": "1985-06-01T14:00:00.000+02:00"}


def test_the_way_back_shows_a_refreshed_library(win):
    v = viewing(win)
    old = win._all
    v.linked.emit(("person", "b", "Bo"))
    win.until(lambda: win.box.view_data is not old)
    win._stale = True
    win.b_back.click()
    win.until(lambda: win._all is not old and win.box.view_data is win._all)
    assert not win._stale


def test_person_dialogs_are_thrown_away(win, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from ui.dialogs import PersonDialog
    monkeypatch.setattr(PersonDialog, "exec", lambda self: 0)
    for _ in range(3):
        win.viewer._ask_person(None)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not win.viewer.findChildren(PersonDialog)


def test_names_that_exist_are_offered_instead_of_a_new_person(win):
    from ui.dialogs import PersonDialog
    d = PersonDialog(win, [person("b", "Bo"), person("k", "Kari Nordmann"), person("k2", "Kari")], win.thumbs)
    d.name.setText("nord")
    assert d._picked() == ("k", "Kari Nordmann") and d.ok.text().replace("&", "") == "Velg"
    d.name.setText("  kari ")                   # the exact one, not the first one
    assert d._picked() == ("k2", "Kari") and d.new.isHidden()
    d.name.setText("KARI   nordmann")
    assert d._picked() == ("k", "Kari Nordmann") and d.new.isHidden()
    d.name.setText(" Ola  Hansen ")
    assert d._picked() == (None, "Ola Hansen") and d.ok.text().replace("&", "") == "Lag ny person"
    d.name.setText("kari")
    from PySide6.QtTest import QTest
    QTest.keyClick(d.name, Qt.Key.Key_Up)
    assert d._picked() == ("k", "Kari Nordmann")
    d.name.clear()
    assert d._picked() is None and not d.ok.isEnabled()
    d.deleteLater()


def test_the_server_is_asked_before_a_person_is_made(win, monkeypatch):
    from PySide6.QtCore import QRectF
    win.fake.faces = [face(who=person("u", ""))]
    v = viewing(win, writable=True)
    win.fake.people = [{**person("h", "Kari"), "isHidden": True}]       # not in the list on screen
    monkeypatch.setattr(v, "_ask_person", lambda _box, *_a: (None, "kari"))
    v._marked(QRectF(.1, .2, .5, .4))
    win.until(lambda: len(win.fake.writes) == 1)
    assert win.fake.writes[0][1] == "/faces" and win.fake.writes[0][2]["personId"] == "h"
    v._name_face(win.fake.faces[0])
    win.until(lambda: len(win.fake.writes) == 2)
    assert win.fake.writes[1] == ("PUT", "/faces/h", {"id": "f1"})


# ---- looking, editing, zooming and the settings

@pytest.fixture
def plain_prefs():
    from core.settings import DEFAULTS
    from ui import prefs
    yield prefs
    prefs.use(DEFAULTS)


def test_the_viewer_opens_for_looking_and_edits_on_request(win, monkeypatch):
    v = viewing(win)
    assert v.side.isHidden() and v.b_before.isHidden()
    v.b_edit.click()
    assert not v.side.isHidden() and v.b_edit.text().replace("&", "") == "Ferdig"
    v.step(1)
    win.until(lambda: v.info and v._plain is not None)
    assert v.editing                            # stays on from picture to picture
    v.sliders["gamma"].setValue(20)
    v.toggle_editing()                          # read-only: nothing can be saved, so the changes are dropped
    assert v.side.isHidden() and v.tone == Tone()
    win._close_viewer()
    win._open_viewer()
    assert not v.editing


def test_done_asks_about_unsaved_changes(win, monkeypatch):
    v = viewing(win, writable=True)
    B = QMessageBox.StandardButton
    v.toggle_editing()
    for answer, editing, gamma in ((B.Cancel, True, 20), (B.Discard, False, 0)):
        v.sliders["gamma"].setValue(20)
        monkeypatch.setattr(v, "_ask_save", lambda a=answer: a)
        v.toggle_editing()
        assert (v.editing, v.tone.gamma) == (editing, gamma)
    assert not win.fake.writes
    v.toggle_editing()
    v.sliders["gamma"].setValue(20)
    monkeypatch.setattr(v, "_ask_save", lambda: B.Save)
    v.toggle_editing()
    win.until(lambda: not v._copies)
    assert len(win.fake.uploads) == 1 and not v.editing and v.tone == Tone()


def key(widget, k, mods=Qt.KeyboardModifier.NoModifier, text=""):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))


def test_arrows_and_chosen_keys_turn_the_page(win, plain_prefs):
    v = viewing(win)
    win.conf.update(key_next="D", key_previous="Ctrl+J")
    plain_prefs.use(win.conf)
    for k, mods, wanted in ((Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier, "12-2"),
                            (Qt.Key.Key_Right, Qt.KeyboardModifier.KeypadModifier, "12-3"),
                            (Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier, "12-2"),
                            (Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, "12-1"),
                            (Qt.Key.Key_J, Qt.KeyboardModifier.NoModifier, "12-1")):
        key(v, k, mods)
        assert v.asset.id == wanted


def mouse(canvas, kind, x, y, button):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    held = Qt.MouseButton.NoButton if kind == "Release" else button
    e = QMouseEvent(getattr(QEvent.Type, "MouseButton" + kind if kind != "Move" else "MouseMove"), QPointF(x, y),
                    QPointF(x, y), Qt.MouseButton.NoButton if kind == "Move" else button, held, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(canvas, e)


@pytest.mark.parametrize("choice, button", (("middle", Qt.MouseButton.MiddleButton), ("right", Qt.MouseButton.RightButton)))
def test_a_dragged_frame_fills_the_window(win, plain_prefs, choice, button):
    c = viewing(win).canvas
    plain_prefs.area = choice
    t = c.target()
    x, y, w, h = t.x() + .5 * t.width(), t.y() + .25 * t.height(), .25 * t.width(), .25 * t.height()
    for _ in range(2):                          # the second frame starts from a zoomed picture
        before = c.target()
        middle = ((x + w / 2 - before.x()) / before.width(), (y + h / 2 - before.y()) / before.height())
        mouse(c, "Press", x, y, button)
        mouse(c, "Move", x + w, y + h, button)
        mouse(c, "Release", x + w, y + h, button)
        after = c.target()
        assert abs(after.x() + middle[0] * after.width() - c.free().center().x()) < 1       # between the bars
        assert abs(after.y() + middle[1] * after.height() - c.free().center().y()) < 1
        assert after.width() > 2 * before.width() or c.scale == 12
    mouse(c, "Press", 50, 50, button)
    mouse(c, "Release", 51, 50, button)
    assert c.scale == 1.0                       # a click shows everything again


def test_zoom_keeps_the_point_under_the_mouse(win):
    from PySide6.QtCore import QPointF
    c = viewing(win).canvas
    at, t = QPointF(200, 150), c.target()
    spot = (at.x() - t.x()) / t.width()
    for factor in (1.5, 2, .7):
        c.zoom(factor, at)
        t = c.target()
        assert abs(t.x() + spot * t.width() - at.x()) < 1e-6


def test_zoom_fetches_the_full_picture_and_changes_drop_it(win):
    v = viewing(win)
    big = QImage(4000, 3000, QImage.Format.Format_RGB32)
    big.fill(Qt.GlobalColor.darkCyan)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    big.save(buf, "JPG")
    win.fake.jpeg = bytes(buf.data())
    win.fake.reads.clear()
    v.canvas.zoom(6)
    win.until(lambda: v.canvas.detail is not None)
    assert v.canvas.detail.width() == 4000 and v.canvas.scale == 6
    assert "/assets/12-1/original" in win.fake.reads      # the full-size thumbnail would be a redirect
    v.sliders["gamma"].setValue(40)
    v._draw_tone()
    assert v.canvas.detail is None
    v._discard()
    assert v.canvas.detail is not None and v.canvas.scale == 6


def test_display_gamma_changes_the_screen_and_not_the_copy(win, plain_prefs):
    v = viewing(win, writable=True)
    before = v.canvas.image.pixelColor(200, 150).green()
    thumb = lambda: win.thumbs.get("12-1") or win.thumbs.get(v.asset.cache_key)
    win.until(thumb)
    small = thumb().toImage().pixelColor(200, 150).green()
    win._show_gamma(1.6)
    assert v.canvas.image.pixelColor(200, 150).green() > before + 10
    win.until(lambda: thumb() and thumb().toImage().pixelColor(200, 150).green() > small + 10)
    assert abs(v._plain.pixelColor(200, 150).green() - before) < 2
    v._look("bw")
    v.b_copy.click()
    win.until(lambda: not v._copies)
    body = win.fake.uploads[0]
    copy = QImage.fromData(body[body.index(b"\xff\xd8"):body.rindex(b"\xff\xd9") + 2])
    from ui.effects import with_effect
    grey = with_effect(v._plain, "bw", 100).pixelColor(200, 150).green()
    assert abs(copy.pixelColor(200, 150).green() - grey) < 4


def test_settings_are_checked_saved_and_cancelled(win, plain_prefs, monkeypatch):
    from PySide6.QtGui import QKeySequence
    from core import settings
    from ui.settings_dialog import SettingsDialog
    d = SettingsDialog(win, win.conf)
    d.next_key.setKeySequence(QKeySequence("Space"))
    assert not d.ok.isEnabled() and "Space" in d.problem.text()
    d.next_key.setKeySequence(QKeySequence("D"))
    d.previous_key.setKeySequence(QKeySequence("D"))
    assert not d.ok.isEnabled()
    d.previous_key.setKeySequence(QKeySequence("A"))
    assert d.ok.isEnabled()
    d.deleteLater()

    def use(self, answer):
        self.gamma.setValue(140)
        assert plain_prefs.gamma == 1.4         # shown at once
        self.next_key.setKeySequence(QKeySequence("D"))
        return answer
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: use(self, 0))
    win.open_settings()
    assert plain_prefs.gamma == 1.0 and plain_prefs.next_key == ""
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: use(self, 1))
    win.open_settings()
    stored = settings.load()
    assert (stored["gamma"], stored["key_next"]) == (1.4, "D")
    assert (plain_prefs.gamma, plain_prefs.next_key) == (1.4, "D")


def test_the_search_field_filters_the_pages(win):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QLabel
    from ui.settings_dialog import PAGES, SearchField, SettingsDialog
    d = SettingsDialog(win, win.conf)
    assert d.index.count() == len(PAGES)
    d.find.setText("zoom")
    shown = [d.index.item(i).text() for i in range(d.index.count()) if not d.index.item(i).isHidden()]
    assert shown == ["Visning"]                       # only the group «Visning og zoom» fits
    assert d.pages.currentIndex() == [name for name, *_ in PAGES].index("show")
    heads = [w for w in d.pages.currentWidget().findChildren(QLabel) if w.property("heading")]
    assert [w.text() for w in heads if w.property("found")] == ["Visning og zoom"]
    d.find.setText("modell")
    shown = [d.index.item(i).text() for i in range(d.index.count()) if not d.index.item(i).isHidden()]
    assert shown == ["Personer", "Innhold i bilder", "Tekst i bilder"]
    d.find.setText("slikket")                         # nothing fits: the whole list goes
    assert all(d.index.item(i).isHidden() for i in range(d.index.count()))
    d.find.setText("")
    assert all(not d.index.item(i).isHidden() for i in range(d.index.count()))
    assert not any(w.property("found") for w in d.findChildren(QLabel))
    f = SearchField()
    f.setText("abc")
    f.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert f.text() == ""                            # Esc clears the search before it closes
    d.deleteLater()


# ---- found by the review of the viewing mode

def test_done_twice_while_saving_sends_one_edit(win, monkeypatch):
    v = viewing(win, writable=True)
    asked = []
    monkeypatch.setattr(v, "_ask_save", lambda: asked.append(1) or QMessageBox.StandardButton.Save)
    v.toggle_editing()
    win.fake.gate = threading.Event()
    v._apply(v.edits.turned(90))
    win.until(lambda: v._raw is not None)
    v.toggle_editing()
    assert not v.unsaved and not v.b_undo.isEnabled()
    v._undo_one()
    v._apply(v.edits.turned(90))
    assert v.edits.angle == 90                  # nothing changes while it is on its way
    v.toggle_editing()
    v.toggle_editing()
    assert v._may_leave()
    win.fake.gate.set()
    win.until(lambda: v.saved.angle == 90)
    assert len(asked) == 1 and len([w for w in win.fake.writes if w[1].endswith("/edits")]) == 1 and not v.storing


def test_a_failed_save_opens_the_tools_again(win, monkeypatch):
    v = viewing(win, writable=True)
    monkeypatch.setattr(v, "_ask_save", lambda: QMessageBox.StandardButton.Save)
    monkeypatch.setattr(Message, "warning", lambda *a: None)
    win.fake.fail = True
    v.toggle_editing()
    v._apply(v.edits.turned(90))
    win.until(lambda: v._raw is not None)
    v.toggle_editing()
    win.until(lambda: not v.storing)
    assert v.editing and v.unsaved and v.b_save.isEnabled()


def test_cropping_does_not_start_after_done(win):
    v = viewing(win)
    v.toggle_editing()
    v._crop_start()
    v.toggle_editing()
    win.until(lambda: v._raw is not None)
    assert v.canvas.crop is None


def test_drags_never_stick(win, plain_prefs):
    c = viewing(win).canvas
    M = Qt.MouseButton
    c.zoom(4)
    mouse(c, "Press", 200, 200, M.LeftButton)
    mouse(c, "Press", 200, 200, M.MiddleButton)
    mouse(c, "Release", 200, 200, M.LeftButton)
    mouse(c, "Release", 201, 200, M.MiddleButton)
    c.zoom(4)
    before = c.offset
    mouse(c, "Move", 350, 260, M.NoButton)
    assert c.offset == before
    c.zoom(0)
    mouse(c, "Press", 100, 100, M.MiddleButton)
    win.viewer.step(1)
    assert c._area is None and c.scale == 1.0
    win.until(lambda: c.image is not None)
    mouse(c, "Press", 100, 100, M.MiddleButton)
    mouse(c, "Move", 200, 200, M.NoButton)      # let go outside the window
    assert c._area is None


@pytest.mark.parametrize("text", ('[]', '{"gamma": "lys", "key_next": 5, "zoom_area": [], "cell": null}', '{"gamma": null}', '{'))
def test_a_damaged_settings_file_is_survived(tmp_path, monkeypatch, plain_prefs, win, text):
    from core import settings
    from ui.settings_dialog import SettingsDialog
    for name in ("settings.json", "settings.bak"):
        (settings.data_dir() / name).write_text(text, encoding="utf-8")
    conf = settings.load()
    assert conf == settings.DEFAULTS
    plain_prefs.use(conf)
    SettingsDialog(win, conf).deleteLater()


def test_esc_and_enter_work_in_the_key_fields(win, plain_prefs):
    from ui.settings_dialog import SettingsDialog
    for k, result in ((Qt.Key.Key_Escape, 0), (Qt.Key.Key_Return, 1)):
        d = SettingsDialog(win, win.conf)
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        d.next_key.setFocus()
        key(d.next_key, k)
        assert not d.isVisible() and d.result() == result and d.next_key.keySequence().isEmpty()
        d.deleteLater()


def test_the_full_picture_is_fetched_once_for_all_gammas(win, plain_prefs):
    v = viewing(win)
    big = QImage(4000, 3000, QImage.Format.Format_RGB32)
    big.fill(0xff646464)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    big.save(buf, "JPG")
    win.fake.jpeg = bytes(buf.data())
    v.canvas.zoom(6)
    win.until(lambda: v.canvas.detail is not None)
    win.fake.reads.clear()
    for g in (1.1, 1.2, 1.3, 1.4, 1.5, 1.8):
        win._show_gamma(g)
    win.until(lambda: v.canvas.detail is not None)
    wanted = plain_prefs.shown(v._full.copy(0, 0, 4, 4)).pixelColor(1, 1).green()
    assert wanted > 120 and v.canvas.detail.pixelColor(1, 1).green() == wanted
    assert not [r for r in win.fake.reads if r.endswith("/original")]


def test_a_turned_original_is_not_stretched_over_the_picture(win):
    v = viewing(win)
    tall = QImage(3000, 4000, QImage.Format.Format_RGB32)
    tall.fill(0xff646464)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    tall.save(buf, "JPG")
    win.fake.jpeg = bytes(buf.data())
    win.fake.reads.clear()
    v.canvas.zoom(6)
    win.until(lambda: "/assets/12-1/thumbnail" in win.fake.reads and not win.tasks.pool.activeThreadCount())
    QApplication.processEvents()
    assert v.canvas.detail is None


def test_one_name_makes_one_person_whatever_happens(win, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    v = viewing(win, writable=True)
    made = []
    monkeypatch.setattr(v.client, "create_person", lambda name: (time.sleep(.05), made.append(name))[1] or f"p{len(made)}")
    with ThreadPoolExecutor(4) as pool:
        ids = set(pool.map(lambda n: v._person_id((None, n)), ("Kari", "kari", "KARI ", "Kari")))
    assert len(made) == 1 and len(ids) == 1


# ---- uploading and the tag tree

def pictures(folder, n, start=0):
    out = []
    for i in range(start, start + n):
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(0xff203040 + i * 9000)
        out.append(str(folder / f"bilde {i}.jpg"))
        assert image.save(out[-1])
    return out


def states(w):
    return [f.state for f in w.uploads.files]


def test_single_files_are_sent_without_a_question(win, tmp_path, monkeypatch):
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: pytest.fail("asked"))
    paths = pictures(tmp_path, 3)
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileNames", lambda *a: (paths, ""))
    win.import_files()                          # locked
    assert not win.fake.uploads and "hengelås" in win._toast.text()
    win.conf["read_only"] = win.client.read_only = False
    (tmp_path / "notat.txt").write_text("nei")
    paths.append(str(tmp_path / "notat.txt"))
    win.import_files()
    win.until(lambda: win.uploads.files and not win.uploads.left)
    assert states(win) == ["new"] * 3 and len(win.fake.uploads) == 3
    assert win.uploads.title.text() == "3 lastet opp" and win.uploads.isVisible() and win.uploads._away.isActive()
    assert "1 av filene" in win._toast.text()
    assert all(f.picture for f in win.uploads.files)
    win.fake.status = "duplicate"
    win.send_files(paths[:1])
    win.until(lambda: states(win) == ["known"])
    assert win.uploads.title.text() == "1 fantes fra før"
    assert win.uploads.files[0].text == "Finnes fra før"
    win.fake.asset = {"isTrashed": True}
    win.send_files(paths[:1])
    win.until(lambda: states(win) == ["trashed"])
    assert not win.uploads._away.isActive()     # worth reading, so it stays


def test_one_big_upload_moves_the_bar_while_it_goes(win, tmp_path, monkeypatch):
    from core import transfer
    big = tmp_path / "stor.mp4"
    big.write_bytes(b"x" * (4 * 1024 * 1024))
    win.conf["read_only"] = win.client.read_only = False
    parts, real = [], transfer.send

    def watched(*a, **kw):
        got = kw.get("got")
        if got:
            kw["got"] = lambda d, t: (parts.append(d / t), got(d, t))
        return real(*a, **kw)

    monkeypatch.setattr(transfer, "send", watched)
    win.send_files([str(big)])
    win.until(lambda: parts and not win.uploads.left)
    assert parts[0] > 0 and parts[-1] == 1 and len(parts) > 3   # it moved within the file, not just at the end
    assert all(0 < p <= 1 for p in parts)


def test_a_folder_asks_first(win, tmp_path, monkeypatch):
    pictures(tmp_path, 2)
    win.conf["read_only"] = win.client.read_only = False
    asked = []
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: asked.append(a) and False)
    win.send_files([str(tmp_path)])
    win.until(lambda: asked)
    assert "2 filer" in asked[0][1] and not win.uploads.files
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: True)
    win.send_files([str(tmp_path)], ("al", "Tur"))
    win.until(lambda: win.uploads.files and not win.uploads.left)
    assert [w[:2] for w in win.fake.writes].count(("PUT", "/albums/al/assets")) == 2
    assert win.uploads.where.text() == "I albumet «Tur»"


def test_failures_can_be_tried_again_and_the_rest_stopped(win, tmp_path):
    win.conf["read_only"] = win.client.read_only = False
    win.fake.fail = True
    paths = pictures(tmp_path, 5)
    win.send_files(paths[:2])
    win.until(lambda: win.uploads.files and not win.uploads.left)
    assert all(f.picture for f in win.uploads.files)
    assert states(win) == ["failed"] * 2 and win.uploads.b_retry.isVisible() and win.uploads.b_close.isVisible()
    win.fake.fail = False
    win.uploads.retry()
    win.until(lambda: not win.uploads.left)
    assert states(win) == ["new"] * 2 and not win.uploads.b_retry.isVisible()
    win.fake.gate = threading.Event()
    win.send_files(paths)
    win.until(lambda: win.uploads._sending == 2)
    assert win.uploads.title.text() == "Laster opp 1 av 5" and not win.uploads.b_close.isVisible()
    win.uploads.stop()
    win.fake.gate.set()
    win.until(lambda: not win.uploads.left)
    assert sorted(states(win)) == ["new", "new", "stopped", "stopped", "stopped"]
    assert win.uploads.title.text() == "2 lastet opp, 3 ikke lastet opp"


def drag(win, kind, paths, pos, action=Qt.DropAction.MoveAction):
    from PySide6.QtCore import QMimeData, QPoint, QPointF
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    both = Qt.DropAction.MoveAction | Qt.DropAction.CopyAction
    make = QDropEvent if kind == "drop" else QDragEnterEvent
    e = make(QPointF(pos) if kind == "drop" else QPoint(pos), both, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    e.setDropAction(action)
    (win.dropEvent if kind == "drop" else win.dragEnterEvent)(e)
    return e


def test_files_are_dropped_on_an_album_and_never_moved(win, tmp_path):
    from PySide6.QtCore import QPoint
    win.conf["read_only"] = win.client.read_only = False
    win.fake.albums = [{"id": "al", "albumName": "Tur", "assetCount": 1}]
    win.reload(tree_only=True)
    find = lambda: [i for p, i in win.tree._all(win.tree.invisibleRootItem()) if p == ("Album", "Tur")]
    win.until(find)
    on_album = win.tree.viewport().mapTo(win, win.tree.visualItemRect(find()[0]).center())
    paths = pictures(tmp_path, 1)
    e = drag(win, "enter", paths, on_album)
    assert e.dropAction() == Qt.DropAction.CopyAction and "«Tur»" in win._drop.text() and win._drop.isVisible()
    e = drag(win, "enter", paths, QPoint(win.width() - 300, 400))
    assert win._drop.text() == "Slipp for å laste opp til Immich"
    e = drag(win, "drop", paths, on_album)
    assert e.dropAction() == Qt.DropAction.CopyAction and not win._drop.isVisible()
    win.until(lambda: win.uploads.files and not win.uploads.left)
    assert ("PUT", "/albums/al/assets", {"ids": ["new"]}) in win.fake.writes
    win.tree.setCurrentItem(find()[0])
    assert win._album_at(QPoint(win.width() - 300, 400)) == ("al", "Tur")


def test_paste_and_opening_an_uploaded_picture(win, tmp_path):
    from PySide6.QtCore import QMimeData
    win.conf["read_only"] = win.client.read_only = False
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(pictures(tmp_path, 1)[0])])
    win._paths = lambda _mime: window_module.Window._paths(mime)        # the real clipboard is the user's
    win.paste()
    win.until(lambda: states(win) == ["new"])
    win.fake.asset = {"type": "IMAGE", "isFavorite": False, "ownerId": "me"}
    win.uploads.list.chosen.emit(win.uploads.files[0])
    win.until(lambda: win.pages.currentWidget() is win.viewer and win.viewer.info)
    assert win.viewer.asset.id == "new"
    win.viewer.leave()
    assert not win.b_back.isHidden()
    win.b_back.click()
    win.until(lambda: win.box.view_data is win._all)
    assert win.pages.currentIndex() == 0


def test_tags_are_a_tree_that_stays_open(win):
    win.fake.tags = [{"id": i, "value": v} for i, v in (("r", "Ferie/Italia/Roma"), ("f", "Ferie"), ("h", "hund"),
                                                          ("b", "Bil/Volvo"))]
    win.reload(tree_only=True)
    look = lambda: {p: i for p, i in win.tree._all(win.tree.invisibleRootItem()) if p[0] == "Etiketter"}
    win.until(look)
    items = look()
    assert list(items) == [("Etiketter",), ("Etiketter", "Bil"), ("Etiketter", "Bil", "Volvo"), ("Etiketter", "Ferie"),
                           ("Etiketter", "Ferie", "Italia"), ("Etiketter", "Ferie", "Italia", "Roma"), ("Etiketter", "hund")]
    for p in list(items)[:1] + list(items)[3:5]:
        items[p].setExpanded(True)
    win.tree.setCurrentItem(items["Etiketter", "Ferie", "Italia", "Roma"])
    win.until(lambda: any(f.get("tagId") == "r" for f in win.fake.filters))
    old = items["Etiketter",]
    win.reload(tree_only=True)
    win.until(lambda: look() and look()["Etiketter",] is not old)
    assert look()["Etiketter", "Ferie", "Italia"].isExpanded() and not look()["Etiketter", "Bil"].isExpanded()
    assert win.tree.currentItem() is look()["Etiketter", "Ferie", "Italia", "Roma"]


# ---- found by the review of the uploads

def upload_ready(win, tmp_path, n):
    win.conf["read_only"] = win.client.read_only = False
    return pictures(tmp_path, n)


def sent(win):
    return len(win.fake.uploads)


def test_the_lock_and_a_new_server_stop_the_queue(win, tmp_path):
    paths = upload_ready(win, tmp_path, 6)
    for stop in (lambda: win._toggle_read_only(True), lambda: win.connect_to("http://other.test", "k")):
        win.conf["read_only"] = win.client.read_only = False
        win.fake.uploads.clear()
        win.fake.gate = threading.Event()
        win.send_files(paths)
        win.until(lambda: sent(win) == 2)
        old = win.client
        stop()
        win.until(lambda: old.read_only)
        win.fake.gate.set()
        win.until(lambda: not win.uploads.left)
        assert sent(win) == 2 and states(win).count("stopped") == 4
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert not win.uploads.b_retry.isVisible() and not any(f.ident for f in win.uploads.files)


def test_nothing_is_sent_after_a_failed_connection(win, tmp_path, monkeypatch):
    paths = upload_ready(win, tmp_path, 1)
    monkeypatch.setattr(core.api.ImmichClient, "me", lambda self: 1 / 0)
    win.connect_to("http://down.test", "k")
    win.until(lambda: "Kunne ikke koble til" in win.box.message)
    win.send_files(paths)
    win.until(lambda: "Koble til" in win._toast.text())
    assert not win.uploads.files


def test_staying_after_the_upload_question_keeps_the_edits(win, tmp_path, monkeypatch):
    paths = upload_ready(win, tmp_path, 3)
    v = viewing(win, writable=True)
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    win.until(lambda: v._raw is not None)
    win.fake.gate = threading.Event()
    win.send_files(paths)
    win.until(lambda: sent(win) == 2)
    monkeypatch.setattr(v, "_ask_save", lambda: pytest.fail("asked too early"))
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: False)
    assert not win.close()
    assert v.unsaved and v.edits.angle == 90 and win.uploads.left == 3
    win.fake.gate.set()
    win.until(lambda: not win.uploads.left)


def test_the_window_waits_for_an_edit_and_stays_if_it_fails(win, monkeypatch):
    v = viewing(win, writable=True)
    told = []
    monkeypatch.setattr(Message, "warning", lambda *a: told.append(a))
    v._set_editing(True)
    v._apply(v.edits.turned(90))
    win.until(lambda: v._raw is not None)
    win.fake.gate, win.fake.fail = threading.Event(), True
    v._save()
    assert not win.close()
    win.fake.gate.set()
    win.until(lambda: told)
    assert win.isVisible() and v.unsaved
    win.fake.fail = False
    v._save()
    assert not win.close()
    win.until(lambda: not win.isVisible())
    assert v.saved.angle == 90


def test_a_trashed_duplicate_opens_as_trashed(win, tmp_path):
    paths = upload_ready(win, tmp_path, 1)
    win.fake.status = "duplicate"
    win.fake.asset = {"type": "IMAGE", "isFavorite": False, "ownerId": "me", "isTrashed": True}
    win.send_files(paths)
    win.until(lambda: states(win) == ["trashed"])
    win.uploads.opened.emit("new", "x")
    win.until(lambda: win.pages.currentWidget() is win.viewer and win.viewer.info)
    assert win.viewer.in_trash and win.viewer.b_trash.text().replace("&", "") == "Gjenopprett"


def test_an_uploaded_picture_opens_even_if_the_library_is_fetched_meanwhile(win, tmp_path):
    v = viewing(win, type="IMAGE", isFavorite=False, ownerId="me")
    win._copy_arrived()
    make = threading.Event()
    real = window_module.one_view
    window_module.one_view = lambda *a: (make.wait(3), real(*a))[1]
    try:
        win._show_uploaded("new", "x")
        win.reload()
        win.until(lambda: not win._copied)
        make.set()
        win.until(lambda: win.pages.currentWidget() is v and v.info and v.asset.id == "new")
    finally:
        window_module.one_view = real


def test_the_way_back_from_an_uploaded_picture(win):
    v = viewing(win, type="IMAGE", isFavorite=False, ownerId="me")
    win._copy_arrived()                         # while the picture is open
    win._show_uploaded("new", "x")
    win.until(lambda: win.pages.currentWidget() is v and v.info and v.asset.id == "new")
    win.pages.setCurrentIndex(0)
    win.b_back.click()
    win.until(lambda: win.pages.currentWidget() is v and v.asset.id == "12-1")


def test_a_picture_the_album_refused_can_be_opened(win, tmp_path):
    paths = upload_ready(win, tmp_path, 1)
    win.fake.refuse = ("/albums/al/assets",)
    told = []
    win.uploads.finished.connect(told.append)
    win.send_files(paths, ("al", "Tur"))
    win.until(lambda: states(win) == ["failed"])
    assert win.uploads.files[0].ident == "new" and told == [True] and "ligger i Immich" in win.uploads.files[0].text
    assert win.uploads.files[0].picture.width() == win.uploads.files[0].picture.height() < 120
    win.uploads.dismiss()
    assert not win.uploads.files and not win.uploads.list.count()


def test_what_is_folded_stays_folded(win):
    win.fake.albums = [{"id": "al", "albumName": "Tur", "assetCount": 1}]
    win.fake.tags = [{"id": "h", "value": "hund"}]
    look = lambda: dict(win.tree._all(win.tree.invisibleRootItem()))
    win.reload(tree_only=True)
    win.until(lambda: ("Album", "Tur") in look())
    items = look()
    assert items["Album",].isExpanded()
    items["Etiketter",].setExpanded(True)
    win.tree.setCurrentItem(items["Etiketter", "hund"])
    items["Album",].setExpanded(False)
    items["Etiketter",].setExpanded(False)
    old = items["Album",]
    win.reload(tree_only=True)
    win.until(lambda: look()["Album",] is not old)
    QApplication.processEvents()
    assert not look()["Album",].isExpanded() and not look()["Etiketter",].isExpanded()


# ---- duplicates

def twin(ident, w=400, h=300, size=1000, name="IMG_1.jpg", taken="2026-07-01T10:00:00.000", kind="IMAGE"):
    return {"id": ident, "type": kind, "isFavorite": False, "ownerId": "me", "localDateTime": taken, "width": w,
            "height": h, "originalFileName": name, "thumbhash": None, "exifInfo": {"fileSizeInByte": size}}


def groups(n):
    return [{"duplicateId": f"g{i}", "assets": [twin(f"s{i}", 200, 150, 9000), twin(f"b{i}", name="IMG_1 (1).jpg")],
             "suggestedKeepAssetIds": []} for i in range(n)]


def duplicates(win, found, writable=True):
    win.fake.duplicates = found
    win.conf["read_only"] = win.client.read_only = not writable
    win._show_duplicates()
    page = win.duplicates
    win.until(lambda: len(page.groups) == len(found))
    ready(win)
    return page


def ready(win):
    """What is on the screen has been looked at."""
    page = win.duplicates
    win.until(lambda: not page.wall.groups or page.b_clear.isEnabled()
              and len(page.wall.on_screen()) >= len(page.wall._visible()[0]))


def resolved(win):
    return [g for m, p, body in win.fake.writes if p == "/duplicates/resolve" for g in body["groups"]]


def test_the_best_of_each_picture_is_chosen():
    from core.duplicates import from_immich
    late, later = "2026-07-01T10:00:01.000", "2026-07-01T12:00:00.000"
    cases = {                                                       # what is in the group -> kind, kept
        "sure": ([twin("a", 200, 150, 9000), twin("b", size=500), twin("c", size=800, name="img_1 (2).JPG")], "c"),
        "check zone": ([twin("a"), twin("b", size=2000, name="IMG_001.jpg", taken=later), twin("c", name="IMG_001.jpg")], "ab"),
        "check hours": ([twin("a", name="IMG_001.jpg"), twin("b", size=2000, name="IMG_001.jpg", taken=later)], "b"),
        "check sent": ([twin("a"), twin("b", 200, 150, name="signal.jpg", taken=later)], "a"),
        "check names": ([twin("a"), twin("b", 200, 150, name="signal.jpg")], "a"),
        "series burst": ([twin("a"), twin("b", name="IMG_2.jpg", taken=late), twin("c", name="IMG_3.jpg", taken=late)], "abc"),
        "series numbered": ([twin("a", name="Ferie (1).jpg"), twin("b", name="Ferie (2).jpg")], "ab"),
        "series screens": ([twin("a", name="Skjermbilde 1.png"), twin("b", 200, 150, name="Skjermbilde 2.png")], "ab"),
        "series trimmed": ([twin("a", 630, 385), twin("b", 630, 382, name="IMG_2.jpg")], "ab"),
        "check chain": ([twin("a"), twin("b", name="IMG_2.jpg"), twin("c", 200, 150, name="signal.jpg")], "ab"),
        "check base": ([twin("a", size=3000, name="Ferie.jpg"), twin("b", size=2000, name="Ferie (1).jpg"),
                        twin("c", name="Ferie (2).jpg")], "ac"),
        "series nameless": ([twin("a", name="image.jpg"), twin("b", name="image.jpg", taken=late)], "ab"),
        "series crop": ([twin("a"), twin("b", 300, 300)], "ab"),
        "series unknown": ([twin("a"), twin("b", None, None)], "ab"),
        "video": ([twin("a", kind="VIDEO"), twin("b", 200, 150)], "a")}
    answer = from_immich([{"duplicateId": k, "assets": v[0]} for k, v in cases.items()] +
                         [{"duplicateId": "alone", "assets": [twin("a")]}])
    assert {g.id: (g.kind, "".join(sorted(g.keep))) for g in answer} == {k: (k.split()[0], v[1]) for k, v in cases.items()}
    assert answer[0].id == "sure" and [c.asset.id for c in answer[0].copies] == ["c", "b", "a"]
    g = answer[0]
    g.toggle("c")
    assert g.keep == {"c"}                      # one is always kept
    g.toggle("a")
    assert [c.asset.id for c in g.trash] == ["b"]
    g.keep_all()
    assert not g.trash
    g.keep_all()
    assert g.keep == {"c"}
    burst = next(g for g in answer if g.id == "series burst")
    burst.keep_all()
    assert len(burst.keep) == 1


def test_a_group_taller_than_the_window_is_seen_to_its_end(win):
    many = [twin(f"a{i}", name=f"IMG_{i}.jpg") for i in range(90)]
    win.fake.duplicates = [{"duplicateId": "big", "assets": many}]
    win.conf["read_only"] = win.client.read_only = False
    win._show_duplicates()
    page = win.duplicates
    win.until(lambda: page.groups and page.wall.drawn)
    page.wall.groups[0].keep_only("a3")
    bar = page.wall.verticalScrollBar()
    bar.setValue(bar.maximum())                 # the middle has not been seen
    win.until(lambda: "a89" in page.wall.drawn)
    page.clear_screen()
    assert page.groups and bar.value() < bar.maximum()
    presses = 0
    while page.wall.unseen() is not None:
        for _ in range(5):                      # hammering does not get past what is not drawn
            page.clear_screen()
        assert page.groups
        seen = len(page.wall.drawn)
        win.until(lambda: len(page.wall.drawn) > seen)
        presses += 1
    assert presses >= 1
    page.clear_screen()
    assert page.groups                          # the last part was drawn only just now
    ready(win)
    page.clear_screen()
    assert not page.groups
    page.undo()


def test_enter_clears_only_what_is_on_the_screen(win):
    page = duplicates(win, groups(60))
    seen = [g.id for g in page.wall.on_screen()]
    assert 3 <= len(seen) < 25 and not page.kind.itemText(0).endswith("(0)")
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    enter = lambda held=False: QApplication.sendEvent(page.wall, QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "", held))
    enter(held=True)
    assert len(page.groups) == 60
    enter()
    assert len(page.groups) == 60 - len(seen) and not win.fake.writes
    enter()                                     # too soon: nobody has seen the next ones
    assert len(page.groups) == 60 - len(seen)
    page.undo()
    assert [g.id for g in page.wall.on_screen()] == seen and not page.working
    ready(win)
    enter()
    ready(win)
    second = [g.id for g in page.wall.on_screen()]
    enter()                                     # sends the first lot
    win.until(lambda: len(resolved(win)) == len(seen))
    assert [g["duplicateId"] for g in resolved(win)] == seen and not set(seen) & set(second)
    assert resolved(win)[0] == {"duplicateId": seen[0], "keepAssetIds": ["b" + seen[0][1:]],
                                "trashAssetIds": ["s" + seen[0][1:]]}
    page._commit()
    win.until(lambda: not page.working)
    assert len(resolved(win)) == len(seen) + len(second) and win._stale


def test_choosing_another_or_both(win):
    page = duplicates(win, groups(2))
    wall = page.wall
    boxes = {c.asset.id: r for i in range(2) for c, r in wall._cells(i)}
    first = wall.groups[0]
    small = first.copies[1].asset.id
    mouse(wall.viewport(), "Press", boxes[small].center().x(), boxes[small].center().y(), Qt.MouseButton.LeftButton)
    assert first.keep == {small}
    link = wall._link(1).center()
    mouse(wall.viewport(), "Press", link.x(), link.y(), Qt.MouseButton.LeftButton)
    assert not wall.groups[1].trash
    page.clear_screen()
    page._commit()
    win.until(lambda: not page.working)
    sent = {g["duplicateId"]: g for g in resolved(win)}
    assert sent[first.id]["keepAssetIds"] == [small]
    assert [g for g in sent.values() if not g["trashAssetIds"]][0]["duplicateId"] != first.id


def test_locked_without_trash_or_refused_nothing_is_lost(win):
    page = duplicates(win, groups(3), writable=False)
    page.clear_screen()
    assert "hengelås" in win._toast.text() and len(page.groups) == 3
    win.conf["read_only"] = win.client.read_only = False
    win.fake.trash_on = False
    ready(win)
    page.clear_screen()
    page._commit()
    win.until(lambda: not page.working)
    assert not win.fake.writes and len(page.groups) == 3 and "slettet for godt" in win._toast.text()
    win.fake.trash_on, win.fake.refuse = True, ("g1",)
    ready(win)
    page.clear_screen()
    page._commit()
    win.until(lambda: not page.working)
    assert [g.id for g in page.groups] == ["g1"]
    win.fake.fail = True
    ready(win)
    page.clear_screen()
    page._commit()
    win.until(lambda: not page.working)
    assert [g.id for g in page.groups] == ["g1"]


def test_all_at_once_asks_and_can_be_stopped(win, monkeypatch):
    from ui import duplicates as module
    monkeypatch.setattr(module.config, "DUP_BATCH", 25)
    page = duplicates(win, groups(60))
    monkeypatch.setattr(module, "ask", lambda *a, **_: False)
    page.clear_all()
    assert len(page.groups) == 60
    asked = []
    monkeypatch.setattr(module, "ask", lambda *a, **_: asked.append(a) or True)
    win.fake.gate = threading.Event()
    page.clear_all()
    assert "60 grupper" in asked[0][1] and "60 filer" in asked[0][2] and not page.groups
    page.stop()
    assert len(page.groups) == 35
    win.fake.gate.set()
    win.until(lambda: not page.working)
    assert len(resolved(win)) == 25 and len(page.groups) == 35


def test_closing_carries_out_what_was_approved(win):
    page = duplicates(win, groups(3))
    page.clear_screen()
    assert not win.close()
    win.until(lambda: not win.isVisible())
    assert len(resolved(win)) == 3


def test_a_picture_that_cannot_be_shown_is_never_cleared(win):
    win.fake.down = True
    win.fake.duplicates = groups(2)
    win.conf["read_only"] = win.client.read_only = False
    win._show_duplicates()
    win.until(lambda: win.duplicates.groups)
    assert not win.duplicates.wall.on_screen() and not win.duplicates.b_clear.isEnabled()
    win.duplicates.clear_screen()
    assert len(win.duplicates.groups) == 2


def test_comparing_large(win):
    from ui.duplicates import Compare
    page = duplicates(win, groups(3))
    d = Compare(page, 0)
    win.until(lambda: len(d.pictures) == 2)
    d.grab()
    key(d, Qt.Key.Key_2)
    assert page.wall.groups[0].keep == {page.wall.groups[0].copies[1].asset.id}
    key(d, Qt.Key.Key_Right)
    assert d.index == 1 and page.wall.current == 1
    win.until(lambda: len(d.pictures) == 2)
    key(d, Qt.Key.Key_Escape)
    assert not d.isVisible()
    d.deleteLater()


def clear(win):
    ready(win)
    win.duplicates.clear_screen()
    win.duplicates._commit()
    win.until(lambda: not win.duplicates.working)


def test_the_last_copy_is_never_trashed(win):
    """The one to keep was deleted on another device after the list was fetched."""
    page = duplicates(win, groups(3) + [{"duplicateId": "three", "assets": [
        twin("x", 200, 150), twin("y"), twin("z", 100, 75)]}])
    ready(win)
    three = next(g for g in page.groups if g.id == "three")
    assert three.keep == {"y"}
    win.fake.duplicates = groups(3)[1:] + [{"duplicateId": "three", "assets": [twin("x", 200, 150), twin("z", 100, 75)]}]
    page.wall.verticalScrollBar().setValue(page.wall.verticalScrollBar().maximum())
    page._outbox.extend(page.groups)
    page._total = 4
    page._take(list(page.groups))
    page._send()
    win.until(lambda: not page.working)
    assert sorted(g["duplicateId"] for g in resolved(win)) == ["g1", "g2"]
    assert [(g.id, g.keep) for g in page.groups] == [("three", {"x"})]
    assert "endret i Immich" in win._toast.text() and "finnes ikke lenger" in win._toast.text()


def test_trashed_in_the_app_leaves_its_group(win):
    page = duplicates(win, groups(3))
    page.forget({"b1"})
    assert [g.id for g in page.groups] == ["g0", "g2"]


def test_new_groups_must_be_looked_at_before_enter_counts(win):
    page = duplicates(win, groups(60))
    bar = page.wall.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    page.clear_screen()
    assert len(page.groups) == 60
    win.until(page.wall.on_screen)
    page.clear_screen()
    assert len(page.groups) == 60
    bar.setValue(0)
    ready(win)
    first = page.groups[0]
    page.groups.remove(first)
    page._arrange()
    ready(win)
    page._put_back([first])                     # everything moves one place
    page.clear_screen()
    assert len(page.groups) == 60


def test_enter_on_a_button_presses_that_button(win):
    page = duplicates(win, groups(60))
    page.clear_screen()
    ready(win)
    assert len(page.groups) < 60
    page.b_undo.setFocus()
    key(page.b_undo, Qt.Key.Key_Return)
    assert len(page.groups) == 60 and not page.working and not win.fake.writes
    ready(win)
    page.kind.setFocus()
    key(page, Qt.Key.Key_Return)
    assert len(page.groups) == 60


def test_comparing_survives_a_changing_list(win):
    from ui.duplicates import Compare
    page = duplicates(win, groups(3))
    first, second = page.groups[:2]
    page._take([first])
    d = Compare(page, 0)
    page._put_back([first])
    key(d, Qt.Key.Key_2)
    assert second.keep == {second.copies[1].asset.id} and first.keep == {first.copies[0].asset.id}
    page.set_client(win.client)
    d.grab()
    key(d, Qt.Key.Key_2)                        # closes, nothing to change
    from shiboken6 import delete
    e = Compare(duplicates(win, groups(2)), 0)
    delete(e)                                   # before its pictures are here
    end = time.monotonic() + .3
    win.until(lambda: time.monotonic() > end)   # an answer to a deleted dialog would fail the test


def test_all_at_once_belongs_to_the_server_it_was_asked_for(win, monkeypatch):
    from ui import duplicates as module
    page = duplicates(win, groups(3))
    monkeypatch.setattr(module, "ask", lambda *a, **_: page.set_client(win.client) or True)
    page.clear_all()
    assert not page.working and not win.fake.writes


def test_another_server_while_sending_fetches_again(win):
    page = duplicates(win, groups(3))
    win.fake.gate = threading.Event()
    page.clear_screen()
    page._commit()
    page.set_client(win.client)
    page.open()
    assert not page.groups
    win.fake.gate.set()
    win.until(lambda: len(page.groups) == 3)


def test_nothing_more_is_cleared_while_closing(win):
    page = duplicates(win, groups(60))
    win.fake.gate = threading.Event()
    page.clear_screen()
    assert not win.close()
    left = len(page.groups)
    ready(win)
    page.clear_screen()
    assert len(page.groups) == left and not page._last
    win.fake.gate.set()
    win.until(lambda: not win.isVisible())


# ---- letters that are underlined (Alt and the letter)
def letters(top):
    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QAbstractButton
    found = [(QKeySequence.mnemonic(b.text()).toString(), b.text()) for b in top.findChildren(QAbstractButton) if b.isVisible() and b.text()]
    return [x for x in found if x[0]]


def assert_unlike(found, least):
    keys = [k for k, _ in found]
    assert len(keys) >= least and len(set(keys)) == len(keys), [x for x in found if keys.count(x[0]) > 1]


def test_no_two_buttons_answer_to_the_same_letter(win):
    win.resize(win._tray_needs(), 800)                  # room for the words, which have the letters
    win.box.selected.update({a.id: a for a in win.box.loaded_assets()[:2]})
    win._selection()
    win._show_tray()
    win.uploads.show()
    assert_unlike(letters(win), 9)
    win.middle.setCurrentWidget(win.duplicates)
    assert_unlike(letters(win), 9)
    win.middle.setCurrentIndex(0)
    v = viewing(win, writable=True)
    assert_unlike(letters(v), 4)
    v._set_editing(True)
    for tab in range(3):
        v._open_tab(tab)
        v._look("bw")
        assert_unlike(letters(v), 8)
        v._original()


def test_menus_have_a_letter_for_each_choice(win):
    from PySide6.QtGui import QKeySequence as Q
    from PySide6.QtWidgets import QMenu
    menus = [m for m in win.findChildren(QMenu) if m.actions()]
    assert len(menus) >= 2
    for m in menus:
        keys = [Q.mnemonic(a.text()).toString() for a in m.actions() if not a.isSeparator()]
        assert all(keys) and len(set(keys)) == len(keys), [a.text() for a in m.actions()]
        assert not any(a.icon().isNull() for a in m.actions() if not a.isSeparator())


def test_people_in_the_list_with_their_numbers(win):
    win.fake.people = [person("a", "Åse"), person("b", "Bo"), person("c", "Carl")]
    win.fake.counts = {"a": 2, "b": 5, "c": 9}
    win.reload(tree_only=True)
    top = lambda: win._item_for(win.tree.invisibleRootItem(), ("people",))
    shown = lambda: [(i.text(0), i.data(0, window_module.COUNT)) for i in map(top().child, range(top().childCount()))]
    win.until(lambda: shown() == [("Carl", 9), ("Bo", 5), ("Åse", 2)])
    top().setExpanded(True)
    win.tree.setCurrentItem(top().child(0))
    chosen = win.tree.currentItem()
    win.people.sort_by("name")
    assert [n for n, _c in shown()] == ["Bo", "Carl", "Åse"] and win.tree.currentItem() is chosen and top().isExpanded()
    dialog = window_module.SettingsDialog(win, win.conf)
    assert dialog.people_by.currentData() == "name"
    dialog.close()


def test_an_effect_with_a_colour_and_one_with_a_place(win):
    from PySide6.QtTest import QTest
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._open_tab(2)
    v._look("sepia")
    assert v.tint_box.isHidden() and v.spot_hint.isHidden()
    v._look("tint")
    assert not v.tint_box.isHidden() and v.tints["#3b7dc4"].isChecked()
    v.tints["#c0392b"].click()
    assert v.tone.tint == "#c0392b" and v.tints["#c0392b"].isChecked()
    v._look("focal_bw")
    win.until(lambda: v.canvas.image)
    assert v.tone.tint == "" and not v.spot_hint.isHidden() and v.tone.spot == (0.5, 0.5)
    t = v.canvas.target()
    at = QPoint(round(t.x() + t.width() / 4), round(t.y() + t.height() / 2))
    QTest.mouseClick(v.canvas, Qt.MouseButton.LeftButton, pos=at)
    assert abs(v.tone.spot[0] - .25) < .02 and abs(v.tone.spot[1] - .5) < .02
    v._undo_one()
    assert v.tone.spot == (0.5, 0.5) and v.tone.look == "focal_bw"


def test_a_click_takes_a_spot_away_and_undo_brings_it_back(win):
    from PySide6.QtTest import QTest
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v.menders["spot"].click()
    assert v.mending == "spot" and not v.mend_box.isHidden() and v.canvas.brush
    t = v.canvas.target()
    QTest.mouseClick(v.canvas, Qt.MouseButton.LeftButton, pos=t.center().toPoint())
    win.until(lambda: v.edits.mends)
    m = v.edits.mends[0]
    assert abs(m.x - .5) < .02 and abs(m.y - .5) < .02 and v._lit and v.unsaved
    QTest.keyClick(v, Qt.Key.Key_Escape)
    assert not v.mending and v.mend_box.isHidden() and v.editing and v.edits.mends
    v._undo_one()
    assert not v.edits.mends and not v.unsaved


def test_text_is_written_dragged_and_undone(win):
    from PySide6.QtTest import QTest
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    plain = v.canvas.image
    v.menders["text"].click()
    assert v.mending == "text" and not v.text_box.isHidden() and win.focusWidget() is v.words and not v.b_text_gone.isEnabled()
    QTest.keyClicks(v.words, "Hei du")
    win.until(lambda: v.canvas.texts and v.canvas.image != plain)
    t = v.edits.texts[0]
    assert t.words == "Hei du" and v._lit and v.unsaved and v.canvas.text_on == 0 and len(v._undo) == 1
    assert (t.x, t.y) == pytest.approx((.5, .85), abs=.01)
    QTest.keyClick(v.words, Qt.Key.Key_Right)       # stays in the text at its end
    assert v.pos == (0, 0) and v.mending == "text"
    box, room = v.canvas.texts[0], v.canvas.target()
    at = lambda x, y: QPointF(room.x() + x * room.width(), room.y() + y * room.height()).toPoint()
    here = at(box.center().x() + .01, box.center().y())
    QTest.mousePress(v.canvas, Qt.MouseButton.LeftButton, pos=here)
    for step in (.5, 1.0):
        there = here + (at(.3, .3) - at(.5, .85)) * step
        QApplication.sendEvent(v.canvas, QMouseEvent(QEvent.Type.MouseMove, QPointF(there), QPointF(v.canvas.mapToGlobal(there)), Qt.MouseButton.NoButton,
                                                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(v.canvas, Qt.MouseButton.LeftButton, pos=there)
    t = v.edits.texts[0]
    assert (t.x, t.y) == pytest.approx((.3, .3), abs=.02) and len(v._undo) == 2
    win.until(lambda: abs(v.canvas.texts[0].center().x() - .3) < .02)
    QTest.mouseClick(v.canvas, Qt.MouseButton.LeftButton, pos=at(.7, .7))      # another one
    assert v.words.toPlainText() == "" and v.canvas.text_on == -1
    QTest.keyClicks(v.words, "To")
    v.text_colours["#1c1c1c"].click()
    assert [t.words for t in v.edits.texts] == ["Hei du", "To"] and v.edits.texts[1].colour == "#1c1c1c" and v.edits.texts[1].x == pytest.approx(.7, abs=.02)
    v.b_text_gone.click()
    assert [t.words for t in v.edits.texts] == ["Hei du"]
    QTest.keyClick(v.words, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert len(v.edits.texts) == 2
    QTest.keyClick(v.words, Qt.Key.Key_Escape)
    assert not v.mending and v.text_box.isHidden() and v.editing and len(v.edits.texts) == 2 and win.focusWidget() is not v.words
    win.until(lambda: not v.canvas.texts)
    v._original()
    assert not v.edits.texts and not v.unsaved


def test_undo_while_writing_takes_the_right_text_and_keys_stay_in_the_panel(win):
    from PySide6.QtTest import QTest
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._mend("text")
    for words, x in (("A", .2), ("B", .8)):
        v._text_here(QPointF(x, .5))
        QTest.keyClicks(v.words, words)
    win.until(lambda: len(v.canvas.texts) == 2)
    v._take_text(0, QPointF(.2, .5))
    v.b_text_gone.click()
    v._take_text(0, QPointF(.8, .5))
    v._undo_one()
    assert [t.words for t in v.edits.texts] == ["A", "B"] and v.words.toPlainText() == "A" and v._text_at == 0
    QTest.keyClick(v.words, Qt.Key.Key_Z, ctrl | shift)
    assert [t.words for t in v.edits.texts] == ["B"]
    v._undo_one()
    v._take_text(1, QPointF(.8, .5))
    steps = len(v._undo)
    QTest.keyClick(v.words, Qt.Key.Key_Backspace)
    QTest.keyClicks(v.words, "Ny")
    assert len(v._undo) == steps + 1 and v.edits.texts[-1].words == "Ny"       # one step, also past the empty field
    for w in (v.text_font, v.text_bold):
        for k in (Qt.Key.Key_E, Qt.Key.Key_Delete, Qt.Key.Key_T):
            QTest.keyClick(w, k)
    assert v.editing and v.mending == "text" and v.pos == (0, 0)
    v._mend("")
    assert not v.canvas.texts
    v._original()


def test_text_with_a_frame_a_crop_and_saving(win):
    v = viewing(win, writable=True)
    v._set_editing(True)
    v._look("polaroid")
    v._mend("text")
    v.words.setPlainText("Sommer")
    win.until(lambda: v.canvas.texts)
    corner = v.canvas.image.pixel(2, 2)
    v._mend("")
    win.until(lambda: v.canvas.image.pixel(2, 2) != corner)         # the frame is back
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    v._crop_cancel()
    assert v.edits.texts and not v.canvas.texts
    v._save_copy()
    win.until(lambda: not v.storing)
    assert not v.edits.texts and not v.unsaved and win.fake.uploads


def test_retouching_with_a_frame_zoomed_in_and_a_double_click(win):
    from PySide6.QtTest import QTest
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._look("museum")
    v._mend("spot")
    v._draw_tone()
    v.canvas.zoom(3)
    scale, full = v.canvas.scale, []
    v.canvas.full_wanted.connect(lambda: full.append(1))
    QTest.mouseDClick(v.canvas, Qt.MouseButton.LeftButton, pos=v.canvas.rect().center())
    QTest.mouseRelease(v.canvas, Qt.MouseButton.LeftButton, pos=v.canvas.rect().center())
    win.until(lambda: v.edits.mends)
    wait(100)
    assert not full and v.canvas.scale == scale > 1 and v.tone.look == "museum"
    r = v.mend_size.value() / 1000
    assert v.edits.mends[0].r == pytest.approx(r, rel=.02)


def test_the_place_of_an_effect_follows_a_turn(win):
    from PySide6 import QtCore
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._look("focal_bw")
    v._pointed(QtCore.QPointF(.2, .3))
    v._apply(v.edits.turned(90))
    assert v.tone.spot == pytest.approx((.7, .2))
    v._undo_one()
    assert v.tone.spot == pytest.approx((.2, .3))


def test_neutral_colour_from_a_click(win):
    from PySide6 import QtCore, QtGui
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._open_tab(1)
    v.menders["grey"].click()
    assert v.mending == "grey" and v.canvas.pointing and not v.canvas.brush and v.mend_box.isHidden() and not v.grey_hint.isHidden()
    v._base = v._base.convertToFormat(QtGui.QImage.Format.Format_RGB32)
    v._base.fill(QtGui.QColor(180, 150, 110))
    v._pointed(QtCore.QPointF(.5, .5))
    assert v.tone.grey and not v.mending and v.unsaved
    v._draw_tone()
    c = v.canvas.image.pixelColor(v.canvas.image.rect().center())
    assert max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) <= 4
    v._undo_one()
    assert v.tone.grey is None


def test_before_and_after_beside_each_other(win):
    from PySide6 import QtCore
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    win.until(lambda: v.canvas.image)
    whole = v.canvas.target()
    v.b_split.click()
    c = v.canvas
    assert c.before is not None and c.target().width() < whole.width()
    middle = c.target().center()
    assert c._here(middle) == middle and c._here(middle - c._away()) == middle
    v._look("focal_bw")
    c.pointed.emit(c._fraction(c._here(c.target().topLeft() - c._away() + QtCore.QPointF(3, 3))))
    assert v.tone.spot[0] < .1
    v._apply(v.edits.turned(90))
    wait(50)
    assert c.before.size() == v._plain.size() and not c.grab().isNull()
    v._crop_start()
    win.until(lambda: c.crop is not None)
    assert c.before is None
    v._crop_cancel()
    assert c.before is not None
    v._original()
    v.toggle_editing()
    assert c.before is None and v.b_split.isHidden()


def test_an_own_shape_is_remembered(win, monkeypatch):
    from ui import prefs
    from ui.viewer import SHAPES
    monkeypatch.setattr(prefs, "shapes", [])
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._crop_start()
    win.until(lambda: v.canvas.crop is not None)
    monkeypatch.setattr("ui.viewer.ShapeDialog.exec", lambda self: (self.wide.setValue(5), self.high.setValue(7)) and 1)
    v._shape_chosen(v.shape.count() - 1)
    b = v.canvas._crop_box()
    assert v.shape.currentText() == "5 × 7" and b.width() / b.height() == pytest.approx(5 / 7, rel=.01)
    assert win.conf["shapes"] == [[5.0, 7.0]]
    monkeypatch.setattr("ui.viewer.ShapeDialog.exec", lambda self: 0)
    v.shape.setCurrentIndex(v.shape.count() - 1)
    v._shape_chosen(v.shape.count() - 1)
    assert v.shape.currentIndex() == len(SHAPES)
    v._crop_cancel()


def test_f1_offers_the_shortcuts(win, monkeypatch):
    made = []
    monkeypatch.setattr("ui.dialogs.ShortcutsDialog.exec", lambda self: made.append(self) or 1)
    win.until(lambda: win.isActiveWindow() or win.activateWindow())
    QTest.keyClick(win, Qt.Key.Key_F1)
    win.until(lambda: len(made) == 1)
    from PySide6.QtWidgets import QLabel
    texts = {w.text() for w in made[0].findChildren(QLabel)}
    assert {"Snarveier", "Trykk Esc for å lukke.", "Hele vinduet", "I biblioteket", "Når du ser et bilde"} <= texts
    assert any("Finn bilder etter farge" in t for t in texts) and any("Neste bilde, eller pause i en video" in t for t in texts)
    assert not any("Ctrl+Shift+D" in t for t in texts)          # the debug key is mentioned nowhere in the app


def test_a_dark_place_says_nothing_about_the_colour(win):
    from PySide6 import QtCore, QtGui
    from core.tone import Tone
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._base = v._base.convertToFormat(QtGui.QImage.Format.Format_RGB32)
    v._base.fill(QtGui.QColor(2, 3, 9))
    v._mend("grey")
    before = v.grey_hint.text()
    v._pointed(QtCore.QPointF(.5, .5))
    assert v.mending == "grey" and v.tone == Tone() and v.grey_hint.text() != before
    v._mend("")
    assert Tone().with_grey(90, 90, 90) == Tone()                                   # nothing to change
    assert Tone().with_grey(180, 150, 110).with_auto("colour", b"\x40\x50\x60\xff" * 9).grey is None


def test_the_file_name_can_be_marked_and_copied(win, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui import info
    copied = []                                     # never the real clipboard

    class Board:
        setText = staticmethod(copied.append)
    monkeypatch.setattr(info.QGuiApplication, "clipboard", lambda: Board)
    v = viewing(win)
    win.until(lambda: v.facts.findChild(info.FileName))
    field = v.facts.findChild(info.FileName)
    name, at = field.text(), v.pos
    win.activateWindow()
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert copied == [name]                         # all of it when nothing is marked
    field.setSelection(0, 3)
    QTest.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert copied[1] == name[:3]
    QTest.keyClick(field, Qt.Key.Key_Right)         # still turns the page
    win.until(lambda: v.pos != at)
    assert win.focusWidget() is v                   # and the next key is not lost


def test_nobody_moves_while_the_hidden_ones_are_scrolled_through(win):
    hidden = [f"h{n:03}" for n in range(300)]
    win.fake.people = [person("a", "Åse"), person("b", "Bo")] + [person(h, "") | {"isHidden": True} for h in hidden]
    win.fake.counts = {"a": 2, "b": 5} | {h: 1 + n % 7 for n, h in enumerate(hidden)}        # not quite as Immich sorts them
    win.reload(tree_only=True)
    page, bar = win.people, win.people.list.verticalScrollBar()
    win._show_people()
    win.until(lambda: page.counts.get("b") == 5)
    page.hidden.setChecked(True)
    order = lambda: [page.list.item(i).data(256)[1] for i in range(page.list.count())]
    assert order() == ["b", "a", *hidden]
    win.until(lambda: "h000" in page.counts)
    first = page.list.item(5)
    for _ in range(3):
        bar.setValue(bar.value() + 2 * page.list.viewport().height())
        at, seen = bar.value(), page.list.itemAt(page.list.viewport().rect().center() - QPoint(0, 40))
        assert seen
        ident = seen.data(256)[1]
        win.until(lambda: ident in page.counts)
        assert order() == ["b", "a", *hidden] and bar.value() == at and page.list.item(5) is first
        assert seen.data(257) == win.fake.counts[ident]                 # and the number is there
    page._arrange()                             # as when somebody is hidden
    assert order() == ["b", "a", *hidden]


def test_people_in_immich_are_named_hidden_and_joined(win, monkeypatch):
    from ui import window as W
    win.fake.people = [person("a", "Åse"), person("b", "Bo"), person("c", "Carl"), person("d", "") | {"isHidden": True}, person("e", "")]
    win.fake.counts = {"a": 2, "b": 5, "c": 9}
    win.reload(tree_only=True)
    page = win.people
    win.until(lambda: page.list.count() == 3)           # the one without a name is only there when it is hidden
    win._show_people()
    page.hidden.setChecked(True)
    assert [page.list.item(i).text() for i in range(4)][3] == "" and "1" in page.hidden.text()
    writes, put = win.fake.writes, lambda *who: page._put([i for i in page._shown() if i.data(256)[1] in who], True)

    put("a")                                            # locked: nothing can be pressed, and nothing is sent
    assert win.locked and not page.b_name.isEnabled() and not page.b_hide.isEnabled()
    for call in (lambda: win._name_person("a", "Åse"), lambda: win._hide_persons(["a"], True), lambda: win._join_persons(["a", "b"])):
        call()
    assert writes == []

    win.conf["read_only"] = win.client.read_only = False
    win._refresh_actions()
    assert page.b_name.isEnabled() and page.b_name.isVisibleTo(page) and not page.b_join.isVisibleTo(page)
    monkeypatch.setattr(W.PersonDialog, "exec", lambda self: setattr(self, "choice", (None, "Åse Lie")))
    page.b_name.click()
    win.until(lambda: writes)
    assert writes.pop() == ("PATCH", "/people/a", {"name": "Åse Lie"})

    put("b")
    page.b_hide.click()
    win.until(lambda: writes)
    assert writes.pop() == ("PUT", "/people", {"people": [{"id": "b", "isHidden": True}]})

    put("a", "c")
    assert page.b_join.isVisibleTo(page) and not page.b_name.isVisibleTo(page)

    def choose(self):
        assert self.list.item(0).text() == "Carl"       # most pictures: the likely one
        self.accept()
    monkeypatch.setattr(W.JoinDialog, "exec", choose)
    win.until(lambda: page.counts.get("c") == 9)        # they are asked for again after a change
    page.b_join.click()
    win.until(lambda: writes)
    assert writes.pop() == ("POST", "/people/c/merge", {"ids": ["a"]})

    monkeypatch.setattr(W.JoinDialog, "exec", lambda self: None)       # Cancel
    win._join_persons(["a", "c"])
    wait(50)
    assert writes == []


def test_a_setup_is_saved_used_on_another_picture_and_deleted(win, monkeypatch):
    from core.tone import Tone, from_setup
    from ui import prefs
    monkeypatch.setattr(prefs, "setups", {})
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v._show_setups()
    menu = QApplication.activePopupWidget()
    assert [a.isEnabled() for a in menu.actions()] == [False]           # nothing to save yet
    menu.close()
    v._slid("warmth", 30)
    v._look("sepia")
    v._slid("strength", 60)
    v._slid("straighten", 10)
    v._auto("contrast")
    monkeypatch.setattr("ui.viewer.SetupDialog.exec", lambda self: self.words.setText(" Gammelt & godt ") or 1)
    v._keep_setup()
    kept = [{"name": "Gammelt & godt", "warmth": 30, "look": "sepia", "strength": 60, "auto": "contrast"}]
    assert win.conf["setups"] == kept
    v._original()
    v._show_setups()
    menu = QApplication.activePopupWidget()
    assert menu.actions()[0].text() == "Gammelt && godt"
    menu.actions()[0].trigger()
    menu.close()
    assert (v.tone.look, v.tone.strength, v.tone.warmth, v.tone.straighten, v.tone.auto) == ("sepia", 60, 30, 0, "contrast") and v.tone.levels
    v._undo_one()
    assert v.tone == Tone()
    from core import settings
    theirs = {"name": "Fra et annet vindu", "look": "something newer"}
    settings.save({"setups": [*kept, theirs]})
    v.setup_changed.emit("Gammelt & godt", None)
    assert win.conf["setups"] == settings.stored_list("setups") == [theirs] and prefs.setups == {}
    odd = [None, 3, {"name": "x"}, {"name": 5, "warmth": 3}, {"name": "ok", "warmth": 999, "look": "gone", "tint": "red", "auto": 4, "fill": -5, "gamma": "1"}]
    prefs.use(win.conf | {"setups": odd})
    assert prefs.setups == {"ok": Tone(warmth=100)} and from_setup({"name": "x", "look": "sepia"}, []) is None


def test_drawing_with_the_mouse_is_undone_one_at_a_time(win):
    from PySide6.QtGui import QMouseEvent
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    v.menders["draw"].click()
    c, left = v.canvas, Qt.MouseButton.LeftButton
    t = c.target()

    def drag(*parts):
        kinds = [QEvent.Type.MouseButtonPress] + [QEvent.Type.MouseMove] * (len(parts) - 1) + [QEvent.Type.MouseButtonRelease]
        for kind, (x, y) in zip(kinds, parts + parts[-1:]):
            at = QPointF(t.x() + x * t.width(), t.y() + y * t.height())
            held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else left
            QApplication.sendEvent(c, QMouseEvent(kind, at, c.mapToGlobal(at), left, held, Qt.KeyboardModifier.NoModifier))
    assert v.draw_box.isVisibleTo(v) and c.drawing
    drag((.2, .2), (.3, .3), (.5, .3))
    assert [s.kind for s in v.edits.strokes] == ["pen"] and len(v.edits.strokes[0].points) == 3
    assert v.edits.strokes[0].points[2] == pytest.approx((.5, .3), abs=.01)
    v._draw_with(kind="arrow", colour="#3b7dc4")
    drag((.5, .5), (.501, .5))                                                      # a click with a shaky hand
    assert len(v.edits.strokes) == 1
    drag((.5, .5), (.7, .7), (.8, .5))
    assert len(v.edits.strokes) == 2 and v.edits.strokes[1].points[1] == pytest.approx((.8, .5), abs=.01) and v.b_copy.isVisibleTo(v)
    win.until(lambda: not v._redraw.isActive())
    v._undo_one()
    assert len(v.edits.strokes) == 1
    c.drew.emit(QPointF(.9, .9), False)                                              # the button is still down
    assert len(v.edits.strokes) == 1
    steps = len(v._undo)
    drag((.5, .5), (.7, .7), (.5, .501))                                             # never mind
    assert len(v.edits.strokes) == 1 and len(v._undo) == steps
    v._undo_one()
    assert v.edits.strokes == () and not v._undo
    v._redo_one()
    v._mend("")
    drag((.2, .2), (.6, .6))
    assert len(v.edits.strokes) == 1 and not c.drawing


def test_another_canvas_around_the_picture(win):
    from core.edits import Sheet
    v = open_viewer(win, (0, 0))
    v.toggle_editing()
    size = v.canvas.image.size()
    assert not v.sheet_box.isVisibleTo(v)
    v.sheet_shape.setCurrentIndex(1)
    v.sheet_shape.activated.emit(1)
    win.until(lambda: v.canvas.image.width() == v.canvas.image.height() == max(size.width(), size.height()))
    assert v.sheet_box.isVisibleTo(v) and v.b_copy.isVisibleTo(v) and v.edits.sheet == Sheet(1.0)
    v.sheet_blur.click()
    assert v.edits.sheet.paper == "blur" and not any(b.isChecked() for b in v.sheet_colours.values())
    v._look("focal_bw")
    v._draw_tone()
    v._pointed(QPointF(.5, .5))
    assert v.tone.spot == pytest.approx((.5, .5), abs=.01)
    if size.width() != size.height():
        v._pointed(QPointF(.001, .001))                                              # beside the picture
        assert v.tone.spot == pytest.approx((.5, .5), abs=.01)
    v._mend("text")                                                                 # the places are those of the picture
    win.until(lambda: v.canvas.image.size() == size)
    v._mend("")
    win.until(lambda: v.canvas.image.size() != size)
    v._original()
    win.until(lambda: v.canvas.image.size() == size)
    assert not v.sheet_box.isVisibleTo(v) and v.sheet_shape.currentIndex() == 0
    v._lay_on(size.width() / size.height(), "#ffffff")
    assert v.edits.sheet is None and not v.b_copy.isVisibleTo(v)                    # it has that shape
    v._lay_on(1.0, "#ffffff")
    v._forget()
    v.edits = v.saved                                                               # as when another picture is shown
    v._refresh()
    assert not v.sheet_box.isVisibleTo(v)


def test_the_picture_a_person_in_immich_is_shown_with(win, monkeypatch):
    import ui.window as W
    monkeypatch.setattr(W, "FACE_CUT_MS", (0, 50))
    win.conf["read_only"] = win.client.read_only = False
    win._open_person("a", "Anne")
    win.until(lambda: win._person_shown() == "a" and win.box.loaded_assets())
    win.box.go_to((0, 0))
    chosen, renewed = next(iter(win.box.selected)), []
    monkeypatch.setattr(win.thumbs, "renew_face", renewed.append)
    win.show_person_with()
    win.until(lambda: len(renewed) == 2)
    assert win.fake.writes == [("PATCH", "/people/a", {"featureFaceAssetId": chosen})] and renewed == ["a", "a"]


def test_the_face_is_shown_before_the_name(win):
    assert win.portrait.isHidden()
    win._open_person("a", "Anne")
    win.until(lambda: win._person_shown() == "a" and win.portrait._face is not None)
    assert win.portrait.isVisible() and win.portrait.x() < win.view_title.x()
    old = win.portrait._face
    win.thumbs.renew_face("a")
    win.until(lambda: win.portrait._face is not old)
    win._fetch_view(lambda: window_module.timeline_view(win.client, "Alle"), "Alle")
    win.until(lambda: win.portrait.isHidden() and win.box.view_data and win.box.view_data.total and win.view_title.text() == "Alle")


def test_all_thumbnails_the_same_size(win):
    win.until(lambda: win.box.loaded_assets())
    box, sizes = win.box, lambda: {(r.width(), r.height()) for _s, _i, r in win.box._cells(0, 10 ** 6)}
    assert not win.b_even.isChecked()
    win.b_even.click()
    assert box.even and win.conf["even"] and len(sizes()) == 1
    [(w, h)] = sizes()
    assert w == h and max(r.right() for _s, _i, r in box._cells(0, 10 ** 6)) < box.viewport().width()
    first = next(s for s in range(len(box._sections())) if box._sections()[s].assets)
    r = box._cell_rect(first, 0)
    assert box._hit(r.center() - QPoint(0, box.verticalScrollBar().value())) == (first, 0)
    win.zoom.setValue(window_module.CELL_MAX)
    assert len(sizes()) == 1 and next(iter(sizes()))[0] > w

    dialog = window_module.SettingsDialog(win, win.conf)
    assert dialog.even.isChecked()
    dialog.even.setChecked(False)
    win._use_even(dialog.values()["even"])
    assert not box.even and not win.b_even.isChecked() and not win.conf["even"]


def test_the_words_under_the_thumbnails(win):
    box = win.box
    win.until(lambda: box.loaded_assets())
    assert all(not a.name for a in box.loaded_assets())      # Immich's own timeline has no names
    box.set_text(True)
    assert box.text and not box._words                       # nothing to show: no room is reserved
    plain = [r.height() for _s, _i, r in box._cells(0, 10 ** 6)]
    gaps = lambda: [nxt[0] - (row[0] + row[1]) for row, nxt in zip((r[:2] for r in box._rows_of(0)),
                                                                   list(box._rows_of(0))[1:])]
    assert set(gaps()) == {GAP}
    box.loaded_assets()[0].name = "IMG_20240517_101112.jpg"
    box._relayout()
    assert box._words
    assert [r.height() for _s, _i, r in box._cells(0, 10 ** 6)] == plain   # the pictures themselves are unchanged
    assert set(gaps()) == {GAP + TEXT_H}                   # the room below belongs to the row
    scroll = box.verticalScrollBar().value()
    r = box._cell_rect(0, 0)
    assert box._hit(r.center() - QPoint(0, scroll)) == (0, 0)
    assert box._hit(QPoint(r.center().x(), r.bottom() + 6 - scroll)) == (0, 0)        # the words belong to the picture
    assert box._hit(QPoint(r.center().x(), r.bottom() + TEXT_H + 2 - scroll)) == (None, None)
    box.loaded_assets()[0].name = "a.jpg"                  # short enough to see where it stands
    shot = QImage(box.viewport().size(), QImage.Format.Format_RGB32)
    box.viewport().render(shot)
    empty = shot.pixel(r.left(), r.bottom() + 3 - scroll)
    ink = [x for x in range(r.left(), r.right() + 1) if any(shot.pixel(x, y - scroll) != empty for y in range(r.bottom() + 3, r.bottom() + TEXT_H))]
    assert ink and ink[-1] - ink[0] < r.width() / 2 and abs((ink[0] + ink[-1]) / 2 - r.center().x()) <= 2      # in the middle
    dialog = window_module.SettingsDialog(win, win.conf)
    assert not dialog.thumb_text.isChecked()
    dialog.thumb_text.setChecked(True)
    win.conf.update(dialog.values())
    win.box.set_text(win.conf["thumb_text"])
    assert box.text and win.conf["thumb_text"]


def test_the_name_is_changed_where_it_stands(win, monkeypatch):
    win.fake.people = [person("a", "Anne"), person("b", "Bo")]
    win.reload(tree_only=True)
    win.until(lambda: len(win.people.people) == 2)
    assert win.b_person.isHidden()
    win._open_person("a", "Anne")
    win.until(lambda: win._person_shown() == "a")
    assert not win.b_person.isHidden() and win.view_title.text() == "Anne"
    win._edit_name()                                    # locked
    assert win.name_field.isHidden() and win.fake.writes == []

    win.conf["read_only"] = win.client.read_only = False
    win._refresh_actions()
    field = win.name_field
    QTest.mouseClick(win.view_title, Qt.MouseButton.LeftButton)
    assert not field.isHidden() and win.view_title.isHidden() and field.selectedText() == "Anne"
    field.setText("Noe annet")
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert field.isHidden() and win.view_title.text() == "Anne" and win._person_shown() == "a"
    win._edit_name()
    field.setText("  ")
    QTest.keyClick(field, Qt.Key.Key_Return)            # nobody is without a name because of this
    wait(50)
    assert win.fake.writes == []

    win._edit_name()
    field.setText("Anne Lie")
    win.fake.people = [person("a", "Anne Lie"), person("b", "Bo")]
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert win.view_title.text() == "Anne Lie"
    win.until(lambda: win.fake.writes and win._called("a") == "Anne Lie")
    assert win.fake.writes.pop() == ("PATCH", "/people/a", {"name": "Anne Lie"}) and win.view_title.text() == "Anne Lie"

    monkeypatch.setattr(window_module, "ask", lambda *_a, **_k: False)     # someone else has that name
    win._edit_name()
    field.setText("bo")
    QTest.keyClick(field, Qt.Key.Key_Return)
    wait(50)
    assert win.fake.writes == [] and win.view_title.text() == "Anne Lie"
    assert QApplication.focusWidget() in (None, win.box) and win.focusWidget() is win.box
    asked = []
    monkeypatch.setattr(window_module, "ask", lambda *a, **_k: asked.append(a) or True)
    win._edit_name()
    field.setText("Bo")
    field.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))      # on the way to something else: no question then
    assert field.isHidden() and not asked and win.view_title.text() == "Anne Lie"
    win._edit_name()
    field.setText("Bo")
    win.fake.people = [person("b", "Bo")]
    QTest.keyClick(field, Qt.Key.Key_Return)
    win.until(lambda: win.fake.writes and win._person_shown() == "b")
    assert win.fake.writes.pop() == ("POST", "/people/b/merge", {"ids": ["a"]}) and not win.b_back.isHidden()

    win._became("b", "c", "Carl")                       # while something else is shown, the way back leads to who they are now
    assert win._now("a") == "c"
    win._joined.clear()
    win.until(lambda: not win._on_way)

    win._open_person("b", "Bo")
    win.until(lambda: win._person_shown() == "b")
    win._edit_name()                                    # and then the user goes somewhere else
    win._fetch_view(lambda: window_module.timeline_view(win.client, "Alle"), "Alle")
    win.until(lambda: win.view_title.text() == "Alle")
    assert field.isHidden() and win.b_person.isHidden() and not win.view_title.isHidden()


def test_what_can_be_done_with_a_person_is_there_among_the_pictures_too(win, monkeypatch):
    win.fake.people = [person("a", "Anne")]
    win.conf["read_only"] = win.client.read_only = False
    win._refresh_actions()
    win.reload(tree_only=True)
    win.until(lambda: len(win.people.people) == 1)
    win._open_person("a", "Anne")
    win.until(lambda: win._person_shown() == "a" and win.box.loaded_assets())
    films, seen = [], []
    win.people.filming.disconnect()
    win.people.filming.connect(lambda *who: films.append(who))

    def look(menu, _at):
        inner = next((a.menu() for a in menu.actions() if a.menu()), menu)
        seen.append([a.text() for a in inner.actions()])
        inner.actions()[0].trigger()
    monkeypatch.setattr(window_module.Menu, "exec", look)
    win.b_person.click()
    win.box.go_to((0, 0))
    win._context_menu(QPoint(0, 0))
    assert films == [("a", "Anne")] * 2 and seen[0] == seen[1] and len(seen[0]) == 3
