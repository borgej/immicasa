from dataclasses import replace

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from core.edits import Edits, Text
from core.tone import Tone
from ui import letters, render


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def picture(w=600, h=400, colour="#406080"):
    out = QImage(w, h, QImage.Format.Format_RGB32)
    out.fill(QColor(colour))
    return out


def text(**more):
    return Text(**{"words": "Hei", "x": .5, "y": .5, "size": .1, "font": "Arial", "style": "plain"} | more)


def ink(image, was="#406080"):
    """The middle of everything that has been drawn, and how wide it is. In fractions."""
    back = QColor(was).rgb()
    at = [(x, y) for y in range(0, image.height(), 2) for x in range(0, image.width(), 2) if image.pixel(x, y) != back]
    xs, ys = [x for x, _ in at], [y for _, y in at]
    return (min(xs) + max(xs)) / 2 / image.width(), (min(ys) + max(ys)) / 2 / image.height(), (max(xs) - min(xs)) / image.width()


def test_the_small_and_the_full_picture_look_the_same():
    e = Edits(texts=(text(words="En litt lengre tekst som må deles på flere linjer", x=.4, y=.6),))
    small, large = (ink(render.finished(picture(600 * k, 400 * k), e, Tone())) for k in (1, 4))
    assert small == pytest.approx(large, abs=.01)
    a, b = (letters.laid(e, (600 * k, 400 * k), 0, (600 * k, 400 * k))[0].lines for k in (1, 7))
    assert a == b and len(a) > 1 and " ".join(a) == e.texts[0].words


@pytest.mark.parametrize("change", [lambda e: e.turned(90), lambda e: e.flipped("horizontal"), lambda e: e.with_shown_crop((.1, .2, .9, .8)),
                                    lambda e: e.turned(270).flipped("vertical").with_shown_crop((.2, .1, 1, .9))])
def test_it_stays_on_the_same_thing_and_upright(change):
    e = change(Edits(texts=(text(x=.4, y=.45),)))
    cut = render.edited(picture(), e)
    out = render.finished(cut, e, Tone())
    x, y, wide = ink(out)
    assert (x, y) == pytest.approx(e.ahead(.4, .45), abs=.03)
    plain = ink(render.finished(picture(), Edits(texts=e.texts), Tone()))[2] * 600
    assert wide * out.width() == pytest.approx(plain, abs=6)        # as wide as before, so not lying down


def test_levelled_it_follows_and_the_way_back_is_the_same():
    from PySide6.QtCore import QPointF

    from core.config import STRAIGHTEN
    from ui import mend
    e, t = Edits(texts=(text(x=.25, y=.3),)), Tone(straighten=60)
    cut = render.edited(picture(), e)
    lit = render.toned(cut, t)
    size, degrees = (lit.width(), lit.height()), .6 * STRAIGHTEN
    middle = letters.laid(e, (600, 400), degrees, size)[0].middle
    back = mend.place(QPointF(middle.x() / size[0], middle.y() / size[1]), size, degrees, render.level_shrink(600, 400, degrees), e)
    assert back == pytest.approx((.25, .3), abs=.004)


def test_colours_do_not_change_the_text_but_a_frame_goes_around_it():
    e = Edits(texts=(text(colour="#ff0000", size=.3, bold=True),))
    red = QColor("#ff0000").rgb()
    grey = render.finished(picture(), e, Tone(look="bw"))
    assert any(grey.pixel(x, y) == red for x in range(150, 450, 3) for y in range(100, 300, 3))
    framed = render.finished(picture(), e, Tone(look="polaroid"))
    assert framed.size() == render.toned(picture(), Tone(look="polaroid")).size()


@pytest.mark.parametrize("style", ["plain", "shadow", "outline", "box"])
def test_every_look_draws_something_of_its_own(style):
    whole = {s: render.finished(picture(300, 200), Edits(texts=(text(style=s),)), Tone()) for s in ("plain", style)}
    assert (whole[style] != whole["plain"]) == (style != "plain")


def test_odd_words():
    for words in ("😀 a😀b", "\n\n", "x" * 500, "a\n\nb"):
        one = letters.laid(Edits(texts=(text(words=words),)), (600, 400), 0, (600, 400))[0]
        assert "".join(one.lines).replace(" ", "") == words.replace("\n", "").replace(" ", "")
        letters.lettered(picture(), [replace(one)])


def test_a_text_is_not_cropped_away():
    e = Edits(texts=(text(y=.95),)).with_shown_crop((0, 0, 1, .5))
    one = letters.laid(e, (600, 200), 0, (600, 200))[0]
    assert 0 <= one.box.top() and one.box.bottom() <= 200.01 and one.middle.x() == pytest.approx(300)


def test_a_watermark_is_as_faint_all_over():
    whole, faint = (render.finished(picture(300, 200, "#000000"), Edits(texts=(text(style="outline", size=.4, bold=True, words="I", strength=s),)), Tone()) for s in (100, 40))
    assert QColor(whole.pixel(150, 100)).red() == 255 and QColor(faint.pixel(150, 100)).red() == pytest.approx(102, abs=3)
