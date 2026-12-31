"""Going through the pictures: those beside are ready, full screen, animations."""

from datetime import date
import struct
import time

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFocusEvent, QWheelEvent
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest

import ui.fullscreen as fullscreen
from test_ui import app  # noqa: F401
from test_ui_local import open_local, picture, win  # noqa: F401
from ui.glass import EDGE
from ui import prefs, render
from ui import window as window_module
from core.config import CARD, CARD_GAP
from version import __version__


def viewing(win, pos=(0, 0)):  # noqa: F811
    open_local(win)
    win.resize(1200, 800)
    win.box.go_to(pos)
    win._open_viewer()
    win.until(lambda: win.viewer._plain is not None and win.viewer.info)
    return win.viewer


def test_the_next_picture_is_ready(win, monkeypatch):  # noqa: F811
    v = viewing(win)
    after = win.box.asset_at(win.box.step(v.pos, 1))
    win.until(lambda: v.ahead.has(after))
    v.step(1)
    assert v.asset is after and v._plain is not None            # at once, without waiting for anything
    asked = []
    real = v.client.thumbnail
    monkeypatch.setattr(v.client, "thumbnail", lambda *a, **k: asked.append(a[0]) or real(*a, **k))
    v.step(-1)
    assert v._plain is not None and v.asset.id not in asked     # the last one is kept
    v.ahead.forget(v.asset.id)
    assert not v.ahead.has(v.asset)
    v.leave()
    assert not v.ahead._kept and not v.ahead._bytes


def test_a_picture_under_way_is_not_fetched_twice(win, monkeypatch):  # noqa: F811
    import threading
    v = viewing(win)
    a, gate, asked, got = v.asset, threading.Event(), [], []
    v.ahead.clear()
    real = v.client.thumbnail
    monkeypatch.setattr(v.client, "thumbnail", lambda i, *r, **k: asked.append(i) or gate.wait(5) and real(i, *r, **k))
    v.ahead.want([a])
    win.until(lambda: asked)
    v.ahead.ask(a, got.append, got.append)
    v.ahead.want([])                                            # someone still waits for it
    gate.set()
    win.until(lambda: got)
    assert len(asked) == 1 and got[0].width() == v._plain.width()


def test_what_is_kept_has_a_limit(win, monkeypatch):  # noqa: F811
    from core import config
    v = viewing(win)
    monkeypatch.setattr(config, "AHEAD_BYTES", 1)
    v.ahead.clear()
    assets = win.box.loaded_assets()
    v.ahead.want(assets)
    win.until(lambda: not v.ahead._under_way)
    assert len(v.ahead._kept) == 1 and v.ahead._bytes == next(iter(v.ahead._kept.values())).sizeInBytes()


@pytest.fixture
def slow(monkeypatch):
    monkeypatch.setattr(fullscreen, "still", lambda: True)      # no sliding: at once


