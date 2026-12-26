"""Glass must never make words hard to read, and never be slow."""

import time

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from tests.test_ui import app  # noqa: F401
from ui import glass, theme as themes
from ui.glass import SHADOW, Glass, Small, calm, glow, out_of_focus, paint


@pytest.fixture(params=["dark", "light"])
def mode(app, request):  # noqa: F811
    before = themes.theme()
    themes.set_mode(request.param)
    yield request.param
    themes.set_mode("dark" if before is themes.DARK else "light")


def light_of(c: QColor) -> float:
    parts = [v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    return sum(k * v for k, v in zip((.2126, .7152, .0722), parts))


def contrast(a: QColor, b: QColor) -> float:
    one, two = sorted((light_of(a), light_of(b)))
    return (two + .05) / (one + .05)


def painted(size: QSize, back) -> QImage:
    image = QImage(size, QImage.Format.Format_RGB32)
    image.fill(themes.theme().canvas)
    p = QPainter(image)
    paint(p, size, back)
    p.end()
    return image


@pytest.mark.parametrize("behind", ["white", "black", "red", "yellow", "cyan", "blue", "#808080"])
def test_words_can_be_read_over_any_picture(mode, behind):
    back = QPixmap(20, 10)
    back.fill(calm(QColor(behind)))
    image = painted(QSize(400, 60 + 2 * SHADOW), back)
    k, worst = glass.look(), {}
    for name, colour in (("text", themes.theme().text), ("muted", QColor(k.muted)), ("accent", QColor(k.accent))):
        worst[name] = min(contrast(colour, image.pixelColor(200, y)) for y in range(SHADOW + 6, SHADOW + 54))
    assert all(v >= 4.5 for v in worst.values()), worst


def test_what_is_behind_shows_through(mode):
    red, blue = QPixmap(8, 8), QPixmap(8, 8)
    red.fill(calm(QColor("red")))
    blue.fill(calm(QColor("blue")))
    size = QSize(200, 80)
    a, b = (painted(size, x).pixelColor(100, 40) for x in (red, blue))
    assert a.red() > b.red() + 15 and b.blue() > a.blue() + 15
    assert painted(size, None).pixelColor(100, 40).isValid()


def test_out_of_focus_has_no_sharp_edges(mode):
    def draw(p):
        p.fillRect(0, 0, 200, 60, QColor("black"))
        p.fillRect(200, 0, 200, 60, QColor("white"))
    image = out_of_focus(QSize(400, 60), draw).toImage()
    row = [image.pixelColor(x, image.height() // 2).red() for x in range(image.width())]
    assert row[0] < 40 and row[-1] > 215 and max(abs(a - b) for a, b in zip(row, row[1:])) < 90


def test_glass_asks_for_what_lies_under_it(mode):
    asked = []
    g = Glass(None, lambda area: asked.append(area))
    g.place(QRect(100, 100, 300, 50))
    assert g.inside().size() == QSize(300, 50)
    g.grab()
    assert asked and asked[0].size() == QSize(300, 50)
    g.resize(4, 4)                              # smaller than its own shadow
    g.grab()


def test_quick_enough_to_scroll(mode):
    pictures = []
    for i in range(12):
        pm = QPixmap(250, 190)
        pm.fill(QColor.fromHsv(i * 30, 200, 200))
        pictures.append(pm)
    small, size = Small(), QSize(1300, 64)

    def draw(p):
        for i, pm in enumerate(pictures):
            tiny = small.get(pm)
            p.drawPixmap(QRect(i * 110, -20, 104, 120), tiny, tiny.rect())
    painted(size, out_of_focus(size, draw))     # the first time everything is made
    began = time.perf_counter()
    for _ in range(20):
        painted(size, out_of_focus(size, draw))
    assert (time.perf_counter() - began) / 20 < .012


def test_only_the_colours(mode):
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    c = glow(image).toImage().pixelColor(30, 50)
    assert c.green() > c.red() and c.green() > c.blue()
