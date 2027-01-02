"""The window with pictures on this PC. Only generated files in a temporary folder, and a fake Immich."""

import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QIcon, QImage

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

import core.api
import ui.window as window_module
from core.catalog import ALWAYS, NEVER, ONCE, ident
from core.config import HINT_ROOM
from core.library import whole
from test_ui import Fake, app, pick, tile  # noqa: F401 (app is a fixture)
from tests.test_ui import wait
from ui import folders, shell


def picture(path: Path, color="#336699", w=400, h=300) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return str(path)


@pytest.fixture
def win(app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    fake, real, binned = Fake(), core.api.ImmichClient, []
    monkeypatch.setattr(window_module, "ImmichClient", lambda s, k, ro: real(s, k, ro, httpx.MockTransport(fake)))
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: True)
    monkeypatch.setattr(window_module.credentials, "load_key", lambda s: "k" if s else None)
    real_atlas, piece = window_module.Atlas, tile()
    monkeypatch.setattr(window_module, "Atlas",
                        lambda folder, tiles="", search="": real_atlas(folder, tiles, search,
                                                                       transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=piece))))

    def to_bin(path):                           # as Windows: not while the file is open. The app then tries again
        try:
            os.remove(path)
        except OSError:
            return False
        binned.append(path)
        return True
    monkeypatch.setattr(shell, "QFile", SimpleNamespace(moveToTrash=to_bin))
    w = window_module.Window(QIcon())
    for unseen in (w, w.colours.view().window()):
        unseen.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    w.fake, w.binned, w.pictures = fake, binned, tmp_path / "Bilder"
    w.paths = [picture(w.pictures / "Ferie" / f"IMG_2024051{i}_120000.jpg") for i in range(3)]
    w.paths.append(picture(w.pictures / "IMG_20230102_030405.png", h=600))

    def until(check, seconds=8):
        end = time.time() + seconds
        while not check():
            app.processEvents()
            assert time.time() < end, "timed out"
            time.sleep(0.002)
    w.until = until
    yield w
    w.viewer.edits = w.viewer.saved
    w.close()


def open_local(w, modes=None):
    w._library().set_modes(modes or {str(w.pictures): ALWAYS})
    w.open_source("local")
    w.until(lambda: len(w.box.loaded_assets()) == 4 and not w.finder.running)


def test_first_start_asks_where_the_pictures_are(win, monkeypatch):
    asked = []

    class Answer(folders.Welcome):
        def exec(self):
            asked.append(self)
            self._choose("local")

    def choose(self):
        self.choose(str(win.pictures), ALWAYS)
        return 1
    monkeypatch.setattr(window_module, "Welcome", Answer)
    monkeypatch.setattr(window_module.FolderDialog, "exec", choose)
    win.start()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert asked and win.conf["source"] == "local" and win.switch.buttons["local"].isChecked()
    names = [path for path, _ in win.tree._all(win.tree.invisibleRootItem())]
    assert ("Mapper", "Bilder", "Ferie") in names and ("Papirkurv",) not in names and ("Personer",) in names
    assert not win.b_import.isVisible() and not win.b_lock.isVisible()


def test_an_existing_user_still_opens_immich(win, monkeypatch):
    win.conf["server"] = "http://immich.test"
    monkeypatch.setattr(window_module, "Welcome", None)
    win.start()
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert win.switch.buttons["immich"].isChecked() and win.b_import.isVisible()


def test_saying_no_to_folders_leaves_immich_as_it_was(win, monkeypatch):
    win.connect_to("http://immich.test", "k")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    monkeypatch.setattr(window_module.FolderDialog, "exec", lambda self: 0)
    win.open_source("local")
    assert win.client is win.immich and win.switch.buttons["immich"].isChecked() and win.conf["source"] == "immich"


def test_switching_back_and_forth_keeps_both(win):
    win.connect_to("http://immich.test", "k")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    immich = win.client
    open_local(win)
    assert win.local and win.immich is immich
    win.open_source("immich")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert win.client is immich and win.search_strip.isHidden()
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 4)


def test_folder_in_the_list_and_f5(win):
    open_local(win)
    item = next(i for path, i in win.tree._all(win.tree.invisibleRootItem()) if path[-1] == "Ferie")
    win.tree.setCurrentItem(item)
    win._open_item(item)
    win.until(lambda: len(win.box.loaded_assets()) == 3 and win.view_title.text() == "Ferie")
    picture(win.pictures / "Ferie" / "IMG_20240520_120000.jpg", "#aa3344")
    win.refresh()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert win.view_title.text() == "Ferie"


def test_new_pictures_do_not_take_away_a_selection(win):
    open_local(win)
    pick(win, ident(win.paths[0]))
    picture(win.pictures / "IMG_20250520_120000.jpg")
    win.find_pictures()
    win.until(lambda: win.catalog.total() == 5 and not win.finder.running)
    for _ in range(20):
        win.until(lambda: True)
    assert [a.id for a in win.tray()] == [ident(win.paths[0])]


def test_star_and_trash(win):
    open_local(win)
    win.conf["read_only"] = True                # the lock is about Immich
    pick(win, ident(win.paths[0]))
    win.b_star.click()
    win.until(lambda: win.catalog.asset(ident(win.paths[0]))["isFavorite"])
    pick(win, ident(win.paths[3]))
    win.b_trash.click()
    win.until(lambda: win.binned == [win.paths[3]] and len(win.box.loaded_assets()) == 3)
    assert not win.fake.uploads


def test_an_edit_becomes_a_new_file(win):
    open_local(win)
    before = Path(win.paths[2]).read_bytes()
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None and v.info)
    assert not v.b_person.isHidden() and "Windows" in v.b_trash.toolTip()
    v._set_editing(True)
    v.b_right.click()
    assert not v.b_copy.isHidden() and not v.b_save.isHidden() and v.b_back.isHidden()
    v.b_copy.click()
    copy = Path(win.paths[2]).with_name(Path(win.paths[2]).stem + " (redigert).jpg")
    win.until(lambda: copy.exists() and win.catalog.total() == 5)
    assert Path(win.paths[2]).read_bytes() == before
    info = win.catalog.asset(ident(str(copy)))
    assert (info["width"], info["height"]) == (300, 400) and info["localDateTime"][:10] == "2024-05-12"
    win.until(lambda: not v._copies)


def test_saving_on_the_file_and_bringing_the_original_back(win):
    open_local(win)
    path = Path(win.paths[2])
    before, when = path.read_bytes(), path.stat().st_mtime
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None and v.info)
    was, key = v.asset.id, v.asset.cache_key
    v._set_editing(True)
    v.b_right.click()
    v.sliders["brightness"].setValue(30)
    v.b_save.click()
    win.until(lambda: not v._copies and v.info and v._plain is not None)
    assert path.read_bytes() != before and win.catalog.total() == 4 and int(path.stat().st_mtime) == int(when)
    assert v.asset.id == was and v.asset.cache_key != key and (v._plain.width() < v._plain.height()) and not v.unsaved
    assert v.editing and not v.b_back.isHidden() and v.b_copy.isHidden()
    v.b_back.click()
    win.until(lambda: not v._copies and v.info and v._plain is not None)
    assert path.read_bytes() == before and win.binned == [str(path)] and v.b_back.isHidden() and v.asset.cache_key == key
    assert not list(path.parent.glob(".immicasa*"))


