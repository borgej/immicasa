import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from core.edits import Edits, Sheet
from core.tone import Tone
from ui import render
from ui.sheet import laid_on, opening


def picture(w, h, colour="#c0392b"):
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


@pytest.mark.parametrize("w, h, shape, whole", [(300, 200, 1, (300, 300)), (300, 200, 16 / 9, (356, 200)), (200, 300, 4 / 5, (240, 300)), (300, 200, 1.5, (300, 200))])
def test_nothing_of_the_picture_is_lost(w, h, shape, whole):
    out = render.finished(picture(w, h), Edits(sheet=Sheet(shape, "#4f9a5b")), Tone())
    assert (out.width(), out.height()) == whole
    red = sum(out.pixelColor(x, y).red() > 150 for x in range(out.width()) for y in range(0, out.height(), 10))
    assert red == pytest.approx(w * h / 10, rel=.06)
    assert out.pixelColor(0, 0) == QColor("#4f9a5b" if whole != (w, h) else "#c0392b")


def test_the_picture_blurred_behind_and_a_panorama():
    out = laid_on(picture(300, 100), Sheet(1, "blur"))
    corner = out.pixelColor(2, 2)
    assert 80 < corner.red() < 192 and corner.red() > 2 * corner.blue()
    assert opening(QSize(16320, 12240), Sheet(1))[1].size() == QSize(16320, 12240)  # never made smaller
    long = QImage(40000, 30, QImage.Format.Format_Grayscale8)
    with pytest.raises(ValueError):
        laid_on(long, Sheet(1))
    assert laid_on(long, Sheet(1333)) is long                                        # it is that long already
    see_through = QImage(10, 5, QImage.Format.Format_ARGB32)
    see_through.fill(0)
    assert laid_on(see_through, Sheet(1, "#3b7dc4")).pixelColor(5, 5) == QColor("#3b7dc4")


@pytest.mark.parametrize("e, straighten", [(Edits(), 0), (Edits(crop=(.1, .2, .8, .9)), 0), (Edits(crop=(.1, 0, .9, 1)).turned(90), 0),
                                           (Edits().flipped("horizontal").turned(270), 0), (Edits(sheet=Sheet(1)), 0), (Edits(sheet=Sheet(.5)).turned(90), 40),
                                           (Edits(), -60)])
def test_a_frame_is_where_the_face_went(e, straighten):
    image = picture(600, 400, "#000000")
    box = .4, .45, .5, .6
    for x in range(240, 300):
        for y in range(180, 240):
            image.setPixelColor(x, y, QColor("red"))
    out = render.finished(render.edited(image, e), e, Tone(straighten=straighten))
    x0, y0, x1, y1 = render.mover((600, 400), e, straighten)(box)
    seen = [(x, y) for x in range(out.width()) for y in range(out.height()) if (c := out.pixelColor(x, y)).red() > 128 and c.green() < 90]
    xs, ys = [p[0] / out.width() for p in seen], [p[1] / out.height() for p in seen]
    assert ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2) == pytest.approx(((x0 + x1) / 2, (y0 + y1) / 2), abs=.01)
    if not straighten:
        assert (min(xs), max(ys)) == pytest.approx((x0, y1), abs=.01)
