"""A film of one person. The files are drawn here, and the film is really written, only small and short."""

import os
import sys
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

sys.path.insert(0, str(Path(__file__).parent))

import ui.facefilm as film_module
from core import config
from core.facefilm import laid, seen, spread
from core.library import Asset
from ui.tasks import Tasks
from test_ui import app  # noqa: F401 (a fixture)
from test_ui_faces import answer, lib, names, turn_on  # noqa: F401 (a fixture)
from test_ui_local import win  # noqa: F401 (a fixture)
from ui.facefilm import FaceFilmDialog, Look, Still, drawn, write


def test_the_pictures_are_spread_over_the_years():
    times = [f"2010-01-{d:02}T12:00:00" for d in range(1, 29)] + ["2015-06-01T12:00:00", "2020-06-01T12:00:00"]
    some = spread(times, 5)
    assert some[0] == 0 and some[-1] == 29 and len(set(some)) == 5 and some == sorted(some)
    assert 28 in some                                           # the only one from the middle
    assert spread(times, 30) == list(range(30)) and spread(times, 100) == list(range(30))
    assert spread([], 5) == [] and spread(["x"] * 9, 3) == [0, 4, 8] and spread(times, 1) == [0]
    old = [f"19{y}-01-01T00:00:00" for y in (30, 31, 32, 33, 34, 60)]
    assert spread(old, 3) == [0, 4, 5]
    for most in range(2, 30):
        assert len(set(spread(times, most))) == most


def test_the_face_lies_in_the_same_place_in_all_of_them():
    for face, picture in (((.1, .1, .3, .4), (4000, 3000)), ((.6, .5, .7, .6), (800, 1200))):
        x, y, w, h = laid(face, picture, (1920, 1080), .4)
        assert (x + (face[0] + face[2]) / 2 * w, y + (face[1] + face[3]) / 2 * h) == pytest.approx((960, 1080 * config.FACEFILM_HEIGHT))
        assert max((face[2] - face[0]) * w, (face[3] - face[1]) * h) == pytest.approx(.4 * 1080)
        assert w / h == pytest.approx(picture[0] / picture[1])


def test_one_stands_still_and_then_glides_into_the_next():
    assert seen(0, 1, 3) == (0, 0) and seen(.4, 1, 3) == (0, 0)
    assert seen(.75, 1, 3) == (0, pytest.approx(.5)) and seen(1, 1, 3)[0] == 1
    assert seen(2.9, 1, 3) == (2, 0) == seen(99, 1, 3)          # nothing comes after the last one


