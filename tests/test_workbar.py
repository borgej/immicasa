"""At the top: how far the faces, what is in the pictures and the text have come."""
import pytest

from ui.faces import ASKING, DONE, PAUSED, WAITING, WORKING
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, win  # noqa: F401


@pytest.fixture
def busy(win):  # noqa: F811
    open_local(win)
    win._look_for_content = win._look_for_text = lambda *_a: None
    for work, state, left in ((win.recognition, WORKING, 12321), (win.seeing, WAITING, 21000), (win.reading, PAUSED, 30100)):
        work.state, work.facts = state, {"left": left, "seen": 30415 - left, "faces": 0, "loose": 0}
    return win


def strips(w):
    return w.face_strip, w.content_strip, w.text_strip


def tell(w, local=True):
    for s in strips(w):
        s.tell(local)
    w.until(lambda: all(s.isHidden() or s.geometry().right() < w.works.width() for s in strips(w)))


def widen(w, width):
    w.resize(width, 700)
    tell(w)
    w.until(lambda: w.width() == width)


def test_words_go_first_and_then_those_that_wait(busy):
    w = busy
    widen(w, 1900)
    assert all(not s.isHidden() and not s.text.isHidden() for s in strips(w)) and "".join(w.face_strip.more.text().split()) == "18094av30415"
    w.resize(1360, 700)
    w.until(lambda: w.face_strip.text.isHidden() and not any(s.isHidden() for s in strips(w)))
    assert "Finner ansikter" in w.face_strip.toolTip() and w.face_strip.pause.isVisible()
    w.resize(940, 700)
    w.until(lambda: w.content_strip.isHidden() and w.text_strip.isHidden())
    assert w.face_strip.isVisible() and w.face_strip.pause.isVisible()                     # the one at work can always be stopped
    bar = [x for x in (w.search, w.where, w.b_filters, w.works, w.b_settings)]
    assert all(a.geometry().right() < b.geometry().left() for a, b in zip(bar, bar[1:]))


def test_the_row_is_as_high_whether_something_goes_on_or_not(busy):
    w = busy
    for s in strips(w):
        s.tell(False)                                           # as when Immich is open
    w.resize(1900, 700)
    w.until(lambda: w.works.width() > 300)
    high, top = w.works.height(), w.tree.mapTo(w, w.tree.rect().topLeft()).y()
    assert all(s.isHidden() for s in strips(w))
    tell(w)
    assert w.works.height() == high and w.tree.mapTo(w, w.tree.rect().topLeft()).y() == top
    for s in strips(w):                                         # and nothing in it is cut off
        assert s.text.height() >= s.text.fontMetrics().height() and s.line.geometry().bottom() < high and s.more.geometry().bottom() < s.line.geometry().top()


def test_it_stands_still_while_the_numbers_go_up(busy):
    w = busy
    widen(w, 1900)
    at = [s.geometry() for s in strips(w)]
    w.recognition.facts = w.recognition.facts | {"left": 30410, "seen": 5}
    w.face_strip.tell(True)
    assert [s.geometry() for s in strips(w)] == at
    w.recognition.state = DONE
    w.face_strip.tell(True)
    assert w.face_strip.isHidden() and w.content_strip.isVisible() and w.content_strip.geometry() == at[1]


def test_a_question_is_there_in_a_narrow_window_too_and_the_keyboard_stays(busy):
    w = busy
    w.recognition.state, w.recognition.facts = ASKING, {"left": 30215, "seen": 200, "faces": 143, "loose": 143}
    w.seeing.state = WORKING
    widen(w, 940)
    assert w.face_strip.go.isVisible() and w.content_strip.pause.isVisible() and w.text_strip.isHidden()
    assert w.face_strip.geometry().right() < w.content_strip.x() and w.works.geometry().right() < w.b_settings.x()
    assert "143" in w.face_strip.go.toolTip() and w.face_strip.go.accessibleName() != w.text_strip.go.accessibleName()
    w.seeing.pause = lambda: None
    w.content_strip.pause.setFocus()
    w.seeing.state, w.reading.state = PAUSED, WORKING           # as when it is pressed, and the next one starts
    tell(w)
    assert w.focusWidget() is w.content_strip.go and w.content_strip.go.isVisible() and w.text_strip.pause.isVisible()


def test_nothing_at_the_top_lies_over_anything_else(busy):
    w = busy
    w.recognition.state, w.recognition.facts = ASKING, {"left": 30215, "seen": 200, "faces": 143, "loose": 143}
    w.seeing.state = WORKING
    w.b_update.show()                                           # as much as there can be, in the smallest window
    for width in (1400, 940):
        widen(w, width)
        w.until(lambda: bool(w.b_update.text()) == (width > 1100))
        row = [x for x in (w.switch, w.search, w.where, w.b_filters, w.works, w.b_update, w.b_settings)]
        w.until(lambda: all(a.geometry().right() < b.geometry().left() for a, b in zip(row, row[1:])))
    w.until(lambda: w.search.placeholderText() == "Søk")          # never cut off
    assert w.search.width() >= 120
    for work in (w.recognition, w.seeing, w.reading):
        work.state = DONE
    w.b_update.hide()
    tell(w)
    w.until(lambda: w.search.placeholderText() == w._short_hint() and w.search.width() >= 240)         # and wide again
