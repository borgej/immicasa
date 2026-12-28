"""The small picture in the corner when zoomed in, and points shown as squares."""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))

from test_ui import app  # noqa: F401 (a fixture)
from core.edits import Edits  # noqa: E402
from test_screen import away, drawn, film, scene, screen  # noqa: F401
from test_ui_local import win  # noqa: F401 (a fixture)
from ui import prefs
from ui.viewer import Canvas


def canvas(image=None, w=800, h=600) -> Canvas:
    c = Canvas()
    c.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    c.resize(w, h)
    c.show()
    if image is None:
        image = QImage(400, 300, QImage.Format.Format_RGB32)
        image.fill(QColor("#336699"))
    c.whole = image.width(), image.height()
    c.set_image(image)
    return c


def test_it_is_there_only_when_something_is_hidden(app):  # noqa: F811
    c = canvas()
    assert c.overview.isHidden()
    c.zoom(4)
    o = c.overview
    assert not o.isHidden() and c.rect().contains(o.geometry()) and o.x() < 100 and o.geometry().bottom() > 500
    part = o.seen()
    assert (part.width(), part.height(), part.center().x()) == pytest.approx((.25, .25, .5))
    c.zoom(0)
    assert o.isHidden()
    c.zoom(4)
    c.set_image(None)
    assert o.isHidden()
    small = canvas(w=300, h=200)
    small.zoom(4)
    assert small.overview.isHidden()


def test_it_makes_way(app):  # noqa: F811
    c = canvas()
    c.zoom(4)
    for tool in ("drawing", "pointing"):
        setattr(c, tool, True)
        c.overview.follow()
        assert c.overview.isHidden()
        setattr(c, tool, False)
        c.overview.follow()
        assert not c.overview.isHidden()
    low = c.overview.geometry().bottom()
    c.dark = True                                               # full screen, with a bar below
    c.overview.follow()
    assert c.overview.geometry().bottom() < low - 60
    c.set_before(c.image)
    assert c.overview.isHidden() or c.free().toRect().contains(c.overview.geometry())
    frames = []
    c.drawing = c.dark = False
    c.set_before(None)
    c.zoom_to = frames.append
    QTest.mousePress(c.overview, Qt.MouseButton.MiddleButton, pos=QPoint(5, 5))
    assert c._area is not None                                  # the frame to zoom to can begin there


def test_a_panorama_keeps_its_shape(app):  # noqa: F811
    image = QImage(4000, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    c = canvas(image)
    c.zoom(4)
    o = c.overview
    r = o._inside()
    assert r.width() / r.height() == pytest.approx(20) and o.height() >= 28
    QTest.mouseClick(o, Qt.MouseButton.LeftButton, pos=QPoint(round(r.x() + r.width() * .6), 14))
    assert o.seen().center().x() == pytest.approx(.6, abs=.01)
    o.grab()


def test_a_drag_in_it_moves_the_picture(app):  # noqa: F811
    c = canvas()
    c.zoom(4)
    o, stepped = c.overview, []
    c.full_wanted.connect(lambda: stepped.append(1))
    QTest.mouseClick(o, Qt.MouseButton.LeftButton, pos=QPoint(round(o.width() * .3), round(o.height() * .7)))
    at = o.seen().center()
    assert (at.x(), at.y()) == pytest.approx((.3, .7), abs=.01)
    QTest.mousePress(o, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    assert o.seen().topLeft() == QPointF(0, 0)                  # no further than to the edge
    QTest.mouseDClick(o, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    assert not stepped
    o.grab()


def test_points_are_squares_far_in(app, monkeypatch):  # noqa: F811
    image = QImage(20, 15, QImage.Format.Format_RGB32)
    for x in range(20):
        for y in range(15):
            image.setPixelColor(x, y, QColor("white" if (x + y) % 2 else "black"))
    c = canvas(image)
    colours = lambda: {c.grab().toImage().pixelColor(x, 300).lightness() for x in range(100, 300)}
    monkeypatch.setattr(prefs, "crisp", False)
    assert len(colours()) > 20
    monkeypatch.setattr(prefs, "crisp", True)
    assert colours() == {0, 255}
    c.whole = 40, 30                                            # only a small one is here yet
    c.zoom(4)
    assert len(colours()) > 20


def test_a_video_has_one_too_and_it_goes_on_in_there(screen):  # noqa: F811
    s, o = screen, screen.overview
    s.resize(1000, 600)
    s.sink.setVideoFrame(QVideoFrame(scene()))
    assert o.isHidden()
    s.zoom(4)
    assert not o.isHidden() and s.rect().contains(o.geometry()) and o.x() < 100
    at = o.film_at().toRect()
    inside = lambda: drawn(s).copy(at)  # noqa: E731
    small = scene().scaled(at.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    assert away(inside(), small)[0] < 4                         # all of the film, not the part that is seen
    other = QImage(640, 360, QImage.Format.Format_RGBX8888)
    other.fill(QColor("#30a050"))
    s.sink.setVideoFrame(QVideoFrame(other))
    assert inside().pixelColor(20, 20).green() > 150
    whole = s.still()
    assert whole.pixelColor(10, whole.height() - 20) == whole.pixelColor(whole.width() // 2, 20)       # it is not part of the film
    QTest.mouseClick(o, Qt.MouseButton.LeftButton, pos=QPoint(round(o.width() * .3), round(o.height() * .7)))
    assert (o.seen().center().x(), o.seen().center().y()) == pytest.approx((.3, .7), abs=.02)
    s.zoom(0)
    assert o.isHidden() and o.film_at() is None


def test_a_video_that_is_turned_is_looked_at_in_the_same_place(screen):  # noqa: F811
    s, o = screen, screen.overview
    s.resize(1000, 600)
    s.sink.setVideoFrame(QVideoFrame(scene()))
    s.zoom(8)
    s.look_at(QPointF(.3, .4))
    assert o.width() > o.height()
    middle = lambda: (o.seen().center().x(), o.seen().center().y())  # noqa: E731
    turned = Edits().turned(90)
    s.show_edits(turned)                                        # to the right: what was above is to the right
    assert middle() == pytest.approx((.6, .3), abs=.01) and o.height() > o.width() and s.rect().contains(o.geometry())
    small = drawn(s).copy(o.film_at().toRect())
    from PySide6.QtGui import QTransform
    right = scene().transformed(QTransform().rotate(90)).scaled(small.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    assert away(small, right)[0] < 4
    s.compare(True)                                             # as it was, for as long as the button is held
    assert middle() == pytest.approx((.3, .4), abs=.01) and o.width() > o.height()
    s.compare(False)
    assert middle() == pytest.approx((.6, .3), abs=.01)
    s.show_edits(turned.turned(270))
    assert middle() == pytest.approx((.3, .4), abs=.01)


def test_a_video_is_turned_from_the_menu(win, monkeypatch):  # noqa: F811
    from test_menu import menu_of
    v = film(win)
    v.video.zoom(4)
    menu = menu_of(win, monkeypatch, "Roter mot høyre")
    assert menu["Roter mot venstre"] and v.video.edits == Edits().turned(90) and not v.editing
    assert v.video.overview.height() > v.video.overview.width()