def test_full_screen_and_what_slides_in(win, slow, monkeypatch):  # noqa: F811
    v = viewing(win)
    full = v.full
    was = win.geometry()
    QTest.keyClick(v, Qt.Key.Key_F11)
    full._look.stop()                                           # the test holds the mouse
    assert win.isFullScreen() and v.canvas.dark
    win.until(lambda: v.canvas.size() == v.size())
    assert v.top_bar.isHidden() and v.bottom_bar.isHidden() and v.about.isHidden()
    middle = QPoint(v.width() // 2, v.height() // 2)
    full.look(middle)
    full.look(QPoint(middle.x(), 5))
    assert not v.top_bar.isHidden() and v.bottom_bar.isHidden() and v.canvas.size() == v.size()
    full.look(QPoint(middle.x(), v.top_bar.height() - 3))       # on the strip itself it stays
    assert not v.top_bar.isHidden()
    full.look(QPoint(middle.x(), v.height() - 5))
    assert v.top_bar.isHidden() and not v.bottom_bar.isHidden()
    full.look(QPoint(v.width() - 5, middle.y()))
    assert not v.about.isHidden() and v.about.geometry().right() == v.width() - 1 - EDGE
    full.look(middle)
    assert v.about.isHidden()
    QTest.keyClick(v, Qt.Key.Key_I)
    full.look(middle + QPoint(5, 5))
    assert not v.about.isHidden()
    monkeypatch.setattr(fullscreen, "FULL_REST_S", -1)
    full.look(middle + QPoint(5, 5))
    assert v.canvas.cursor().shape() == Qt.CursorShape.BlankCursor and not v.about.isHidden()
    QTest.keyClick(v, Qt.Key.Key_Right)
    assert v.pos != (0, 0)
    QTest.keyClick(v, Qt.Key.Key_Escape)
    assert not win.isFullScreen() and not v.canvas.dark and v.isVisible()
    assert not v.top_bar.isHidden() and not v.bottom_bar.isHidden() and not v.about.isHidden()
    assert v.canvas.cursor().shape() != Qt.CursorShape.BlankCursor
    win.until(lambda: win.size() == was.size())
    assert v.top_bar.geometry().bottom() < v.room.geometry().top() < v.bottom_bar.geometry().top()


def test_ways_out_of_full_screen(win, slow):  # noqa: F811
    v = viewing(win)
    QTest.mouseDClick(v.canvas, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
    assert win.isFullScreen()
    QTest.keyClick(v, Qt.Key.Key_E)                             # the tools need room
    assert not win.isFullScreen() and v.editing
    v.toggle_full()
    assert win.isFullScreen() and not v.editing
    v.leave()
    assert not win.isFullScreen() and win.pages.currentWidget() is not v and v.top_bar.parent() is v
    win.full_screen()
    assert win.isFullScreen() and win.pages.currentWidget() is v
    win.close()
    assert not win.isVisible()


def gif(frames=3) -> bytes:
    out = b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0x80, 0, 0) + b"\xff\x00\x00\x00\xff\x00"
    out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    for n in range(frames):
        out += b"\x21\xf9\x04\x00\x02\x00\x00\x00" + b"\x2c" + struct.pack("<HHHHB", 0, 0, 1, 1, 0)
        out += b"\x02\x02" + (b"\x44" if n % 2 == 0 else b"\x4c") + b"\x01\x00"
    return out + b"\x3b"


def test_an_animation_moves_until_it_is_edited(win):  # noqa: F811
    assert render.moves(gif()) and not render.moves(gif(1)) and not render.moves(b"\xff\xd8\xff")
    (win.pictures / "Ferie" / "vink.gif").write_bytes(gif())
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: len(win.box.loaded_assets()) == 5 and not win.finder.running)
    pos = next(win.box.find(a.id) for a in win.box.loaded_assets()
               if win.client.asset(a.id)["originalFileName"] == "vink.gif")
    win.box.go_to(pos)
    win._open_viewer()
    v, seen = win.viewer, set()
    win.until(lambda: v.canvas.image is not None and (seen.add(v.canvas.image.pixel(0, 0)) or len(seen) > 1) and v.movie)
    v.toggle_editing()
    assert v.movie is None
    now, end = v.canvas.image.pixel(0, 0), time.time() + .1
    while time.time() < end:
        win.until(lambda: True)
        assert v.canvas.image.pixel(0, 0) == now
    v.toggle_editing()


def test_the_video_choices_are_followed(win, monkeypatch):  # noqa: F811
    from core import settings
    from ui.settings_dialog import SettingsDialog
    d = SettingsDialog(win, win.conf)
    d.autoplay.setChecked(False)
    d.loop.setChecked(True)
    for w in (d.autoplay, d.loop, d.keep_zoom):
        assert w.text().count("&") == 1
    conf = {**settings.DEFAULTS, **d.values()}
    was = {k: getattr(prefs, k) for k in ("autoplay", "loop", "second_screen", "keep_zoom", "fit", "area")}
    try:
        prefs.use(conf)
        assert (prefs.autoplay, prefs.loop, prefs.second_screen) == (False, True, False)
    finally:
        for k, value in was.items():
            setattr(prefs, k, value)
    d.deleteLater()


def test_the_volume_is_remembered(win):  # noqa: F811
    from core import settings
    from PySide6.QtMultimedia import QAudioOutput
    v, bar = win.viewer, win.viewer.volume
    out = QAudioOutput(win)
    bar.use(out)
    bar.restore(100, False)
    assert out.volume() == 1.0 and not out.isMuted()
    bar.slider.setValue(40)
    assert 0 < out.volume() < .4                                # by ear, not by the number
    win.until(lambda: settings.load()["volume"] == 40)
    bar.toggle()
    assert out.isMuted() and bar.slider.value() == 0 and bar.button.accessibleName().startswith("Slå på")
    win.until(lambda: settings.load()["muted"])
    bar.toggle()
    assert bar.slider.value() == 40 and not out.isMuted()
    bar.slider.setValue(0)
    assert out.isMuted()
    bar.toggle()                                                # from nothing to something that can be heard
    assert bar.slider.value() == 50
    v.stack.setCurrentWidget(v.video)
    QTest.keyClick(v, Qt.Key.Key_Up)
    QTest.keyClick(v, Qt.Key.Key_Up)
    QTest.keyClick(v, Qt.Key.Key_Down)
    assert bar.level == 55
    QTest.keyClick(v, Qt.Key.Key_M)
    assert bar.muted
    v.stack.setCurrentWidget(v.canvas)
    QTest.keyClick(v, Qt.Key.Key_M)
    assert bar.muted                                            # there is no sound in a picture
    bar.restore(400, False)
    assert bar.level == 100


