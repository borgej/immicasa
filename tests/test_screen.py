"""Video in another light: the graphics card must make what the picture effects make."""

import pytest
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.edits import Edits
from core.tone import Tone
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui import render
from ui.effects import EFFECTS
from ui.screen import LIVE, Screen


def scene(w=640, h=360) -> QImage:
    """Soft and sharp, dark and light, and all sorts of colours."""
    image = QImage(w, h, QImage.Format.Format_RGBX8888)
    p, sky = QPainter(image), QLinearGradient(0, 0, w, h)
    for at, c in ((0, "#102040"), (.4, "#c06040"), (.7, "#f0e0a0"), (1, "#205030")):
        sky.setColorAt(at, QColor(c))
    p.fillRect(image.rect(), sky)
    sun = QRadialGradient(w * .3, h * .4, h * .3)
    sun.setColorAt(0, QColor(255, 255, 255, 255))
    sun.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(image.rect(), sun)
    p.fillRect(QRectF(w * .6, h * .5, w * .2, h * .3), QColor("#3060e0"))
    p.end()
    return image


def away(a: QImage, b: QImage) -> tuple[float, int]:
    """How far apart, on average and at most, but for the edges."""
    a, b = (i.convertToFormat(QImage.Format.Format_RGBX8888).copy(4, 4, i.width() - 8, i.height() - 8) for i in (a, b))
    assert a.size() == b.size()
    apart = [abs(x - y) for x, y in zip(bytes(a.constBits()), bytes(b.constBits()))]
    return sum(apart) / len(apart) / .75, max(apart)


@pytest.fixture
def screen(app):  # noqa: F811
    s = Screen()
    s.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    s.resize(640, 360)
    s.show()
    failed = []
    s.broken.connect(lambda: failed.append(1))
    yield s
    assert not failed
    s.close()


def drawn(s: Screen) -> QImage:
    image = s.grabFramebuffer()
    return image.scaled(s.size()) if image.size() != s.size() else image


def test_light_and_effects_look_as_on_a_picture(screen):
    picture = scene()
    screen.sink.setVideoFrame(QVideoFrame(picture))
    QApplication.processEvents()
    assert away(drawn(screen), picture)[0] < .5 and list(LIVE) == list(EFFECTS)[:len(LIVE)]
    wrong = {}
    for tone in (Tone(brightness=30), Tone(contrast=-40, warmth=60), Tone(fill=50, gamma=20), *(Tone(look=k) for k in LIVE), Tone(look="sepia", strength=40),
                 Tone(look="vignette", warmth=50)):
        screen.set_look(tone)
        screen._grain_at = 0.0, 0.0             # it moves while the film plays
        mean, _most = away(drawn(screen), render.toned(picture, tone))
        print(tone.look or tone, f"{mean:.2f}", _most)
        if mean > 2.5:
            wrong[tone.look or tone] = round(mean, 1)
    assert not wrong
    screen.set_look(Tone())
    assert away(drawn(screen), picture)[0] < .5


def test_turned_and_compared_and_zoomed(screen):
    picture = scene()
    screen.sink.setVideoFrame(QVideoFrame(picture))
    QApplication.processEvents()
    edits = Edits().turned(90).flipped("horizontal")
    screen.show_edits(edits)
    screen.set_look(Tone(look="invert"))
    still = screen.still()                      # turned, but in its own light
    wanted = render.edited(picture, edits).scaled(still.size(), mode=Qt.TransformationMode.SmoothTransformation)
    assert abs(still.width() / still.height() - 9 / 16) < .02 and away(still, wanted)[0] < 4
    screen.compare(True)
    assert away(drawn(screen), picture)[0] < .5
    screen.compare(False)
    assert away(drawn(screen), picture)[0] > 30
    screen.show_edits(Edits())
    screen.set_look(Tone())
    at = QPointF(100, 90)
    before = (at - screen.target().topLeft()) / screen.target().width()
    screen.zoom(3, at)
    after = (at - screen.target().topLeft()) / screen.target().width()
    assert screen.zoomed == 3 and (before - after).manhattanLength() < 1e-6
    screen.drag(QPointF(9999, 9999))
    assert screen.target().topLeft() == QPointF()               # no further than to its edge
    screen.zoom(0)
    assert screen.target() == QRectF(0, 0, 640, 360)
    screen.zoom(100)
    assert screen.zoomed == 12
    screen.clear()
    assert screen.zoomed == 1 and not screen.ready and screen.still().isNull()


def test_a_frame_that_lies_on_its_side(screen):
    """As the player gives them, from a telephone held upright."""
    from PySide6.QtMultimedia import QtVideo
    picture = scene(320, 180)
    form = QVideoFrame(picture).surfaceFormat()
    form.setRotation(QtVideo.Rotation.Clockwise90)
    frame = QVideoFrame(form)
    assert frame.map(QVideoFrame.MapMode.WriteOnly)
    frame.bits(0)[:] = bytes(picture.constBits())
    frame.unmap()
    screen.sink.setVideoFrame(frame)
    QApplication.processEvents()
    still, right = screen.still(), frame.toImage()
    assert right.width() < right.height() and still.width() < still.height()
    assert away(still, right.scaled(still.size(), mode=Qt.TransformationMode.SmoothTransformation))[0] < 4