def test_this_day_in_the_list_and_from_a_picture(win):
    open_local(win)
    tree = win.tree
    win._open_item(win._item_for(tree.invisibleRootItem(), ("today",)))
    win.until(lambda: not win._on_way)
    asset = win.catalog.asset(ident(win.paths[0]))
    win._open_all()
    win.until(lambda: win.box.loaded_assets())
    pick(win, ident(win.paths[0]))
    win.same_day()
    win.until(lambda: not win._on_way and win.box.view_data.total)
    assert all(win.catalog.asset(a.id)["localDateTime"][5:10] == asset["localDateTime"][5:10] for a in win.box.loaded_assets())
    assert not win.b_back.isHidden()
    win._back()
    win.until(lambda: win.box.view_data is win._all)


def test_a_picture_that_is_being_saved_cannot_be_edited_meanwhile(win, monkeypatch):
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v, go = win.viewer, threading.Event()
    ready = lambda: v._plain is not None and v.info is not None
    win.until(ready)
    real = win.catalog.replace
    monkeypatch.setattr(win.catalog, "replace", lambda *a: (go.wait(20), real(*a)))
    was = v.asset.id
    v._set_editing(True)
    v.sliders["brightness"].setValue(30)
    v.b_save.click()
    v.step(1)
    win.until(lambda: v.asset.id != was and ready())
    assert v.sliders["gamma"].isEnabled()
    v.step(-1)
    win.until(lambda: v.asset.id == was and ready())
    assert not v.sliders["gamma"].isEnabled() and not v.b_left.isEnabled() and v.hint.text()
    go.set()
    win.until(lambda: not v._copies and ready())
    assert v.sliders["gamma"].isEnabled() and v.asset.id == was and not v.unsaved


def test_upload_from_the_pc(win):
    win.conf["server"], win.conf["read_only"] = "http://immich.test", False
    open_local(win)
    pick(win, ident(win.paths[0]), ident(win.paths[1]))
    win.upload_tray()
    win.until(lambda: len(win.fake.uploads) == 2 and not win.uploads.left)
    assert win.local and all(os.path.exists(p) for p in win.paths)


def test_no_upload_while_immich_is_locked(win):
    win.conf["server"], win.conf["read_only"] = "http://immich.test", True
    open_local(win)
    pick(win, ident(win.paths[0]))
    win.upload_tray()
    assert "skrivebeskyttet" in win._toast.text() and not win.fake.uploads


def boxes(item) -> tuple:
    """What the two boxes say: 0 empty, 1 a line, 2 ticked, None for no box."""
    return item.data(0, folders.BOX), item.data(1, folders.BOX)


def test_the_folder_window(win, monkeypatch):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtTest import QTest
    for name in ("Privat/a.jpg", "Privat/Dele/b.jpg"):
        picture(win.pictures / name)
    root, private, share = str(win.pictures), str(win.pictures / "Privat"), str(win.pictures / "Privat" / "Dele")
    monkeypatch.setattr(folders, "disks", lambda: [(str(win.pictures.parent), "Alt")])
    d = folders.FolderDialog(win, {}, win.tasks)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    alt = d.tree.topLevelItem(0)
    assert boxes(alt) == (0, None) and not alt.isExpanded() and d.said.text() == "Ingen mapper er med."
    alt.setExpanded(True)
    win.until(lambda: alt.childCount() and alt.child(0).data(0, folders.PATH))
    top = next(alt.child(i) for i in range(alt.childCount()) if alt.child(i).data(0, folders.PATH) == root)
    top.setExpanded(True)
    win.until(lambda: top.childCount() == 2 and top.child(1).data(0, folders.PATH))

    def click(item, column=0):
        rect = QRectF(d.tree.visualItemRect(item))
        rect.setLeft(d.tree.columnViewportPosition(column) + (rect.left() if column == 0 else 0))
        rect.setWidth(d.tree.columnWidth(column) - (rect.left() if column == 0 else 0))
        QTest.mouseClick(d.tree.viewport(), Qt.MouseButton.LeftButton, pos=d.tree.rows.boxes(rect, column).center().toPoint())
    click(top)
    assert d.modes == {root: ALWAYS} and boxes(top) == boxes(top.child(1)) == (2, 2) and boxes(alt) == (1, None)
    click(top.child(1))
    assert d.modes == {root: ALWAYS, private: NEVER} and boxes(top.child(1)) == (0, None)
    d.choose(share, ALWAYS)
    assert boxes(top.child(1)) == (1, None) and d.said.text() == "2 mapper er med."
    click(top, 1)                               # those below that are left out stay so
    assert d.modes == {root: ONCE, private: NEVER, share: ONCE} and boxes(top) == (2, 0) and "2 av dem" in d.said.text()
    d.tree.setCurrentItem(top)
    QTest.keyClick(d.tree, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)
    assert d.modes[root] == ALWAYS
    QTest.mouseClick(d.tree.viewport(), Qt.MouseButton.LeftButton, pos=d.tree.visualItemRect(top).center())
    assert d.modes[root] == ALWAYS              # the name only chooses it
    QTest.keyClick(d.tree, Qt.Key.Key_Space)
    assert not d.modes and boxes(top) == boxes(top.child(1)) == (0, None)
    click(top)                                  # one click too many costs nothing
    assert d.modes == {root: ALWAYS, private: NEVER, share: ALWAYS}
    click(top.child(1))                         # only something below: all, nothing, and as it was
    assert boxes(top.child(1)) == (2, 2)
    click(top.child(1))
    assert boxes(top.child(1)) == (0, None)
    click(top.child(1))
    assert d.modes == {root: ALWAYS, private: NEVER, share: ALWAYS}
    d.grab()
    d.close()


def test_the_folder_window_opens_where_the_folders_are(win, monkeypatch):
    for name in ("Privat/a.jpg", "Privat/Dele/b.jpg"):
        picture(win.pictures / name)
    root, private, share = str(win.pictures), str(win.pictures / "Privat"), str(win.pictures / "Privat" / "Dele")
    monkeypatch.setattr(folders, "disks", lambda: [(root, "Bilder"), (str(win.pictures.parent), "Alt")])
    gone, away = str(win.pictures / "Borte" / "Dypt"), "\\\\borte\\bilder"
    d = folders.FolderDialog(win, {root: ALWAYS, private: NEVER, share: ONCE, gone: ALWAYS, away: ALWAYS}, win.tasks)
    top, other = d.tree.topLevelItem(0), d.tree.topLevelItem(1)
    win.until(lambda: top.childCount() == 3 and top.child(2).childCount() and top.child(2).child(0).data(0, folders.PATH) == share)
    assert top.isExpanded() and top.child(2).isExpanded() and not top.child(2).child(0).isExpanded()
    assert not other.isExpanded() and boxes(other) == (1, None)                 # once is enough
    assert top.child(0).data(0, folders.PATH) == gone and boxes(top.child(0)) == (2, 2)         # so that it can be taken away
    assert d.tree.topLevelItem(2).data(0, folders.PATH) == away and d.tree.topLevelItemCount() == 3
    assert d.tree.currentItem() is top
    d.choose(away, NEVER)
    assert away not in d.modes

    def closed(_path):
        raise OSError
    monkeypatch.setattr(folders, "subfolders", closed)                          # what is included can be taken away there as well
    d._list(other)
    win.until(lambda: other.childCount() == 2)
    assert other.child(0).data(0, folders.PATH) is None and other.child(1).data(0, folders.PATH) == root
    d.close()