def test_a_video_has_its_own_buttons(win):  # noqa: F811
    v = viewing(win)
    assert v.volume.isHidden() and not v.b_in.isHidden() and not v.histogram.isHidden() and not v.b_real.isHidden()
    v.asset = v.asset.__class__(**{**v.asset.__dict__, "is_image": False}) if hasattr(v.asset, "__dict__") else v.asset
    v.asset.is_image = False
    v._refresh()
    assert not v.volume.isHidden() and v.b_in.isHidden() and v.histogram.isHidden() and v.b_real.isHidden()
    v.asset.is_image = True


def test_room_for_the_place_in_a_video(win):  # noqa: F811
    from ui.viewer import length
    assert [length(x) for x in (0, 7400, 750_000, 3_723_000)] == ["0:00", "0:07", "12:30", "1:02:03"]
    v = viewing(win)
    v.asset.is_image = False
    v._refresh()
    win.resize(940, 640)
    win.until(lambda: v.seek.width() >= 120)
    assert v.about_title.text() == "Om videoen"
    assert v.bottom_bar.minimumSizeHint().width() <= v.bottom_bar.width() and not v.b_trash.text()
    v.asset.is_image = True
    v._refresh()
    v.b_trash.shorten("")
    win.resize(1500, 800)
    middle = lambda: (v.b_prev.x() + v.b_next.geometry().right()) / 2
    win.until(lambda: abs(middle() - v.bottom_bar.width() / 2) < 40)       # the arrows are in the middle


def test_the_slider_zooms(win):  # noqa: F811
    v = viewing(win)
    win.resize(1500, 800)
    win.until(lambda: not v.zoomer.isHidden())
    assert v.zoomer.value() == 0 and v.canvas.scale == v.canvas.home
    v.zoomer.setValue(100)
    middle = v.canvas.scale
    assert middle == pytest.approx(12 ** .5, rel=.02)
    v.zoomer.setValue(200)
    assert v.canvas.scale == pytest.approx(12)
    v.b_out.click()
    assert 100 < v.zoomer.value() < 200
    v.zoomer.setValue(0)
    assert v.canvas.scale == v.canvas.home and v.canvas.zoomed_to is None
    v.zoomer.setValue(50)
    v.b_next.click()                                            # the next picture is shown whole
    win.until(lambda: v.zoomer.value() == 0)


def test_the_zoom_number_shows_the_size(win):  # noqa: F811
    v = viewing(win)
    win.resize(1500, 800)
    win.until(lambda: not v.zoomer.isHidden() and v.canvas.real > 0)
    assert v.zoom_word.isHidden()                                # at the opened size there is no number to show
    v.zoomer.setValue(100)
    assert not v.zoom_word.isHidden() and v.zoom_word.text() == f"{round(v.canvas.scale / v.canvas.real * 100)} %"
    room = QRect(v.room.mapTo(v, QPoint(0, 0)), v.room.size())
    assert room.contains(v.zoom_word.geometry())                # in the corner of the picture, the way XnView puts it
    v.zoomer.setValue(200)
    assert v.canvas.scale == pytest.approx(12) and v.zoom_word.text() == f"{round(12 / v.canvas.real * 100)} %"
    v.b_out.click()
    assert v.zoom_word.text() == f"{round(v.canvas.scale / v.canvas.real * 100)} %"
    x0 = v.zoom_word.x()
    win.resize(1400, 800)
    win.until(lambda: v.zoom_word.x() < x0)                     # it follows the corner
    v.zoomer.setValue(0)
    assert v.zoom_word.isHidden()


