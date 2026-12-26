import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage

from core.edits import Edits, Stroke
from core.tone import Tone
from ui import render
from ui.drawing import corners


def paper(w, h):
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    return image


def red(image, x, y):
    c = QColor(image.pixel(round(x * (image.width() - 1)), round(y * (image.height() - 1))))
    return c.red() > 200 and c.green() < 60


def line(*points, kind="line", width=.02):
    return Stroke(kind, points, width, "#ff0000")


@pytest.mark.parametrize("e, at", [(Edits(), (.25, .5)), (Edits().turned(90), (.5, .25)), (Edits().flipped("horizontal"), (.75, .5)),
                                   (Edits(crop=(0, 0, .5, 1)), (.5, .5)), (Edits(crop=(0, 0, .5, 1)).turned(270), (.5, .5))])
def test_a_line_stays_on_what_it_was_drawn_on(e, at):
    e = Edits(e.crop, e.angle, e.mirrored, strokes=(line((.25, .4), (.25, .6)),))
    w, h = round(400 * (e.crop[2] - e.crop[0])), 200
    size = (h, w) if e.angle % 180 else (w, h)
    small, large = (render.finished(paper(*(n * k for n in size)), e, Tone()) for k in (1, 4))
    assert red(small, *at) and red(large, *at) and small.size() * 4 == large.size()


def test_shapes_are_open_and_a_marker_lets_the_picture_through():
    box = ((.2, .2), (.8, .2), (.8, .8), (.2, .8))
    for kind, edge in (("box", (.2, .5)), ("ring", (.2, .5)), ("box", (.2, .2))):
        out = render.finished(paper(300, 300), Edits(strokes=(line(*box, kind=kind),)), Tone())
        assert red(out, *edge) and not red(out, .5, .5)
    assert not red(render.finished(paper(300, 300), Edits(strokes=(line(*box, kind="ring"),)), Tone()), .2, .2)
    crossed = render.finished(paper(300, 300), Edits(strokes=(line((.2, .5), (.8, .5), (.5, .5), (.5, .2), (.5, .8), kind="marker"),)), Tone())
    assert crossed.pixel(90, 150) == crossed.pixel(150, 150) != QColor("white").rgb()
    assert red(render.finished(paper(300, 300), Edits(strokes=(line((.5, .5), kind="pen", width=.05),)), Tone()), .5, .5)


def test_shift_makes_it_even():
    size, a = (400, 200), QPointF(.5, .5)
    b = corners("box", a, QPointF(.6, .9), size, True)[2]
    assert (b.x() - .5) * 400 == pytest.approx(80) and (b.y() - .5) * 200 == pytest.approx(80)
    assert corners("line", a, QPointF(.9, .55), size, True)[1].y() == pytest.approx(.5)
