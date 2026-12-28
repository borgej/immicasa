"""Videos: the small picture and the length of old kinds of files, and sliders that go to where they are clicked."""

import struct
import threading
import time

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QStyleFactory

from core import metadata
from core.catalog import Catalog
from test_local import mp4, write
from test_ui import app, wait  # noqa: F401
from test_ui_local import win  # noqa: F401
from test_viewing import viewing
from ui import film, shell
from ui.theme import Slider, stylesheet


def avi(frames=60, rate=15, side=(160, 120), image=None) -> bytes:
    """What an old digital camera makes: a JPEG for every picture. Windows has no small picture of these."""
    if image is None:
        image = QImage(*side, QImage.Format.Format_RGB32)
        image.fill(QColor("#c02020"))
    side = image.width(), image.height()
    jpeg = shell.packed(image, "JPG")
    jpeg += b"\0" * (len(jpeg) % 2)
    box = lambda kind, body: kind + struct.pack("<I", len(body)) + body
    group = lambda kind, body: box(b"LIST", kind + body)
    main = struct.pack("<14I", 1000000 // rate, 0, 0, 0x10, frames, 0, 1, 0, *side, 0, 0, 0, 0)
    stream = b"vidsMJPG" + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, 1, rate, 0, frames, 0, 0xFFFFFFFF, 0, 0, 0, *side)
    form = struct.pack("<IiiHH4sIiiII", 40, *side, 1, 24, b"MJPG", side[0] * side[1] * 3, 0, 0, 0, 0)
    head = group(b"hdrl", box(b"avih", main) + group(b"strl", box(b"strh", stream) + box(b"strf", form)))
    index = b"".join(b"00dc" + struct.pack("<III", 0x10, 4 + n * (len(jpeg) + 8), len(jpeg)) for n in range(frames))
    return box(b"RIFF", b"AVI " + head + group(b"movi", box(b"00dc", jpeg) * frames) + box(b"idx1", index))


def aside(win_or_app, work):
    """On another thread, as in the app, while the window goes on."""
    from PySide6.QtWidgets import QApplication
    got = []
    t = threading.Thread(target=lambda: got.append(work()), daemon=True)
    t.start()
    while t.is_alive():
        QApplication.processEvents()
        t.join(.005)
    return got[0]


def test_an_old_video_says_how_long_it_is(tmp_path):
    f = metadata.read(tmp_path.joinpath(write(tmp_path / "a.avi", avi())))
    assert (f.width, f.height, f.duration) == (160, 120, 4000)
    apple = struct.pack(">I4s", 20, b"pnot") + bytes(12) + mp4()          # QuickTime with a small picture first
    assert metadata.read(tmp_path.joinpath(write(tmp_path / "b.mov", apple))).duration == 5000
    broken = metadata.read(tmp_path.joinpath(write(tmp_path / "c.avi", avi()[:80])))
    assert not broken.duration