def picture(colour, w=300, h=200):
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    p = QPainter(image)
    p.fillRect(w // 5, h // 5, w // 5, h // 4, Qt.GlobalColor.white)       # the face
    p.end()
    return image


FACE = (.2, .2, .4, .45)


def test_what_the_picture_does_not_reach_is_filled(app):  # noqa: F811
    out = drawn(picture("#a03030"), FACE, Look(size=.2), (320, 180))
    assert out.pixelColor(160, round(180 * config.FACEFILM_HEIGHT)).lightness() > 240      # the face, in its place
    assert out.pixelColor(2, 90).red() > 20 and out.pixelColor(317, 177).red() > 20        # not black
    assert drawn(picture("#a03030"), FACE, Look(), (320, 180), "Mai 2024") != drawn(picture("#a03030"), FACE, Look(), (320, 180))


_tasks = None


def in_thread(work):
    """As in the app: the film is written by a thread that lives on. One that ends right after a film may never get to its end:
    now and then what Windows and Qt clean up after it stands still, and everything with it."""
    global _tasks
    from PySide6.QtCore import QCoreApplication
    _tasks = _tasks or Tasks()
    got = []
    _tasks.run(work, got.append, got.append, quiet=True)
    until = time.monotonic() + 30
    while not got and time.monotonic() < until:
        QCoreApplication.processEvents()
        time.sleep(.005)
    assert got
    return got[0]


def test_a_film_is_written_and_a_stopped_one_leaves_nothing(app, tmp_path):  # noqa: F811
    from ui import film
    frames = [picture(c, 320, 180) for c in ("#c02020", "#20c020")]
    path = tmp_path / "Åse.mp4"
    assert in_thread(lambda: write(path, (320, 180), 40, lambda n: frames[n // 20])) == path
    assert path.stat().st_size > 1000 and os.listdir(tmp_path) == ["Åse.mp4"]
    (first_at, first), (_at, second) = in_thread(lambda: film.pictures_at(str(path), lambda _length: [200, 1100]))
    assert first.size().toTuple() == (320, 180) and first.pixelColor(300, 170).red() > 120 and second.pixelColor(300, 170).green() > 120
    before, stop = path.read_bytes(), threading.Event()

    def frame(n):
        if n == 10:
            stop.set()
        return frames[0]
    assert in_thread(lambda: write(path, (320, 180), 400, frame, stop)) is None
    assert path.read_bytes() == before and os.listdir(tmp_path) == ["Åse.mp4"]
    real = os.replace

    def held(a, b):
        if Path(b) == path:
            raise PermissionError(13, "open in a player")
        real(a, b)
    film_module.os.replace = held
    try:
        other = in_thread(lambda: write(path, (320, 180), 10, lambda _n: frames[0]))
    finally:
        film_module.os.replace = real
    assert other.name == "Åse (2).mp4" and other.exists() and path.read_bytes() == before
    lost = in_thread(lambda: write(tmp_path / "borte" / "x.mp4", (320, 180), 10, lambda _n: frames[0]))
    assert isinstance(lost, OSError)


def test_a_broken_picture_takes_the_half_film_away(app, tmp_path):  # noqa: F811
    def frame(n):
        if n == 5:
            raise ValueError("odd")
        return picture("#c02020", 320, 180)
    assert isinstance(in_thread(lambda: write(tmp_path / "a.mp4", (320, 180), 40, frame)), ValueError)
    assert os.listdir(tmp_path) == []


def test_the_window_plays_what_has_come(lib, monkeypatch, tmp_path):  # noqa: F811
    turn_on(lib)
    ident = lib.people.people[0]["id"]
    answer(monkeypatch, sys.modules["ui.window"], None, "Ane")
    lib._name_person(ident, "")
    lib.until(lambda: "Ane" in names(lib))
    assert lib.b_film.isHidden()
    lib.tree.setCurrentItem(lib._item_for(lib.tree.invisibleRootItem(), ("person", ident)))
    lib.until(lambda: len(lib.box.loaded_assets()) == 4)
    assert not lib.b_film.isHidden()
    made, name = [], next(p["name"] for p in lib.viewer.people if p["id"] == ident)
    monkeypatch.setattr(lib, "make_face_film", lambda *who: made.append(who))
    lib.b_film.click()
    lib.tree.setCurrentItem(lib.tree.topLevelItem(0))
    lib.until(lambda: len(lib.box.loaded_assets()) > 4)
    assert lib.b_film.isHidden()
    lib._open_person(ident, "Ane")                              # from the page with the faces
    lib.until(lambda: len(lib.box.loaded_assets()) == 4 and not lib.b_film.isHidden())
    lib.b_film.click()
    assert made == [(ident, "Ane")] * 2 and name == "Ane"
    monkeypatch.setattr(config, "FACEFILM_LEAST", 5)
    d = FaceFilmDialog(lib, lib.client, lib.tasks, ident, "Ane")
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    lib.until(lambda: d.b_save.isEnabled())
    assert [s.asset.taken for s in d.stills] == sorted(s.asset.taken for s in d.stills) and len(d.stills) == 4
    assert d.screen_.playing and "0:04" in d.facts.text()
    assert "1,0" in d.pace.text() and d.stills[0].asset.taken[:4] in d.stills[0].month
    d.b_play.click()
    assert not d.screen_.playing
    d.each.setValue(20)
    d.newest.setChecked(True)
    assert "0:08" in d.facts.text() and d.screen_.stills[0] is d.stills[-1]
    d.grab()
    look = d.look
    path = tmp_path / "ane.mp4"
    small = Look(sheet=(320, 180), each=.3, newest=look.newest)
    assert in_thread(lambda: film_module.made(lib.client, d.stills, small, path)) == (path, 0)
    assert path.exists()
    d.reject()
    d.deleteLater()


def test_a_face_that_is_too_small_is_left_out(lib, monkeypatch):  # noqa: F811
    turn_on(lib)
    ident = lib.people.people[0]["id"]
    monkeypatch.setattr(config, "FACEFILM_LEAST", 100_000)
    d = FaceFilmDialog(lib, lib.client, lib.tasks, ident, "")
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    lib.until(lambda: "4 bilder er ikke med" in d.facts.text())
    assert not d.b_save.isEnabled() and "stort nok" in d.screen_.message
    d.reject()
    d.deleteLater()


def test_the_same_still_stays_when_the_speed_is_another(app):  # noqa: F811
    s = film_module.Screen()
    stills = [Still(Asset(str(n), f"202{n}-01-01T00:00:00"), FACE, picture("#335577")) for n in range(4)]
    s.show_these(stills, Look(each=1))
    s.t = 2.2
    s.show_these(stills, Look(each=3))
    assert seen(s.t, 3, 4)[0] == 2
    s.show_these(stills, Look(each=3, newest=True))
    assert s.stills[seen(s.t, 3, 4)[0]] is stills[2]
    s.show_these(stills[:3], Look(each=1))
    s.t = 1.6
    s.show_these(stills, Look(each=1))                          # more have come: it goes on from where it was
    assert s.t == pytest.approx(1.6)


def test_nothing_is_fetched_when_the_window_is_closed(lib, monkeypatch):  # noqa: F811
    turn_on(lib)
    ident, asked = lib.people.people[0]["id"], []
    waiting = []
    tasks = type("Tasks", (), {"run": lambda _s, fn, done=None, failed=None, quiet=False: waiting.append((fn, done, failed))})()
    monkeypatch.setattr(config, "FACEFILM_LEAST", 5)
    d = FaceFilmDialog(lib, lib.client, tasks, ident, "")
    fn, done, _failed = waiting.pop()
    done(fn())
    assert len(waiting) == 4
    (fn, done, failed), *rest = waiting
    failed(OSError("slow"))                                     # not for good
    assert d._known == {} and d._left == 3
    monkeypatch.setattr(film_module, "face_in", lambda *a: asked.append(a))
    d.reject()
    d.deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    for fn, done, _f in rest:
        done(fn())
    assert not asked