def test_the_counter_says_where_the_picture_is(win):  # noqa: F811
    """«16 av 19»: which picture this is among all the pictures in the view, the way XnView counts them."""
    v = viewing(win)
    assert win.box.view_data.total == 4
    assert not v.pos_word.isHidden() and v.pos_word.text() == "1 av 4"      # the first one opened
    room = QRect(v.room.mapTo(v, QPoint(0, 0)), v.room.size())
    assert room.contains(v.pos_word.geometry()) and v.pos_word.x() == room.left() + EDGE
    v.step(1)
    assert v.pos_word.text() == "2 av 4"
    v.step(2)
    assert v.pos_word.text() == "4 av 4"                                    # on into the next section and to the end
    v.step(-1)
    assert v.pos_word.text() == "3 av 4"
    v.step(-2)
    assert v.pos_word.text() == "1 av 4"                                    # back at the first
    v.step(-1)
    assert v.pos_word.text() == "1 av 4"                                    # and there is nothing before it
    h0 = room.height()
    win.resize(1100, 600)
    win.until(lambda: v.room.height() != h0 and QRect(v.room.mapTo(v, QPoint(0, 0)), v.room.size()).contains(v.pos_word.geometry()))
    room = QRect(v.room.mapTo(v, QPoint(0, 0)), v.room.size())
    assert v.pos_word.y() == room.bottom() - v.pos_word.height() - EDGE     # it follows the corner


def test_the_hundred_percent_button_shows_the_own_pixels(win):  # noqa: F811
    v = viewing(win)
    win.resize(1500, 800)
    win.until(lambda: not v.b_real.isHidden() and v.canvas.real > 0)
    assert v.b_real.isEnabled()
    v.zoomer.setValue(150)
    win.until(lambda: v.canvas.scale > v.canvas.real * 2)
    v.b_real.click()
    assert v.canvas.zoomed_to == pytest.approx(v.canvas.real) and v.canvas.scale == pytest.approx(v.canvas.real)
    v.b_real.click()                                            # again: still the own pixels
    assert v.canvas.scale == pytest.approx(v.canvas.real)


def test_the_wheel_turns_the_page_but_ctrl_wheel_zooms(win):  # noqa: F811
    from PySide6.QtWidgets import QApplication
    v = viewing(win)
    win.resize(1500, 800)
    win.until(lambda: v.info and v.canvas.image is not None)
    at, first = v.canvas.free().center(), v.asset.id
    def turn(keys, dy):
        QApplication.sendEvent(v.canvas, QWheelEvent(at, at, QPoint(), QPoint(0, dy), Qt.MouseButton.NoButton,
                                                     keys, Qt.ScrollPhase.NoScrollPhase, False))
    turn(Qt.KeyboardModifier.ControlModifier, 120)
    assert v.asset.id == first and v.canvas.scale > v.canvas.home      # zoom only with ctrl
    turn(Qt.KeyboardModifier.NoModifier, -120)
    win.until(lambda: v.asset.id != first and v.canvas.image is not None)   # the page turns, also when zoomed
    turn(Qt.KeyboardModifier.ControlModifier, 120)
    assert v.canvas.scale > v.canvas.home


def test_space_turns_the_page_and_shift_space_marks_a_star(win):  # noqa: F811
    v = viewing(win)
    win.resize(1200, 800)
    win.until(lambda: v.info and v.b_star.isEnabled())
    first, stars = v.asset.id, []
    v.star_wanted.connect(stars.append)
    QTest.keyClick(v, Qt.Key.Key_Space)
    win.until(lambda: v.asset.id != first)                         # for a still the space is the next picture
    assert not stars
    QTest.keyClick(v, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)
    assert stars == [v.asset] and "Shift" in v.b_star.toolTip()