def test_the_player_draws_what_windows_cannot(app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(shell, "picture", lambda *_a: QImage())
    path = write(tmp_path / "a.avi", avi())
    small = QImage.fromData(aside(app, lambda: shell.draw(path, "thumbnail")))
    assert small.width() == 160 and small.pixelColor(80, 60).red() > 150
    tmp_path.joinpath("a.avi").rename(tmp_path / "b.avi")                 # nobody has it open any more
    bad = write(tmp_path / "bad.avi", b"RIFF" + bytes(500))
    assert aside(app, lambda: shell.draw(bad, "thumbnail")) == b""
    assert aside(app, lambda: film.first_picture(write(tmp_path / "x.mp4", mp4()))).isNull()


def test_nobody_waits_for_a_video_when_the_app_closes(app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(film.config, "FILM_DRAW_MS", 20000)
    monkeypatch.setattr(film.config, "FILM_OPEN_MS", 20000)
    data = bytearray(avi())
    at = data.index(b"movi")
    data[at + 4:] = bytes(len(data) - at - 4)                              # it opens, but there are no pictures
    paths = [write(tmp_path / f"{n}.avi", bytes(data)) for n in range(4)]
    done = []

    def work(p):
        try:
            done.append(film.first_picture(p).isNull())
        except OSError:
            done.append("stopped")
    threads = [threading.Thread(target=work, args=(p,), daemon=True) for p in paths]
    for t in threads:
        t.start()
    wait(150)
    film.stop()
    begun = time.monotonic()
    while len(done) < 4 and time.monotonic() - begun < 5:
        wait(10)
    assert len(done) == 4 and time.monotonic() - begun < 2
    good = write(tmp_path / "good.avi", avi())
    assert not aside(app, lambda: film.first_picture(good)).isNull()       # another window goes on


def test_a_folder_searched_once_is_searched_again_for_old_videos(tmp_path):
    path = write(tmp_path / "in" / "deep" / "a.avi", avi())
    c = Catalog(tmp_path / "x.db", shell.draw, shell.recycle)
    c.store([(c.describe(path, 5, 6.0)[0] | {"duration": None}, [])])
    with c.write() as db:
        db.executemany("INSERT INTO folders VALUES (?, 'once', 1)", [(str(tmp_path / "in"),), (str(tmp_path / "other"),)])
    c.close()
    c = Catalog(tmp_path / "x.db", shell.draw, shell.recycle)
    assert c.to_search() == [str(tmp_path / "in")]
    c.close()


def test_videos_from_before_are_read_once_more(tmp_path):
    path, other = write(tmp_path / "a.avi", avi()), write(tmp_path / "b.avi", b"nothing to know")
    c = Catalog(tmp_path / "x.db", shell.draw, shell.recycle)
    rows = [c.describe(p, 5, 6.0) for p in (path, other)]
    assert [r[0]["duration"] for r in rows] == [4000, 0]
    rows[0][0]["duration"] = None                                          # as 0.10.1 stored it
    c.store(rows)
    c.close()
    c = Catalog(tmp_path / "x.db", shell.draw, shell.recycle)
    assert {p[-5:]: k[2] for p, k in c.known(str(tmp_path)).items()} == {"a.avi": False, "b.avi": True}
    c.close()


@pytest.mark.parametrize("where", (.1, .5, .9))
def test_a_slider_goes_to_where_it_is_clicked(app, where):  # noqa: F811
    s = Slider(Qt.Orientation.Horizontal, maximum=1000)
    s.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    fusion = QStyleFactory.create("Fusion")                                # as in main.py; Windows' own moves the handle by itself
    fusion.setParent(app)                                                  # Qt remembers it after the slider is gone
    s.setStyle(fusion)
    s.setStyleSheet(stylesheet())
    s.resize(400, 24)
    s.show()
    s.setValue(500)
    QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(204, 12))    # on the handle itself: it stays
    assert s.value() == 500 and not s.isSliderDown()
    s.setValue(0)
    told = []
    s.actionTriggered.connect(lambda _n: told.append(s.sliderPosition()))
    x = round(400 * where)
    QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(x, 12))
    assert abs(s.value() - 1000 * where) < 25 and told and s.isSliderDown()
    QTest.mouseMove(s, QPoint(200, 12))                                    # and on from there, without letting go
    assert abs(s.value() - 500) < 25
    QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(200, 12))
    for y in (0, 1, s.height() - 1):                                       # a little above or below the line
        QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        assert abs(s.value() - 1000 * where) < 25
        QTest.mouseMove(s, QPoint(300, y))
        assert abs(s.value() - 750) < 25
        QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(300, y))
        assert not s.isSliderDown()
    s.setMaximum(0)                                                        # a video that is not open yet
    QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(x, 12))
    assert not s.isSliderDown()
    s.close()


