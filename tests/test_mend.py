import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

from core.edits import Edits, Mend
from ui import mend, render


def sky(w=600, h=400) -> QImage:
    image = QImage(w, h, QImage.Format.Format_RGBX8888)
    light = QLinearGradient(0, 0, 0, h)
    light.setColorAt(0, QColor(90, 140, 220))
    light.setColorAt(1, QColor(190, 210, 235))
    p = QPainter(image)
    p.fillRect(image.rect(), light)
    p.end()
    return image


def dot(image: QImage, x: int, y: int, r: int, colour) -> QImage:
    p = QPainter(image)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(colour))
    p.drawEllipse(QPointF(x, y), r, r)
    p.end()
    return image


def far(a: QColor, b: QColor) -> int:
    return max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue()))


@pytest.mark.parametrize("at", ((300, 200), (12, 12), (590, 390)))
def test_a_spot_is_covered_with_what_is_around_it(at):
    clean, dirty = sky(), dot(sky(), *at, 6, "black")
    m = mend.spot(dirty, at[0] / 600, at[1] / 400, 0.02)
    out = mend.mended(dirty, (m,))
    assert far(out.pixelColor(*at), clean.pixelColor(*at)) < 8
    assert out.pixelColor(150, 300) == dirty.pixelColor(150, 300) and out.size() == dirty.size()


def test_the_same_spot_is_covered_in_the_large_picture():
    small, large = dot(sky(), 300, 200, 6, "black"), dot(sky(2400, 1600), 1200, 800, 24, "black")
    out = mend.mended(large, (mend.spot(small, .5, .5, .02),))
    assert far(out.pixelColor(1200, 800), sky(2400, 1600).pixelColor(1200, 800)) < 8


def test_red_eyes_become_dark_and_skin_stays():
    face = QImage(300, 200, QImage.Format.Format_RGBX8888)
    face.fill(QColor(224, 172, 140))
    dot(face, 150, 100, 8, QColor(210, 40, 45))
    out = mend.mended(face, (Mend("eye", .5, .5, 14 / 300),))
    assert out.pixelColor(150, 100).red() < 70 and far(out.pixelColor(150, 111), face.pixelColor(150, 111)) < 3


@pytest.mark.parametrize("edits", (Edits(), Edits().turned(90), Edits((.2, .1, .9, .8)).turned(270).flipped("vertical"), Edits((0, .5, .5, 1), 180, True)))
@pytest.mark.parametrize("degrees", (0, 7, -4))
def test_the_place_on_the_screen_is_found_in_the_original(edits, degrees):
    image = dot(sky(), 200, 250, 7, "red")
    level = render.edited(image, edits)
    shrink = render.level_shrink(level.width(), level.height(), degrees)
    shown = render.straightened(level, degrees) if degrees else level
    reds = [(x, y) for x in range(0, shown.width(), 2) for y in range(0, shown.height(), 2) if shown.pixelColor(x, y).red() > 200 and shown.pixelColor(x, y).blue() < 60]
    at = QPointF(sum(x for x, _y in reds) / len(reds) / shown.width(), sum(y for _x, y in reds) / len(reds) / shown.height())
    x, y = mend.place(at, (shown.width(), shown.height()), degrees, shrink, edits)
    assert abs(x * 600 - 200) < 3 and abs(y * 400 - 250) < 3


def test_what_is_put_right_follows_turns_and_is_forgotten_by_none():
    e = Edits(mends=(Mend("eye", .5, .5, .1),)).turned(90).flipped("horizontal").with_shown_crop((0, 0, .5, .5))
    assert e.mends and e.to_api(100, 100) == Edits(e.crop, e.angle, e.mirrored).to_api(100, 100)


def test_a_place_is_followed_both_ways():
    e = Edits((.1, .2, .7, .9), 90, True)
    assert e.behind(*e.ahead(.3, .4)) == pytest.approx((.3, .4))


def test_a_frame_is_whole_around_a_see_through_picture():
    from ui.effects import with_effect
    half = QImage(200, 100, QImage.Format.Format_ARGB32)
    half.fill(Qt.GlobalColor.transparent)
    p = QPainter(half)
    p.fillRect(0, 0, 100, 100, QColor("red"))
    p.end()
    out = with_effect(half, "border", 100, "#000000")
    assert out.pixelColor(199, 50) == QColor("black") and out.pixelColor(150, 50) == QColor("white")