def test_what_is_seen_after_a_still_and_a_new_size(screen):
    screen.sink.setVideoFrame(QVideoFrame(scene()))
    screen.set_look(Tone(look="invert"))
    QApplication.processEvents()
    made, asked = screen._pipe, []
    inverted = drawn(screen)
    screen.update = lambda: asked.append(1)
    screen.still()
    del screen.update
    assert asked and away(drawn(screen), inverted)[0] < .5
    screen.zoom(2)
    screen.drag(QPointF(-9999, -9999))
    screen.resize(500, 300)
    QApplication.processEvents()
    drawn(screen)
    assert screen._pipe is made and screen.target().bottomRight().x() >= 499       # nothing is made anew, and no gap at the edge
    screen.clear()
    screen.sink.setVideoFrame(QVideoFrame(scene(320, 200)))                        # the last one of the film before
    assert not screen.ready
    QApplication.processEvents()
    screen.sink.setVideoFrame(QVideoFrame(scene(320, 200)))
    drawn(screen)
    assert screen.ready and screen._pipe is not made and len(screen._parts) == 10


def film(win):  # noqa: F811
    """The viewer as when a video plays, without a file."""
    open_local(win)
    win.resize(1400, 900)
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v._plain is not None and v.info)
    v.asset.is_image = False
    v._plain = v._base = None
    v.stack.setCurrentWidget(v.video)
    v._refresh()
    assert not v.live and not v.b_edit.isEnabled() and v.b_in.isHidden()
    v.video.sink.setVideoFrame(QVideoFrame(scene()))
    win.until(lambda: v.live)
    return v


def test_a_video_is_changed_only_on_the_screen(win):  # noqa: F811
    v = film(win)
    assert v.b_edit.isEnabled() and not v.b_in.isHidden() and not v.b_before.isEnabled()
    v.toggle_editing()
    assert v.editing and all(w.isHidden() for w in (*v.only_pictures, v.b_save, v.b_copy, v.b_carry)) and "Filen blir ikke endret" in v.hint.text()
    v.sliders["fill"].setValue(40)
    v.b_right.click()
    v._look("sepia")
    win.until(lambda: v.video._look is LIVE["sepia"])
    assert v.video.edits == Edits().turned(90) and v.video._curves and v.b_before.isEnabled()
    v._auto("lucky")
    assert v.tone.levels
    v._undo_one()
    v._undo_one()
    v._undo_one()
    assert v.video.edits == Edits() and v.tone == Tone(fill=40)
    v._redo_one()
    assert v.video.edits.angle == 90
    v._open_tab(2)
    win.until(lambda: all(v.looks[k].preview is not None for k in LIVE))
    assert {k for k, t in v.looks.items() if not t.isHidden()} == set(LIVE)
    v.b_before.pressed.emit()
    assert v.video._plain
    v.b_before.released.emit()
    assert not v.video._plain
    v.toggle_editing()                          # nothing to save, so nothing is asked, and it stays as it was made
    assert not v.editing and not v.unsaved and v.tone == Tone(fill=40) and v.b_save.isHidden()
    v.toggle_editing()
    v._original()
    win.until(lambda: v.video._curves is None)
    assert v.video.edits == Edits()
    v._zoom(2)
    assert v.video.zoomed == 2 and v.canvas.zoomed_to is None
    v._play_error(None, "")                     # it is still a video, and must not be drawn as a picture
    assert not v.live and not v.b_right.isEnabled()
    QTest.keyClick(v, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
    v._undo_one()
    assert v.canvas.image is None and v.canvas.message
    v.asset.is_image = True
    v._show()
    assert v.video.zoomed == 1 and not v.video.ready


def test_full_screen_and_no_graphics_card(win):  # noqa: F811
    from PySide6.QtMultimediaWidgets import QVideoWidget
    v = film(win)
    QTest.mouseDClick(v.video, Qt.MouseButton.LeftButton)
    win.until(lambda: v.full.on)
    assert not v.video_on_top
    QTest.keyClick(v, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)        # turned without leaving the full screen
    assert v.full.on and v.video.edits.angle == 90
    v.leave_full()
    v.video.broken.emit()
    v.video.broken.emit()
    win.until(lambda: isinstance(v.video, QVideoWidget))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert v.showing_video and v.video_on_top and not v.live and v.stack.count() == 2
    assert not v.b_edit.isEnabled() and v.b_in.isHidden() and v.edits == Edits()
    v._draw_tone()
    v.asset.is_image = True