def test_the_caption_grows_and_enter_stores_it(win):  # noqa: F811
    v = viewing(win)
    c, stored = v.caption, []
    assert v.about.isAncestorOf(c) and not c.isModified()
    c.editingFinished.connect(lambda: stored.append(c.text()))
    low = c.height()
    QTest.keyClicks(c, "Første linje")
    QTest.keyClick(c, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClicks(c, "og en til")
    asset = v.asset
    QTest.keyClick(c, Qt.Key.Key_Right)
    assert v.asset is asset and c.height() > low and c.isModified()
    QTest.keyClick(c, Qt.Key.Key_Return)
    assert stored == ["Første linje\nog en til"] and not c.isModified()
    c.setModified(True)                                         # refused: the box that says so takes the focus
    c.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
    assert len(stored) == 1 and not c.viewport().acceptDrops()
    QTest.keyClicks(c, "!")
    c.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert len(stored) == 2


def test_a_chosen_picture_stays_where_it_is(win):  # noqa: F811
    open_local(win)
    win.resize(1200, 800)
    box = win.box
    asked = []
    real = box._tiles.get
    box._tiles.get = lambda pm, size, *rest: asked.append((pm.cacheKey(), size.width(), size.height())) or real(pm, size, *rest)
    try:
        a = box.loaded_assets()[0]
        win.until(lambda: win.thumbs.get(a.cache_key) is not None)
        mine = lambda: {x for x in asked if x[0] == win.thumbs.get(a.cache_key).cacheKey()}
        box.viewport().grab()
        plain, asked[:] = mine(), []
        box.selected[a.id] = a
        box.viewport().grab()
        assert mine() == plain and plain                        # the same size with and without the frame
    finally:
        box._tiles.get = real


def test_the_strip_stands_over_the_picture(win, slow):  # noqa: F811
    v = viewing(win)

    def fits():
        film, picture = v.film, v.room
        middle = film.mapTo(v, film.rect().center()).x() - picture.mapTo(v, picture.rect().center()).x()
        return (abs(middle) <= 1 and (film.width() - 4 + film.GAP) % (film.SIZE + film.GAP) == 0
                and v.b_edit.geometry().right() == v.top_bar.width() - 13 and v.b_edit.x() >= film.geometry().right())
    win.until(fits)
    assert v.b_edit.mapTo(v, QPoint(0, 0)).y() < v.about.mapTo(v, QPoint(0, 0)).y()
    v.b_about.click()
    win.until(fits)
    v.b_about.click()
    v.toggle_editing()
    win.until(fits)
    v.toggle_editing()
    win.resize(940, 640)
    win.until(fits)


def test_the_name_of_the_file_is_in_the_title(win):  # noqa: F811
    v = viewing(win)
    name = v.info["originalFileName"]
    assert name and win.windowTitle() == f"{name} – ImmiCasa"
    v.step(1)
    win.until(lambda: v.info and win.windowTitle() == f"{v.info['originalFileName']} – ImmiCasa" != f"{name} – ImmiCasa")
    v.leave()
    win.until(lambda: win.windowTitle() == f"ImmiCasa {__version__}")


def test_typing_in_full_screen(win, slow, monkeypatch):  # noqa: F811
    v = viewing(win)
    v.toggle_full()
    v.full._look.stop()
    middle = QPoint(v.width() // 2, v.height() // 2)
    v.full.look(middle)
    v.full.look(QPoint(v.width() - 4, middle.y()))
    v.caption.setReadOnly(False)
    monkeypatch.setattr(win, "focusWidget", lambda: v.caption)
    v.full.look(middle)
    assert not v.about.isHidden()                               # it stays while someone types there
    monkeypatch.setattr(win, "focusWidget", lambda: v)
    v.full.look(middle + QPoint(9, 9))
    assert v.about.isHidden()
    v.full.look(QPoint(v.width() + 300, 3))                     # the mouse is on the screen beside this one
    assert v.top_bar.isHidden() and v.about.isHidden()
    v.leave_full()


def test_a_large_window_keeps_its_normal_size(win, slow, monkeypatch):  # noqa: F811
    v = viewing(win)
    normal = win.geometry()
    win.showMaximized()
    win.until(lambda: win.isMaximized())
    v.toggle_full()
    v.leave_full()
    assert win.isMaximized() and win.normalGeometry().size() == normal.size()


def test_facts_about_what_is_chosen(win):  # noqa: F811
    open_local(win)
    box, told = win.box, win.count
    first, second = box.loaded_assets()[:2]
    box.selected[first.id] = first
    box._changed()
    name = win.client.asset(first.id)["originalFileName"]
    win.until(lambda: told.title == name)
    assert "kl." in told.beside and told.beside.endswith("B")
    box.selected[second.id] = second
    box._changed()
    win.until(lambda: told.detail.endswith("til sammen"))
    assert told.title == "2 bilder" and set(win.sizes._known) == {first.id, second.id}
    win.hold()
    win.until(lambda: "2 holdt" in told.title)


def test_sizes_come_in_pages_when_many_are_chosen(app, monkeypatch):  # noqa: F811
    from core.api import ImmichError
    from core.library import Asset
    import ui.chosen as chosen
    monkeypatch.setattr(chosen, "CHOSEN_FEW", 3)

    def settle(app, there):
        end = time.time() + 5
        while not there():
            assert time.time() < end, "timed out"
            app.processEvents()
            time.sleep(.002)
    pages, single = [], []

    class Server:
        is_local = False

        def asset(self, i):
            single.append(i)
            if i == "gone":
                raise ImmichError("no", 404)
            return {"exifInfo": {"fileSizeInByte": 5}}

        def search(self, _q, _smart, page, _size, **how):
            pages.append((page, how["takenAfter"][:10], how["takenBefore"][:10]))
            return {"items": [{"id": f"{page}-{n}", "exifInfo": {"fileSizeInByte": 100}} for n in range(4)],
                    "nextPage": str(page + 1) if page < 3 else None}
    make = lambda i, day="2026-05-10": Asset(i, day + "T10:00:00")
    s = chosen.Sizes()
    s.set_client(Server())
    s.want([make(f"{p}-{n}") for p in (1, 2) for n in range(4)])
    settle(app, lambda: s.total() == (800, 0, 0))
    assert pages == [(1, "2025-12-30", "2027-01-02"), (2, "2025-12-30", "2027-01-02")] and not single
    s.want([make("3-0"), make("a")])                            # few: one by one
    settle(app, lambda: s.total() == (10, 0, 0))
    s.want([make(f"lost{n}") for n in range(5)])                # they are nowhere
    settle(app, lambda: s.total() == (0, 0, 5))
    assert [p[0] for p in pages] == [1, 2, 3]
    s.want([make("gone"), make("a"), make("b")])                # one that is gone does not take the others with it
    settle(app, lambda: not s._busy)
    assert s.total() == (10, 0, 1)
    pages.clear()
    s.want([make(f"new{n}") for n in range(4)])                 # uploaded since that year was gone through
    settle(app, lambda: s.total()[2] == 4)
    assert not pages
    s.forget()
    s.want([make("1-1"), *(make(f"new{n}") for n in range(4))])
    settle(app, lambda: s.total()[2] == 4)
    assert [p[0] for p in pages] == [1, 2, 3]
    pages.clear()
    single.clear()
    s.set_client(Server())
    s.want([make("1-0"), make("1-1"), make("1-2"), make("1-3"), make("old", "2005-01-01")])
    settle(app, lambda: s.total() == (405, 0, 0))
    assert len(pages) == 1 and single == ["old"]                # not all the years in between


def test_the_tools_on_the_left_and_the_facts_on_the_right(win):  # noqa: F811
    v = viewing(win)
    assert v.side.isHidden() and v.stack.geometry() == v.rect()
    v.toggle_editing()
    win.until(lambda: v.side.height() == v.about.height() > 200)
    assert v.side.x() == EDGE and v.side.y() == v.about.y() and v.about.geometry().right() >= v.width() - 2 - EDGE
    assert v.side.geometry().right() < v.canvas.target().left() and v.canvas.target().right() < v.about.x()
    assert v.about.geometry().bottom() >= v.height() - 2 - EDGE        # and the facts have all the rest
    win.resize(1200, 860)
    v._open_tab(2)
    win.resize(1200, 600)
    win.until(lambda: v.about.geometry().bottom() < v.height() and v.side.height() >= 200 and v.side.geometry().bottom() < v.height())
    v.b_about.click()
    assert v.about.isHidden() and not v.side.isHidden()
    v.b_about.click()
    v.toggle_editing()
    assert v.side.isHidden() and not v.about.isHidden()


def test_the_facts_give_way_to_the_tools_in_a_narrow_window(win):  # noqa: F811
    v = viewing(win)
    win.resize(960, 640)
    v.toggle_editing()
    assert v.about.isHidden() and not v.b_about.isChecked()
    v.toggle_editing()
    assert not v.about.isHidden() and v.b_about.isChecked()
    v.toggle_editing()
    v.b_about.click()                                           # asked for: both, and everything in the bar has room
    win.until(lambda: not v.about.isHidden() and v.bottom_bar.geometry().right() < v.about.x())
    win.until(lambda: win.width() == 960 and v.bottom_bar.width() >= v.bottom_bar.minimumSizeHint().width())
    v.toggle_editing()
    assert not v.about.isHidden()


def test_the_tools_stay_at_the_top_without_the_facts(win):  # noqa: F811
    v = viewing(win)
    v.toggle_editing()
    top = v.top_bar.geometry().bottom() + 1 + EDGE
    win.until(lambda: v.side.y() == top)
    v.b_about.click()
    win.until(lambda: v.about.isHidden() and v.side.y() == top)
    v.b_about.click()
    win.until(lambda: v.about.geometry().bottom() >= v.height() - 2 - EDGE and v.side.y() == top)
    v.toggle_editing()
    v.toggle_full()
    v.leave_full()
    v.toggle_editing()
    win.until(lambda: v.side.y() == top and v.about.geometry().bottom() >= v.height() - 2 - EDGE and v.about.y() == top)


def test_the_sizes_are_not_asked_for_while_a_picture_is_shown(win, monkeypatch):  # noqa: F811
    v = viewing(win)
    asked = []
    monkeypatch.setattr(win.sizes, "want", lambda items: asked.append([a.id for a in items]))
    v.step(1)
    win.until(lambda: v.info and v.info["id"] == v.asset.id)
    assert not asked
    v.leave()
    assert asked and asked[-1] == [a.id for a in win.strip.items]


def test_from_many_to_one(app):  # noqa: F811
    from core.library import Asset
    from ui.chosen import Chosen, Sizes
    row, sizes = Chosen(), Sizes()
    row.isVisible = lambda: True
    many = [Asset(str(n), "2026-05-10T10:00:00") for n in range(3)]
    row.show_chosen(many, 0, sizes)
    assert row.title == "3 bilder"
    row.show_chosen(many[:1], 0, sizes)
    assert (row.title, row.detail) == ("1 bilde", "")           # not the three, until it is known
    row.show_text("a.jpg", "x")
    row.show_chosen(many[1:2], 0, sizes)
    assert row.title == "a.jpg"                                 # from one to another it does not flicker


def test_an_old_place_in_another_view(win):  # noqa: F811
    v = viewing(win)
    assert win.box.step((99, 0), 0) is None and win.box.step((99, 3), -2) is None
    v.pos = (99, 0)
    v._fill_film()


def test_an_edited_picture_is_measured_again(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win.box, "isVisible", lambda: True)
    open_local(win)
    asset = win.box.loaded_assets()[0]
    win.box.selected.clear()
    win.box.selected[asset.id] = asset
    win.box._changed()
    win.until(lambda: win.sizes.facts())
    old = win.sizes.facts()
    win._picture_changed(asset)
    win.until(lambda: win.sizes.facts() and win.sizes.facts() is not old)


def test_the_buttons_in_full_screen_can_be_reached_with_the_keyboard(win, slow):  # noqa: F811
    v = viewing(win)
    v.toggle_full()
    v.full._look.stop()                             # the test holds the mouse
    win.until(lambda: v.bottom_bar.isHidden())
    v.setFocus()
    v.focusNextPrevChild(True)
    assert not v.bottom_bar.isHidden() and v.bottom_bar.isAncestorOf(win.focusWidget())
    v.leave_full()


def test_the_memories_over_this_day(win, monkeypatch):  # noqa: F811
    today, played = date.today(), []
    at = lambda year, k: win.pictures / "Minner" / f"IMG_{year}{today:%m%d}_1{k}0000.jpg"
    for back in range(12):
        for k in range(2):
            picture(at(today.year - back, k))
    win._library().set_modes({str(win.pictures): "always"})
    win.open_source("local")
    win.until(lambda: win.catalog.total() == 28 and not win.finder.running and win.box.view_data)
    monkeypatch.setattr(win, "_play_from", played.append)
    box, bar = win.box, win.box.verticalScrollBar()
    assert box.memories.isHidden() and box._tops[0] == box.pads[0]
    win.tree.setCurrentItem(next(i for _p, i in win.tree._all(win.tree.invisibleRootItem()) if i.data(0, window_module.ROLE) == ("today",)))
    win.until(lambda: not win._on_way and box.memories.cards)
    cards = box.memories.cards
    assert [c.text() for c in cards[:2]] == ["1 år siden", "2 år siden"] and len(cards) == 11       # not this year
    assert box._tops[0] >= box.pads[0] + cards[0].height() and not box.memories.isHidden()
    cards[2].click()
    assert played == [(3, 0)]
    # They scroll with the pictures, and the size of the pictures does not move them
    win.box.set_cell(300)
    assert bar.value() == 0
    y = box.memories.y()
    bar.setValue(120)
    assert box.memories.y() == y - 120
    spot = box.place()
    bar.setValue(bar.maximum())
    box.return_to(spot)
    assert bar.value() == 0                     # the cards are what was looked at
    # More to the right than there is room for
    row = box.memories
    assert not row._right.isHidden() and row._left.isHidden()
    for _ in range(12):
        row._turn(1)
    assert row._right.isHidden() and not row._left.isHidden()
    last = cards[-1]
    assert last.mapTo(row, last.rect().bottomRight()).x() <= row.width() and row._row.widget().width() == 11 * CARD[0] + 10 * CARD_GAP
    # The keyboard: up to the first row brings the cards back, and so does a card that gets it
    bar.setValue(bar.maximum())
    box.go_to((0, 0))
    assert bar.value() == 0
    bar.setValue(400)
    last.reached.emit()
    assert bar.value() == 0
    # One picture less: the row stays where it was
    was = row._row.horizontalScrollBar().value()
    box.remove_assets({cards[-1].section.assets[0].id})
    cards = box.memories.cards
    assert was > 0 and row._row.horizontalScrollBar().value() == was and len(cards) == 11
    # A year whose pictures are gone has no card
    box.remove_assets({a.id for a in cards[0].section.assets})
    assert [c.text() for c in box.memories.cards[:2]] == ["2 år siden", "3 år siden"]
    win._open_all()
    win.until(lambda: box.memories.isHidden())
    assert box._tops[0] == box.pads[0]


def test_nothing_in_the_bar_below_a_video_is_on_top_of_something_else(win, monkeypatch):  # noqa: F811
    v = viewing(win)
    v.asset.is_image = False
    monkeypatch.setattr(type(v), "live", property(lambda _s: True))
    v._refresh()
    v.clock.setText("1:02:03 / 1:12:08")
    bar = v.bottom_bar
    sizes = []
    for width in range(700, 1300, 20):
        win.resize(width + win.width() - bar.width(), 800)
        app_events()
        room, least = bar.width(), max(bar.layout().minimumSize().width(), 0)
        ends = [bar.layout().itemAt(n).widget() for n in (0, bar.layout().count() - 1)]
        sizes.append((room, least, [(e.width(), e.layout().minimumSize().width()) for e in ends]))
    v.asset.is_image = True
    assert all(least <= room and all(has >= needs for has, needs in ends) for room, least, ends in sizes), sizes


def test_the_panel_melts_what_lies_below_its_edge(app):  # noqa: F811
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
    from ui.viewer import Block, Fade
    area = Block()
    area.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    inner = QWidget()
    rows = QVBoxLayout(inner)
    for _ in range(40):
        rows.addWidget(QLabel("rad"))
    area.setWidget(inner)
    area.resize(240, 220)
    area.show()
    app_events()
    bar = area.verticalScrollBar()
    assert bar.maximum() > 0 and area._fade.isVisible()                  # there is more below the edge
    assert area._fade.geometry().y() == area.viewport().height() - Fade.VEIL
    bar.setValue(bar.maximum())
    app_events()
    assert not area._fade.isVisible()                                    # at the end, nothing more lies below
    area.resize(240, 4000)
    app_events()
    assert bar.maximum() == 0 and not area._fade.isVisible()             # when it all fits, no veil


def test_the_timeline_gives_every_far_apart_bar_a_word(app):  # noqa: F811
    """Bars that stand alone get a word beside them; a crowded timeline keeps to the years."""
    from PySide6.QtGui import QImage
    from core.library import MONTHS, Section, month_short, month_title
    from ui.theme import theme
    from ui.timeline import LABEL, PAD, Timeline

    assert month_short("2025-06") == MONTHS[5].capitalize()[:3]

    def words_per_bar(sections, current):
        tl = Timeline()
        tl.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        tl.resize(84, 700)
        tl.show_sections(sections)
        tl.set_current(current)
        img = QImage(84, 700, QImage.Format.Format_RGB32)
        tl.render(img)
        bg = theme().canvas
        step = (700 - 2 * PAD) / len(sections)
        out = []
        for i in range(len(sections)):
            y = int(PAD + (i + 0.5) * step)
            ink = sum(1 for yy in range(max(0, y - 8), min(700, y + 9)) for xx in range(LABEL - 8)
                      if abs(img.pixelColor(xx, yy).red() - bg.red())
                      + abs(img.pixelColor(xx, yy).green() - bg.green())
                      + abs(img.pixelColor(xx, yy).blue() - bg.blue()) > 60)
            out.append(ink)
        return out

    def month(m, y):
        bucket = f"{y}-{m:02}"
        return Section(month_title(bucket), 3, bucket)

    sparse = [month(8, 2025), month(6, 2025), month(10, 2024)]
    assert all(ink > 15 for ink in words_per_bar(sparse, sparse[1]))     # a word beside all three bars

    dense = [month(m, y) for y in (2025, 2024, 2023, 2022) for m in range(12, 0, -1)]
    labelled = sum(ink > 15 for ink in words_per_bar(dense, dense[5]))
    assert 0 < labelled < len(dense) // 2                               # crowded: only the years get a word


def app_events():
    from PySide6.QtWidgets import QApplication
    for _ in range(3):
        QApplication.processEvents()