@pytest.mark.parametrize("kind", ["jpg", "png", "bmp", "webp", "tif"])
def test_drawing(app, tmp_path, kind):  # noqa: F811
    path = picture(tmp_path / f"a.{kind}", w=2000, h=1000)
    small = QImage.fromData(shell.draw(path, "thumbnail"))
    assert small.width() == 2 * small.height() and 256 <= small.width() <= 600
    assert QImage.fromData(shell.draw(path, "preview")).width() == 2000


def test_a_format_windows_cannot_draw(app, tmp_path):  # noqa: F811
    (tmp_path / "a.nef").write_bytes(b"x" * 100)
    with pytest.raises(ValueError, match="NEF"):
        shell.draw(str(tmp_path / "a.nef"), "preview")


def test_the_line_shows_only_waits_that_are_noticed(win):
    line = win.activity
    win.until(lambda: not win.tasks._awaited)
    win.tasks.run(lambda: time.sleep(0.05))
    win.until(lambda: not win.tasks._awaited)
    end = time.time() + 0.6
    win.until(lambda: time.time() > end or not line.isHidden())
    assert line.isHidden()
    win.tasks.run(lambda: time.sleep(0.6))
    win.until(lambda: not line.isHidden())
    assert line._tick.isActive() or line.still
    win.until(line.isHidden)
    assert not line._tick.isActive() and not win.tasks._awaited
    win.tasks.run(lambda: time.sleep(0.6), quiet=True)
    end = time.time() + 0.7
    win.until(lambda: time.time() > end)
    assert line.isHidden()


def test_a_failing_answer_does_not_leave_the_line_on(win):
    win.tasks.run(lambda: 1 / 0)                # nobody asked to hear about it
    win.tasks.run(lambda: 1 / 0, None, lambda exc: None)
    win.until(lambda: not win.tasks._awaited)


def test_a_sleeping_disk_never_locks_the_window(win, monkeypatch):
    import threading

    from core import scanner
    open_local(win)
    gate, real = threading.Event(), os.scandir
    monkeypatch.setattr(scanner.os, "scandir", lambda p: gate.wait(10) and real(p))
    win.find_pictures()
    began = time.monotonic()
    win.finder.stop()
    win.find_pictures()
    assert time.monotonic() - began < 0.3
    gate.set()
    win.until(lambda: not win.finder.running)
    assert win.catalog.total() == 4


def test_news_from_a_stopped_search_is_ignored(win):
    open_local(win)
    win.find_pictures()
    old = win.finder._cancel
    win.finder.stop()
    win._search_began = 0
    win.finder._said.emit(old, (5, 0, "x"), False)
    assert win.search_strip.isHidden()