def test_a_click_on_the_time_line_moves_the_video(win):  # noqa: F811
    v = viewing(win)

    class Player:
        at = []
        setPosition = at.append
    v.player, real = Player(), v.player
    try:
        v.seek.setMaximum(60000)
        v.seek.setVisible(True)
        wait(20)
        QTest.mouseClick(v.seek, Qt.MouseButton.LeftButton, pos=QPoint(v.seek.width() // 2, v.seek.height() // 2))
        assert abs(Player.at[-1] - 30000) < 2000
        n, now = len(Player.at), Player.at[-1]
        v.seek.setValue(40000)                                             # the video itself moves on
        assert len(Player.at) == n
        v.seek.setValue(now)
        QTest.keyClick(v.seek, Qt.Key.Key_Right)
        assert Player.at[-1] == now + 5000
    finally:
        v.player = real


def test_a_click_on_the_video_pauses_it(win, monkeypatch):  # noqa: F811
    from PySide6.QtMultimedia import QMediaPlayer
    v, left = viewing(win), Qt.MouseButton.LeftButton
    states = QMediaPlayer.PlaybackState

    class Player:
        state, done = states.PlayingState, []
        position = lambda self: 500
        playbackState = lambda self: self.state

        def play(self):
            self.state = states.PlayingState
            self.done.append("play")

        def pause(self):
            self.state = states.PausedState
            self.done.append("pause")
    full = []
    monkeypatch.setattr(v, "toggle_full", lambda: full.append(1))
    real, v.player = v.player, Player()
    done = Player.done
    try:
        v.stack.setCurrentWidget(v.video)
        wait(20)
        QTest.mouseClick(v.video, left, pos=QPoint(60, 60))
        assert done == ["pause"]
        QTest.mouseClick(v.video, left, pos=QPoint(200, 90))
        assert done == ["pause", "play"]
        QTest.mouseClick(v.video, Qt.MouseButton.RightButton, pos=QPoint(60, 60))       # the menu
        assert len(done) == 2
        QTest.mousePress(v.video, left, pos=QPoint(60, 60))                             # there and back again is a drag all the same
        QTest.mouseMove(v.video, QPoint(120, 60))
        QTest.mouseMove(v.video, QPoint(60, 60))
        QTest.mouseRelease(v.video, left, pos=QPoint(60, 60))
        assert len(done) == 2 and not full
        QTest.mouseRelease(v.video, left, pos=QPoint(60, 60))                           # it was pressed somewhere else
        assert len(done) == 2
        v._clicked = None
        QTest.mouseDClick(v.video, left, pos=QPoint(300, 120))
        assert full == [1] and v.player.state == states.PlayingState and len(done) in (2, 4)      # as it was before
    finally:
        v.player = real
        v.stack.setCurrentWidget(v.canvas)


def test_a_click_sets_the_volume(win):  # noqa: F811
    v = viewing(win)
    v.volume.setVisible(True)
    wait(20)
    s = v.volume.slider
    QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(s.width() // 2, s.height() // 2))
    assert 40 <= v.volume.level <= 60


def test_pictures_from_places_in_a_video(app, tmp_path):  # noqa: F811
    good, sound = write(tmp_path / "g.avi", avi(frames=150)), write(tmp_path / "x.mp4", mp4())
    asked = []
    found = aside(app, lambda: film.pictures_at(good, lambda length: asked.append(length) or [1000, 5000, 9000]))
    assert asked == [10000] and [ms for ms, _i in found] == [1000, 5000, 9000] and found[2][1].pixelColor(80, 60).red() > 150
    beyond = aside(app, lambda: film.pictures_at(good, lambda _l: [600_000]))
    assert [ms for ms, _i in beyond] == [0]                 # nothing there: the first one is what there is

    def other():
        try:
            return film.pictures_at(sound, lambda _l: [0]) or []
        except OSError:
            return "later"
    assert aside(app, other) in ([], "later")
