"""The small picture in the corner when zoomed in, and points shown as squares."""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))

from test_ui import app  # noqa: F401 (a fixture)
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