def test_a_large_unknown_file_is_not_read_for_a_small_picture(app, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "a.mkv"
    path.write_bytes(b"x" * 1000)
    monkeypatch.setattr("builtins.open", lambda *a, **k: 1 / 0)
    assert shell.draw(str(path), "thumbnail") == b""


def test_immich_that_does_not_answer_says_so(win, monkeypatch):
    win.connect_to("http://immich.test", "k")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    open_local(win)
    monkeypatch.setattr(core.api.ImmichClient, "albums", lambda self: 1 / 0)
    win.open_source("immich")
    win.until(lambda: "Kunne ikke hente" in win.box.message)


def test_connecting_twice_keeps_the_queue(win):
    win.connect_to("http://immich.test", "k")
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    first = win.immich
    win.connect_to("http://immich.test", "k")
    assert win.switch.buttons["immich"].isChecked() and win.b_import.isVisible()
    win.until(lambda: len(win.box.loaded_assets()) == 8)
    assert win.immich is first and win.client is first


def test_a_video_is_let_go_before_it_is_deleted(win):
    open_local(win)
    calls = []
    win.viewer.let_go = lambda ids: calls.append("slipp") or True
    win.viewer.play_again = lambda ids: calls.append("spill")
    win.catalog._recycle = lambda p: calls.append("slett") or False
    pick(win, ident(win.paths[0]))
    win.trash()
    win.until(lambda: calls == ["slipp", "slett", "spill"])
    assert win.catalog.total() == 4


def test_nothing_else_opens_while_the_window_is_built(app, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QEvent, QObject
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    shown = []

    class Watch(QObject):
        def eventFilter(self, o, e):
            if e.type() == QEvent.Type.Show and o.isWidgetType() and o.isWindow():
                shown.append(type(o).__name__)
            return False
    watch = Watch()
    app.installEventFilter(watch)
    w = window_module.Window(QIcon())
    app.removeEventFilter(watch)
    w.close()
    assert not shown


@pytest.mark.parametrize("w, h", [(300, 400), (400, 300), (1000, 200), (200, 1000)])
def test_effect_previews_show_the_whole_picture(app, w, h):  # noqa: F811
    from PySide6.QtGui import QPixmap

    from ui.viewer import EffectTile
    tile = EffectTile("Sepia", lambda: None)
    before = tile.size()
    tile.preview = QPixmap(w, h)
    r = tile.picture_rect()
    assert r.width() / r.height() == pytest.approx(w / h) and tile.size() == before
    assert r.top() >= 2 and r.bottom() <= tile.PICTURE + 2.01 and r.left() >= 1.99 and r.right() <= tile.width() - 1.99


def choose(box, value):
    box.setCurrentIndex(box.findData(value))
    box.activated.emit(box.currentIndex())


def names(w):
    return [w.client.asset(a.id)["originalFileName"] for a in w.box.loaded_assets()]


def test_the_order_is_chosen_and_remembered(win):
    open_local(win)
    newest = names(win)
    assert [win.order.itemData(i) for i in range(win.order.count())] == ["newest", "oldest", "name", "name_down", "size"]
    choose(win.order, "name")
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert names(win) == sorted(newest) and [s.title for s in win.box.view_data.sections] == ["I"]
    assert not win.b_newest.isEnabled() and win.conf["sort"] == "name"
    win.reload()                                                # as when new pictures are found
    assert names(win) == sorted(newest)
    win._open_all("2023-01")                                    # a month in the list only makes sense by date
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert names(win) == newest and win.order.currentData() == "newest"
    choose(win.order, "oldest")
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert names(win) == newest[::-1]


def test_only_videos_also_in_a_search_and_on_the_way_back(win):
    open_local(win)
    choose(win.kind, "video")
    win.until(lambda: win.box.message == "Ingen videoer her.")
    choose(win.kind, "image")
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    win.search.setText("img_2024")
    win._search()
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    choose(win.order, "name")
    win.until(lambda: names(win) == [f"IMG_2024051{i}_120000.jpg" for i in range(3)])
    win._visit("Ferie", lambda: window_module.timeline_view(win.client, "Ferie", folder=str(win.pictures / "Ferie"),
                                                             **win._arranged()), None)
    win.until(lambda: win.view_title.text() == "Ferie" and len(win.box.loaded_assets()) == 3)
    choose(win.order, "name_down")
    win.until(lambda: names(win) == [f"IMG_2024051{i}_120000.jpg" for i in (2, 1, 0)])
    assert not win.b_back.isHidden()                            # still the way back
    win.b_back.click()
    win.until(lambda: win.view_title.text().startswith("Søk") and names(win) == [f"IMG_2024051{i}_120000.jpg" for i in (2, 1, 0)])


def test_immich_only_offers_the_dates(win):
    open_local(win)
    choose(win.order, "name")
    win.connect_to("http://x", "k")
    win.until(lambda: win.client and not win.client.is_local and win.box.loaded_assets())
    assert win.order.count() == 2 and win.order.currentData() == "newest"
    choose(win.order, "oldest")
    win.until(lambda: any(f.get("order") == "asc" for f in win.fake.filters))


def test_the_size_pictures_are_shown_in(win, monkeypatch):
    from ui import prefs
    monkeypatch.setattr(prefs, "fit", "whole")
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v, c = win.viewer, win.viewer.canvas
    win.until(lambda: v._plain is not None and v.info)
    width, height = c.target().width(), c.target().height()
    assert abs(width - c.free().width()) < 1 or abs(height - c.free().height()) < 1       # small pictures are enlarged
    for fit, check in (("own", lambda t: abs(t.width() * v.devicePixelRatioF() - 400) < 1),
                       ("width", lambda t: abs(t.width() - c.free().width()) < 1), ("height", lambda t: abs(t.height() - c.free().height()) < 1),
                       ("fill", lambda t: t.width() > c.free().width() - 1 and t.height() > c.free().height() - 1)):
        monkeypatch.setattr(prefs, "fit", fit)
        assert check(c.target()), fit
        c.zoom(1.5)
        assert c.zoomed_to and not check(c.target()) or fit == "fill"
        c.zoom(1 / 3)                                           # stops at the usual size on the way
        assert c.zoomed_to is None and check(c.target()), fit
        c.zoom(1.5)
        c.zoom(0)
        assert c.zoomed_to is None
    v.toggle_editing()
    v._crop_start()
    win.until(lambda: c.crop is not None)
    assert c.scale == 1.0                                       # all of it must be seen to be cropped
    v._crop_cancel()


def test_a_narrow_window_keeps_everything_in_reach(win):
    open_local(win)
    win.resize(940, 700)
    win.until(lambda: not win.b_show.text() and win.kind.width() >= win.kind.minimumSizeHint().width())
    for w in (win.order, win.kind, win.b_newest, win.zoom, win.b_show):
        assert w.mapTo(win, w.rect().topRight()).x() < win.width() and w.width() >= w.minimumSizeHint().width()
    assert win.b_show.accessibleName() == "Lysbilder"
    win.until(lambda: win.view_title.width() == win.view_title.sizeHint().width())      # the title is not cut
    win.resize(1600, 700)
    win.until(lambda: win.b_show.text() == "&Lysbilder" and not win.order.short and not win.view_count.isHidden())


def test_the_search_invitation_is_never_cut_off(win, app):  # noqa: F811
    open_local(win)
    full = win._hint()
    assert win.search.toolTip().split("\n")[0] == full                         # the tip keeps the whole invitation, whatever fits
    last = [-1]

    def settled():
        now = win.search.width()
        ok = now == last[0]
        last[0] = now
        return ok

    for width in (1000, 1150, 1290, 1600):
        win.resize(width, 700)
        win.until(settled)
        shown = win.search.placeholderText()
        assert shown in (full, win._short_hint())
        assert win.search.fontMetrics().horizontalAdvance(shown) <= win.search.width() - HINT_ROOM, width
    win.resize(960, 700)
    win.b_update.show()                                         # one button more takes room from the field
    win.until(settled)
    assert win.search.placeholderText() == win._short_hint()    # narrow: the same invitation in fewer words
    win.b_update.hide()
    win.resize(1600, 700)
    win.until(settled)
    assert win.search.placeholderText() == full                 # roomy: the whole invitation again


def test_everything_or_nothing_is_selected(win):
    open_local(win)
    assert win.b_all.accessibleName() == "Velg alle"
    win.b_all.click()
    assert len(win.tray()) == 4 and win.b_all.accessibleName() == "Velg ingen"
    win.b_all.click()
    assert not win.tray() and win.b_all.accessibleName() == "Velg alle"
    for si, s in enumerate(win.box.view_data.sections):         # the heading of a month does the same for the month
        win.box._select_section(si, False)
        assert len(win.tray()) == s.count
        win.box._select_section(si, False)
        assert not win.tray()


def test_months_that_were_never_shown_are_also_selected(win):
    win.connect_to("http://x", "k")
    win.until(lambda: win.box.view_data and win.box.view_data.total == 8)
    win.until(lambda: not any(s.loading for s in win.box.view_data.sections))
    win.box.view_data.sections[1].assets = None                 # as further down in a long library
    win.select_all()
    win.until(lambda: len(win.tray()) == 8)
    assert all(a is b for s in win.box.view_data.sections for a, b in zip(s.assets, (win.box.selected[x.id] for x in s.assets)))


def test_the_place_opens_in_a_map(win, monkeypatch):
    from ui import info
    opened, menus = [], []
    monkeypatch.setattr(info.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))

    class Menu(info.Menu):
        def exec(self, _p):
            menus.append(self)
    monkeypatch.setattr(info, "Menu", Menu)
    dto = {"localDateTime": "2024-05-10T12:00:00", "originalFileName": "hemmelig.jpg",
           "exifInfo": {"latitude": 69.6492, "longitude": -18.9553}}
    facts = info.describe(dto)
    assert ("globe", "Vis i kart", "69,6492° N, 18,9553° V", ("map", (69.6492, -18.9553), "")) in facts
    dto["exifInfo"] = {"latitude": 0, "longitude": 0}
    assert [f[3] for f in info.describe(dto) if f[0] == "globe"] == [("spot", None, "")]       # only an offer to add one
    win.viewer.facts.show_facts(facts)
    win.viewer.facts.findChild(info.QPushButton, "maps").click()
    for a in menus[0].actions()[:4]:
        a.trigger()
    assert len(opened) == 4 and all("69.6492" in u and "18.9553" in u and "hemmelig" not in u for u in opened)
    assert "69.649200_N_18.955300_W" in opened[3]


def test_long_writing_stays_behind_a_click(app):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QLabel
    from core.language import tr
    from ui import info
    from ui.theme import Button
    facts = info.Facts()
    facts.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    facts.show()
    long = "En lang tekst som holder på seg\n" * 8          # real picture writing has its own lines
    facts.show_facts([("text", "Tekst i bildet", long, None)])
    one = facts.findChildren(info.Fold)
    whole = [w for w in facts.findChildren(QLabel) if w.text() == long and not isinstance(w, info.Fold)]
    assert len(one) == 1 and one[0].text() == long and not one[0].isHidden() and one[0].toolTip() == long
    assert len(whole) == 1 and whole[0].isHidden()                                # the rest behind a click
    assert one[0].sizeHint().height() <= one[0].fontMetrics().height()           # one line, not every line of the text
    QApplication.sendEvent(one[0], QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                                               Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert one[0].isHidden() and not whole[0].isHidden()
    shut = facts.findChildren(Button)
    assert len(shut) == 1 and shut[0].toolTip() == tr("Skjul teksten")
    shut[0].click()
    assert not one[0].isHidden() and whole[0].isHidden() and shut[0].toolTip() == tr("Vis hele teksten")
    facts.show_facts([("text", "Tekst i bildet", "Kort tekst", None)])
    row = facts._lay.itemAt(0).widget()                      # the old lines are on their way out
    assert not row.findChildren(info.Fold) and not row.findChildren(Button)   # too short to fold
    assert any(w.text() == "Kort tekst" for w in row.findChildren(QLabel))
    facts.show_facts([("text", "Tekst i bildet", long, None), ("tag", "Ferie/Italia", "", None),
                      ("place", "Positano", "Contea di Salearno", None)])   # lines after the folded one
    one = facts.findChildren(info.Fold)
    whole = [w for w in facts.findChildren(QLabel) if w.text() == long and not isinstance(w, info.Fold)]
    QApplication.sendEvent(one[0], QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                                               Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert one[0].isHidden() and not whole[0].isHidden()     # the toggle works with lines after it too
    facts.close()


def test_the_more_menu_hangs_under_its_button(win):
    """The menu opens with its right edge in line with the button's, not the left one: the button
    sits at the right of the window, and a menu from the left edge would run off the screen."""
    from PySide6.QtWidgets import QMenu
    from ui.theme import Button
    more = next(b for b in win.findChildren(Button) if b.accessibleName() == "Flere valg")
    menu = next(m for m in more.findChildren(QMenu) if not m.title())
    menu.adjustSize()
    more.click()                                    # through the wiring, not just the method
    win.until(menu.isVisible)
    br = more.mapToGlobal(QPoint(more.width(), more.height()))
    mr = QPoint(menu.x() + menu.width(), menu.y())
    assert abs(br.x() - mr.x()) <= 1 and abs(br.y() - mr.y()) <= 1
    menu.close()


# ---- found by the review of sorting and selecting
def test_what_is_chosen_meanwhile_goes_before_select_all(win, monkeypatch):
    import threading
    win.connect_to("http://x", "k")
    win.until(lambda: win.box.view_data and win.box.view_data.total == 8 and len(win.box.loaded_assets()) == 8)
    view, gate, real = win.box.view_data, threading.Event(), win.box.view_data.load
    view.sections[1].assets = None
    view.load = lambda s: gate.wait(5) and real(s)
    win.select_all()
    win.box.clear_selection()
    win.box.go_to((0, 1))
    win.select_all()                                            # and once more, before the first has answered
    win.box.go_to((0, 2))
    gate.set()
    win.until(lambda: not win.tasks._awaited)
    assert len(win.tray()) == 1 and view.total == 8 and all(s.count for s in view.sections)


def many(win, n=60):
    for i in range(n):
        picture(win.pictures / "Mange" / f"{'abc'[i % 3]}{i}.jpg", w=40, h=30)
    win._library().set_modes({str(win.pictures): ALWAYS})
    win.open_source("local")
    win.until(lambda: win.box.view_data and win.box.view_data.total == n + 4 and not win.finder.running)


def test_new_pictures_do_not_move_a_view_sorted_by_name(win):
    many(win)
    win.resize(700, 600)
    choose(win.order, "name")
    win.until(lambda: len(win.box.loaded_assets()) >= 20)
    bar = win.box.verticalScrollBar()
    win.until(lambda: bar.maximum() > 300)
    bar.setValue(300)
    view = win.box.view_data
    win.reload()
    win.until(lambda: win.box.view_data is not view and win.box.view_data is not None)
    win.until(lambda: abs(bar.value() - 300) < 5)


def test_newest_is_at_the_bottom_when_the_oldest_come_first(win):
    many(win)                                                   # all from the same month, today
    choose(win.order, "oldest")
    win.until(lambda: len(win.box.loaded_assets()) == 64)
    win.b_newest.click()
    bar = win.box.verticalScrollBar()
    win.until(lambda: bar.value() == bar.maximum() > 0 and win.box.at_newest())


def test_a_search_typed_before_the_library_arrives_stays(win):
    open_local(win)
    win._all, win._make = None, None
    win.search.setText("img_2023")
    win._search()
    win.reload()
    win.until(lambda: win._all and not win.tasks._awaited)
    assert win.view_title.text() == "Søk: img_2023" and win.tree.currentItem() is None
    win.until(lambda: len(win.box.loaded_assets()) == 1)


def test_actual_size_follows_the_crop_and_zoom_can_be_kept(win, monkeypatch):
    from dataclasses import replace
    from ui import prefs
    monkeypatch.setattr(prefs, "fit", "actual")
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v, c = win.viewer, win.viewer.canvas
    ratio = v.devicePixelRatioF()
    win.until(lambda: v._plain is not None and v.info and c.whole)
    assert abs(c.target().width() * ratio - 400) < 1
    v._apply(replace(v.edits, crop=(0, 0, .5, .5)))
    win.until(lambda: c.whole == (200, 150) and abs(c.target().width() * ratio - 200) < 1)
    v.edits = v.saved
    monkeypatch.setattr(prefs, "fit", "whole")
    for keep in (True, False):
        monkeypatch.setattr(prefs, "keep_zoom", keep)
        c.zoom(0)
        c.zoom(3)
        was = v.asset
        v.step(1)
        win.until(lambda: v.asset is not was and v._plain is not None and v.info)
        assert (c.zoomed_to is not None) is keep
    monkeypatch.setattr(prefs, "keep_zoom", True)
    c.zoom(3)
    v.open((0, 0))                                              # from the library: a fresh start
    assert c.zoomed_to is None


def test_a_picture_smaller_than_the_window_stays_in_sight(win, monkeypatch):
    from PySide6.QtCore import QPointF
    from ui import prefs
    monkeypatch.setattr(prefs, "fit", "own")
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v, c = win.viewer, win.viewer.canvas
    win.until(lambda: v._plain is not None and v.info and c.whole)
    if c.home < .8:
        c.zoom(1.2, QPointF(2, 2))
        assert c.offset == QPointF()


def test_only_pictures_or_videos_in_immich(win):
    win.fake.videos = {"12-1", "12-3", "11-0", "11-1", "11-2"}
    win.connect_to("http://x", "k")
    win.until(lambda: win.box.view_data and win.box.view_data.total == 8)
    shown = lambda: [a.id for a in win.box.loaded_assets()]
    choose(win.kind, "video")
    win.until(lambda: sorted(shown()) == sorted(win.fake.videos))
    assert [s.bucket for s in win.box.view_data.sections] == ["2026-12-01", "2026-11-01"]
    choose(win.kind, "image")
    win.until(lambda: shown() == ["12-0", "12-2", "12-4"])      # November has nothing but videos
    assert [(s.bucket, s.count) for s in win.box.view_data.sections] == [("2026-12-01", 3)]
    win.select_all()
    assert len(win.tray()) == 3
    choose(win.kind, "")
    win.until(lambda: len(shown()) == 8)


def test_a_month_is_not_lost_when_a_partner_has_videos_in_it(win):
    from core.library import timeline_view
    win.fake.videos = {"11-0", "11-1", "11-2"}
    win.connect_to("http://x", "k")
    win.until(lambda: win.box.view_data and win.box.view_data.total == 8)
    client, real = win.client, win.client.search
    try:
        client.search = lambda *a, **k: (lambda r: {**r, "items": [{**d, "ownerId": "partner"} for d in r["items"]]})(real(*a, **k))
        client.me = lambda: {"id": "me"}
        assert timeline_view(client, "x", kind="video").total == 0
        assert timeline_view(client, "x", kind="image").sections[1].count == 3
        client.search = lambda *a, **k: (lambda r: {**r, "items": r["items"] * 2})(real(*a, **k))      # more than are there
        months = timeline_view(client, "x", kind="image").sections
        assert [m.count for m in months] == [5]
    finally:
        del client.search, client.me


@pytest.mark.parametrize("turned", range(1, 9))
def test_a_small_picture_is_the_right_way_up(app, tmp_path, turned):  # noqa: F811
    from test_picture import jpeg, with_orientation
    from ui import render
    corner = QImage(16, 12, QImage.Format.Format_RGB32)
    corner.fill(QColor("white"))
    for x in range(8):
        for y in range(6):
            corner.setPixelColor(x, y, QColor("red"))
    data = with_orientation(jpeg(corner.scaled(1600, 1200)), turned)
    path = tmp_path / "a.jpg"
    path.write_bytes(data)
    right = render.decode(data)
    small = QImage.fromData(shell.draw(str(path), "thumbnail"))
    assert max(small.width(), small.height()) == 400 and (small.width() > small.height()) == (right.width() > right.height())
    for fx, fy in ((.2, .2), (.8, .2), (.2, .8), (.8, .8)):
        a = small.pixelColor(int(small.width() * fx), int(small.height() * fy))
        b = right.pixelColor(int(right.width() * fx), int(right.height() * fy))
        assert abs(a.green() - b.green()) < 40


def test_windows_draws_what_is_only_in_the_cloud(app, tmp_path, monkeypatch):  # noqa: F811
    path, asked = picture(tmp_path / "a.jpg", w=2000, h=1500), []
    monkeypatch.setattr(shell, "picture", lambda p, side: asked.append(p) or QImage(400, 300, QImage.Format.Format_RGB32))
    assert shell.draw(path, "thumbnail") and not asked
    monkeypatch.setattr(shell, "IN_CLOUD", 0xFFFFFFFF)          # every file has some attribute
    assert shell.draw(path, "thumbnail") and asked == [path]


def test_pictures_are_fetched_ahead_the_way_one_scrolls(win, monkeypatch):
    for n in range(200):
        picture(win.pictures / "Mange" / f"IMG_202401{1 + n % 28:02}_{n:06}.jpg", w=40, h=30)
    win._library().set_modes({str(win.pictures): ALWAYS})
    win.open_source("local")
    win.until(lambda: win.box.view_data and win.box.view_data.total == 204 and not win.finder.running)
    win.resize(900, 520)
    box, bar, asked = win.box, win.box.verticalScrollBar(), []

    def all_there():
        bar.setValue((bar.value() + 200) % (bar.maximum() + 1))
        box._request_visible()
        return len(box.loaded_assets()) == 204
    win.until(all_there)
    monkeypatch.setattr(box.thumbs, "want", lambda items, replace=True: asked.append([i[2] for i in items]))
    y_of = {box._asset(si, i).id: r.y() for si, i, r in box._cells(0, 1 << 24) if box._asset(si, i)}
    h = box.viewport().height()
    for at in (0, bar.maximum() // 2):
        bar.setValue(at)
        box._request_visible()
    here = bar.value()
    far = [y_of[i] - here for i in asked[-1]]
    assert -h < far[0] < h and max(far) > 2 * h and min(far) > -h
    bar.setValue(here - 1)
    box._request_visible()
    box._request_visible()                                      # asked again without moving: still upwards
    far = [y_of[i] - here for i in asked[-1]]
    assert -h < far[0] < h and min(far) < -h and max(far) < 2 * h


def test_the_wall_is_drawn_again_only_for_what_is_seen(win):
    open_local(win)
    box = win.box
    win.until(lambda: not box._empty and not box._arrived.isActive())
    box._thumb_came("somewhere else")
    assert not box._arrived.isActive()
    box._empty.add("here")
    box._thumb_came("here")
    assert box._arrived.isActive()


def test_the_wall_asks_again_when_it_is_shown_again(win):
    open_local(win)
    box = win.box
    win.until(lambda: not box._empty)
    box.go_to((0, 0))
    win._open_viewer()
    win.until(lambda: win.viewer.info)
    win.thumbs.redraw()                                         # the gamma was changed
    box.refresh_thumbs()
    win.viewer.leave()
    win.until(lambda: box.isVisible() and all(win.thumbs.get(a.cache_key) for a in box.loaded_assets()))


def test_what_is_wanted_again_is_kept(app, tmp_path, monkeypatch):  # noqa: F811
    from ui import tasks
    monkeypatch.setattr(tasks.config, "THUMBS_IN_MEMORY", 4)
    thumbs, small = tasks.Thumbnails(tmp_path), QImage(4, 4, QImage.Format.Format_RGB32)
    for key in "abcd":
        thumbs._store(key, small, 0)
    thumbs.want([("b", "asset", "b"), ("a", "asset", "a")])
    thumbs._store("e", small, 0)
    thumbs._store("f", small, 0)
    assert list(thumbs._memory) == ["a", "b", "e", "f"]
    thumbs.stop()


def test_the_direction_is_the_way_the_user_scrolls(win):
    open_local(win)
    box, bar = win.box, win.box.verticalScrollBar()
    win.resize(940, 600)
    box._asked_at, box._up = 5000, True
    box.set_view(box.view_data)
    assert box._asked_at == 0 and not box._up
    box.set_cell(320)
    win.until(lambda: bar.maximum() > 40)
    bar.setValue(bar.maximum())
    box._request_visible()
    bar.setValue(bar.value() - 10)
    box._request_visible()
    assert box._up
    before = bar.value()
    box.set_cell(box.cell + 60)                                 # what is above grows, and what is seen is moved down
    assert bar.value() > before
    box._request_visible()
    assert box._up and box._asked_at == bar.value()


def test_the_buttons_at_the_bottom_lose_their_words_when_narrow(win):
    open_local(win)
    win.select_all()
    win.resize(940, 640)
    win._show_tray()
    win.until(lambda: not win.b_hold.text())
    for b in (*win._tray_words, win.b_clear):
        assert b.mapTo(win, b.rect().topRight()).x() < win.width() and b.width() >= b.minimumSizeHint().width()
    assert win.b_upload.accessibleName() == "Til Immich" and win.b_trash.accessibleName() == "Papirkurv" and not win.b_trash.text()
    for upload in (False, True):
        win.b_upload.setVisible(upload)
        for room, words in ((win._tray_needs(), True), (win._tray_needs() - 1, False)):      # at the very edge nothing is cut off
            win.resize(room, 700)
            win.until(lambda: bool(win.b_hold.text()) == words and win.tray_bar.width() > room - 40)
            win.tray_bar.layout().activate()
            for b in win._tray_words:
                assert b.isHidden() or b.width() >= b.sizeHint().width(), (upload, words, b.accessibleName() or b.text())
    win.resize(win._tray_needs(), 700)
    win.until(lambda: win.b_hold.text() == "&Hold" and win.b_trash.text() == "&Papirkurv")


def test_hits_while_the_user_types(win, monkeypatch):
    from PySide6.QtTest import QTest
    asked, real = [], window_module.search_view
    monkeypatch.setattr(window_module, "search_view", lambda c, text, *a, **k: asked.append(text) or real(c, text, *a, **k))
    open_local(win)
    win.activateWindow()
    win.search.setFocus()
    everything = win.box.view_data
    QTest.keyClicks(win.search, "img_2")
    assert win.box.view_data is everything and win.box.message != "Henter bilder …"        # it stays until the hits are there
    win.until(lambda: win.view_title.text() == "Søk: img_2")
    assert asked == ["img_2"] and win.focusWidget() is win.search          # once, and not for each letter
    QTest.keyClicks(win.search, "023")
    win.until(lambda: win.view_title.text() == "Søk: img_2023" and len(win.box.loaded_assets()) == 1)
    QTest.keyClicks(win.search, " ")
    wait(win._pause.interval() + 60)
    assert asked == ["img_2", "img_2023"]                        # the same words
    QTest.keyClick(win.search, Qt.Key.Key_Return)
    assert win.focusWidget() is win.box and asked == ["img_2", "img_2023"]
    win.search.setFocus()
    win.until(lambda: win.isActiveWindow() or win.activateWindow())       # another test may have taken it, and then shortcuts are dead
    QTest.keyClick(win.search, Qt.Key.Key_Escape)
    win.until(lambda: win.view_title.text() == "Alle bilder")
    assert not win.search.text() and win.box.view_data is win._all and win.b_back.isHidden() and win._spec[0] == "timeline"
    win.until(lambda: win.isActiveWindow() or win.activateWindow())       # another test may have taken it, and then shortcuts are dead
    QTest.keyClick(win.search, Qt.Key.Key_Escape)
    assert win.focusWidget() is win.box


def test_hits_on_their_way_do_not_take_over_what_is_opened_meanwhile(win):
    open_local(win)
    win.search.setText("img_2023")
    win._typed()
    win._look_up()                                              # on its way
    win._open_all()
    win.until(lambda: not win.tasks._awaited)
    assert win.view_title.text() == "Alle bilder" and win._make is None and win.b_back.isHidden()
    win._typed()
    win._visit("Ferie", lambda: window_module.timeline_view(win.client, "Ferie", folder=str(win.pictures / "Ferie")), None)
    assert not win._pause.isActive()
    win.until(lambda: win.view_title.text() == "Ferie")


def test_emptying_the_search_goes_back_also_from_a_folder(win):
    open_local(win)
    win._visit("Ferie", lambda: window_module.timeline_view(win.client, "Ferie", folder=str(win.pictures / "Ferie"),
                                                             **win._arranged()), None)
    win.until(lambda: win.view_title.text() == "Ferie")
    for words in ("img", "img_2023", "nothing like this"):
        win.search.setText(words)
        win._typed()
        win.until(lambda: win.view_title.text() == f"Søk: {words}")
    assert win.box.message == window_module.NO_HITS
    win.reload()                                                # new pictures were found
    win.until(lambda: not win.tasks._awaited)
    assert win.view_title.text() == "Søk: nothing like this" and not win.b_back.isHidden()
    win.search.clear()
    win._typed()
    win.until(lambda: win.view_title.text() == "Ferie")
    assert not win.b_back.isHidden()                            # and from there to where it was opened
    win.b_back.click()
    win.until(lambda: win.view_title.text() == "Alle bilder")


def test_the_cross_in_the_search_goes_back(win):
    from PySide6.QtWidgets import QToolButton
    open_local(win)
    win.search.setText("img_2023")
    win._typed()
    win.until(lambda: win.view_title.text().startswith("Søk"))
    win.search.findChild(QToolButton).click()
    win.until(lambda: win.view_title.text() == "Alle bilder")


def test_a_deleted_picture_does_not_come_back(win):
    """Deleted while something else was on its way, and with the way back open."""
    open_local(win)
    c, first = win.client, win.paths[0]
    ferie = lambda: window_module.timeline_view(c, "Ferie", folder=str(win.pictures / "Ferie"))
    win._fetch_view(ferie, "Ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    win.search.setText("img")
    win._look_up()
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 4)
    win.box.selected = {ident(first): next(a for a in win.box.loaded_assets() if a.id == ident(first))}
    win.trash()
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    win._drop_search()
    win.until(lambda: win.view_title.text() == "Ferie" and len(win.box.loaded_assets()) == 2)

    old = whole(ferie())                                        # fetched before the next one is deleted
    gone = win.box.loaded_assets()[0]
    began = win._edition
    win.box.selected = {gone.id: gone}
    win.trash()
    win.until(lambda: win._edition > began and len(win.box.loaded_assets()) == 1)
    win._up_to_date(old, began)
    assert gone.id not in [a.id for s in old.sections for a in s.assets] and old.total == 1


def test_opened_while_a_picture_is_being_deleted(win, monkeypatch):
    open_local(win)
    c, first, real = win.client, win.paths[0], shell.recycle
    monkeypatch.setattr(win.catalog, "_recycle", lambda p: time.sleep(.3) or real(p))
    win.box.selected = {ident(first): next(a for a in win.box.loaded_assets() if a.id == ident(first))}
    win.trash()
    win._fetch_view(lambda: window_module.timeline_view(c, "Ferie", folder=str(win.pictures / "Ferie")), "Ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    win.until(lambda: not os.path.exists(first) and len(win.box.loaded_assets()) == 2)
    win._open_all()
    win.until(lambda: win.box.view_data is win._all and len(win.box.loaded_assets()) == 3)


def test_a_star_shows_on_the_way_back(win):
    open_local(win)
    c = win.client
    win._fetch_view(lambda: window_module.timeline_view(c, "Ferie", folder=str(win.pictures / "Ferie")), "Ferie")
    win.until(lambda: len(win.box.loaded_assets()) == 3)
    win.search.setText("img")
    win._look_up()
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 4)
    win.box.select_all()
    win.star()
    win.until(lambda: all(a.favorite for a in win.box.loaded_assets()))
    win._drop_search()
    win.until(lambda: win.view_title.text() == "Ferie" and len(win.box.loaded_assets()) == 3)
    assert all(a.favorite for a in win.box.loaded_assets())


def test_the_undo_button_belongs_to_one_library(win):
    open_local(win)
    win.toast("4 filer har fått nytt navn.", lambda: None)
    win.conf["server"] = "http://x"
    win.open_source("immich")
    win.until(lambda: win.immich and win.box.loaded_assets())
    assert win._regret is None and win._b_regret.isHidden()


def test_the_words_in_the_search_go_when_a_source_is_opened(win):
    open_local(win)
    win.search.setText("img")
    win._look_up()
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 4)
    spec = ("timeline", "Med stjerne", {"isFavorite": True})
    win._open_item(win._item_for(win.tree.invisibleRootItem(), spec))
    win.until(lambda: win.view_title.text() == "Med stjerne")
    assert not win.search.text()


def test_captions_and_labels_in_the_files_when_the_user_says_so(win, monkeypatch):
    from core import metadata
    from ui.settings_dialog import SettingsDialog
    open_local(win)
    path, i, asked = Path(win.paths[0]), ident(win.paths[0]), []
    before = path.read_bytes()
    win.catalog.update_assets([i], description="Skrevet før")
    win.write_words()
    assert path.read_bytes() == before and not win.catalog.unwritten()

    def answer(on, include):
        monkeypatch.setattr(window_module, "ask", lambda *a, **_: asked.append(a) or include)
        monkeypatch.setattr(SettingsDialog, "exec", lambda d: d.in_files.setChecked(on) or 1)
        win.open_settings()
        win.until(lambda: not win._writing_words and not win.tasks._awaited)
    answer(True, False)
    assert len(asked) == 1 and path.read_bytes() == before and win.conf["in_files"]
    answer(False, True)
    assert len(asked) == 1
    answer(True, True)
    win.until(lambda: metadata.read(path).caption == "Skrevet før")
    assert win.catalog.asset(i)["exifInfo"]["description"] == "Skrevet før" and not win.catalog.unwritten()
    win.catalog.change_labels([i], ["Ferie/Italia"], [])
    win.write_words()
    win.catalog.update_assets([i], description="Nytt")
    win.write_words()                           # while the first one is under way
    win.until(lambda: not win._writing_words and not win.catalog.unwritten())
    f = metadata.read(path)
    assert f.caption == "Nytt" and "Ferie/Italia" in f.tags


def test_a_file_that_cannot_take_the_words_is_told_about_once(win, monkeypatch):
    open_local(win)
    i, told = ident(win.paths[0]), []
    win.catalog.in_files = True
    monkeypatch.setattr(win, "toast", lambda text, *a, **k: told.append(text))

    def refuse(_i):
        raise ValueError("Filen er skrivebeskyttet.")
    monkeypatch.setattr(win.catalog, "write_words", refuse)
    win.catalog.update_assets([i], description="x")
    win.write_words()
    win.until(lambda: told)
    assert Path(win.paths[0]).name in told[0] and win.catalog.unwritten() == [i]
    win.write_words(quiet=True)
    win.until(lambda: not win._writing_words)
    assert len(told) == 1


def test_the_same_picture_elsewhere(win):
    import shutil

    from test_alike import scene
    folder = win.pictures
    for p in win.paths:
        os.remove(p)
    scene(1).save(str(folder / "one.jpg"), "JPG", 92)
    scene(1).scaled(450, 300).save(str(folder / "small.jpg"), "JPG", 60)
    scene(2).save(str(folder / "other.jpg"), "JPG", 92)
    shutil.copy(folder / "one.jpg", folder / "copy.jpg")
    open_local(win)
    ids = {win.client.asset(a.id)["originalFileName"]: a for s in win.box.view_data.sections for a in s.assets or ()}
    for _ in range(2):                          # the second time the prints are there
        win.box.selected = {ids["one.jpg"].id: ids["one.jpg"]}
        win.find_alike()
        win.until(lambda: win.box.view_data and win.box.view_data.title == "Like bilder")
        found = [(s.title, [win.client.asset(a.id)["originalFileName"] for a in s.assets]) for s in win.box.view_data.sections]
        assert found == [("Dette bildet", ["one.jpg"]), ("Samme fil", ["copy.jpg"]), ("Samme bilde i en annen utgave", ["small.jpg"])]
        assert not win.b_back.isHidden()
        shown = win.box.view_data
        win.reload()                            # fetched again, as after a change
        win.until(lambda: win.box.view_data and win.box.view_data is not shown)
        assert len(win.box.view_data.sections) == 3
        win.b_back.click()
        win.until(lambda: win.box.view_data and win.box.view_data.title != "Like bilder")


def test_the_menu_of_an_open_picture(win, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None)
    asset = v.asset
    monkeypatch.setattr("ui.viewer.Menu.exec", lambda self, _pos: next(x for x in self.actions() if x.text() == "&Finn like bilder").trigger())
    v.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, v.canvas.mapTo(v, v.canvas.target().center().toPoint()), QPoint()))
    win.until(lambda: win.box.view_data and win.box.view_data.title == "Like bilder")
    assert win.box.view_data.sections[0].assets[0].id == asset.id
    win.b_back.click()
    win.until(lambda: win.pages.currentWidget() is v and v.asset and v.asset.id == asset.id)


def test_a_picture_without_copies_says_so(win):
    from test_alike import scene
    for n, p in enumerate(win.paths):
        scene(n).save(p)
    open_local(win)
    said = []
    win.toast = lambda text, *_a, **_k: said.append(text)
    win.find_alike(win.box.loaded_assets()[0])
    win.until(lambda: said)
    assert said[0].startswith("Fant ingen andre som ligner.") and len(said) == 1 and len(win.box.view_data.sections) == 1


def test_where_the_file_is(win, monkeypatch):
    from ui.info import PathLink, broken
    open_local(win)
    shown = []
    monkeypatch.setattr(shell.subprocess, "Popen", shown.append)
    a = win.box.loaded_assets()[0]
    path = win.client.path(a.id)
    win.box.selected = {a.id: a}
    win._selection()
    win.until(lambda: win.count.detail == os.path.dirname(path))
    assert win.count.title == os.path.basename(path) and "×" in win.count.beside
    win.box.go_to((0, 0))
    win._open_viewer()
    win.until(lambda: win.viewer.facts.findChild(PathLink) is not None)
    link = win.viewer.facts.findChild(PathLink)
    assert link.accessibleName() == win.client.path(win.viewer.asset.id) == link.text().replace("\n", "").replace("&&", "&")
    link.click()
    win.until(lambda: shown)
    assert shown == [f'explorer /select,"{link.accessibleName()}"']
    assert broken("C:\\one\\" + "x" * 12, lambda s: len(s) <= 8) == "C:\\one\\\nxxxxxxxx\nxxxx"


def test_a_face_that_was_read_before_it_was_changed_is_read_again(app, tmp_path):  # noqa: F811
    from ui import tasks
    thumbs, small = tasks.Thumbnails(tmp_path), QImage(4, 4, QImage.Format.Format_RGB32)
    thumbs.forget_faces()
    thumbs._store("person-a", small, 0)                         # on its way when they were forgotten
    assert thumbs.get("person-a") is None and "person-a" in thumbs._extra
    thumbs._store("b", small, 0)                                # a picture is the same as before
    thumbs._store("person-a", small, 1)
    assert thumbs.get("b") is not None and thumbs.get("person-a") is not None
    thumbs.stop()


def test_a_second_row_with_ctrl_and_shift_keeps_the_first(win):
    from PySide6.QtTest import QTest
    open_local(win)
    for n in range(8):
        picture(win.pictures / "Rekke" / f"IMG_20240601_1200{n:02}.jpg", "#3366aa")
    win.refresh()
    win.until(lambda: len(win.box.loaded_assets()) == 12 and not win.finder.running)
    box = win.box
    every = box.loaded_assets()
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    place = {a.id: (si, i) for si, s in enumerate(box._sections()) for i, a in enumerate(s.assets)}

    def click(n, how):
        at = place[every[n].id]
        box._reveal(at)
        QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, how, box._cell_rect(*at).center() - QPoint(0, box.verticalScrollBar().value()))
    chosen = lambda: [n for n, a in enumerate(every) if a.id in box.selected]
    click(0, ctrl)
    click(2, ctrl | shift)
    assert chosen() == [0, 1, 2]
    click(5, ctrl)
    click(7, ctrl | shift)
    assert chosen() == [0, 1, 2, 5, 6, 7]
    QTest.keyClick(box, Qt.Key.Key_Right, ctrl | shift)
    assert chosen() == [0, 1, 2, 5, 6, 7, 8]
    click(6, shift)                                             # only Shift: this row and nothing else
    assert chosen() == [5, 6]
