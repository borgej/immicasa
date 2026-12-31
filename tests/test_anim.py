"""A GIF or MP4 of several pictures. The pictures are drawn here, and the films are really written, only small and short."""

import os
import threading

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QImageReader

from core import config
from core.api import ImmichError
from core.language import tr
from core.library import Asset
from test_ui import app  # noqa: F401 (a fixture)
from ui.anim import AnimDialog, Look, canvas, made, placed


def picture(colour, w=32, h=24):
    out = QImage(w, h, QImage.Format.Format_RGB32)
    out.fill(QColor(colour))
    return out


def png(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(buffer.data())


class Server:
    """A fake Immich: ids that are not in `pictures` are gone, and ids in `small` only have a tiny preview."""

    is_local = False

    def __init__(self, pictures, small=()):
        self.pictures, self.small = pictures, set(small)

    def thumbnail(self, ident, size="thumbnail", edited=True):
        if ident not in self.pictures:
            raise ImmichError("borte")
        return png(picture("#808080", 8, 6) if ident in self.small else self.pictures[ident])

    def asset(self, ident):
        if ident not in self.pictures:
            raise ImmichError("borte")
        image = self.pictures[ident]
        return {"id": ident, "isEdited": False, "width": image.width(), "height": image.height()}

    def original(self, ident):
        return png(self.pictures[ident])


def assets(*idents):
    return [Asset(i, "2024-01-01T12:00:00") for i in idents]


def test_the_sheet_keeps_the_ratio_of_the_first_picture():
    assert canvas(1600, 1200, 640) == (640, 480)
    assert canvas(1200, 1600, 640) == (480, 640)
    assert canvas(100, 100, 64) == (64, 64)


def test_a_picture_lies_centered_on_a_white_sheet():
    sheet = placed(picture("#c02020", 100, 50), (200, 200))
    assert sheet.size().toTuple() == (200, 200)
    assert sheet.pixelColor(0, 0).name() == "#ffffff" and sheet.pixelColor(100, 10).name() == "#ffffff"   # white above and below
    assert sheet.pixelColor(100, 100).name() == "#c02020" and sheet.pixelColor(10, 100).name() == "#c02020"
    assert all(placed(QImage(), (20, 30)).pixelColor(x, y).name() == "#ffffff" for x in (0, 10, 19) for y in (0, 15, 29))


def test_what_is_kept_comes_back(app, tmp_path):  # noqa: F811
    usual = Look()
    assert Look.kept({}) == usual and Look.kept({"gif": "nei", "each": 99, "size": 7, "ukjent": 1}) == usual
    some = Look(gif=False, each=1.2, size=config.ANIM_SIZES[0])
    assert Look.kept(some.stored) == some


def test_a_film_is_made_of_the_pictures(app, tmp_path):  # noqa: F811
    colours = ("#c02020", "#20c020", "#2020c0")
    server = Server({i: picture(c) for i, c in zip("abc", colours)})
    path = tmp_path / "a.gif"
    out, poor = made(server, assets("a", "b", "c"), Look(gif=True, each=.5, size=64), path)
    assert out == path and poor == 0 and os.listdir(tmp_path) == ["a.gif"]
    reader = QImageReader(str(path))
    assert reader.size().toTuple() == (64, 48) and reader.imageCount() == 3
    for ident, colour in zip("abc", colours):
        image = reader.read()
        assert not image.isNull() and image.pixelColor(32, 24).name() == colour


def test_a_picture_that_cannot_be_had_leaves_a_white_frame(app, tmp_path):  # noqa: F811
    server = Server({"a": picture("#c02020")})
    path = tmp_path / "a.gif"
    out, poor = made(server, assets("a", "b"), Look(gif=True, each=.5, size=64), path)
    assert out == path and poor == 1
    reader = QImageReader(str(path))
    assert reader.imageCount() == 2
    assert reader.read().pixelColor(32, 24).name() == "#c02020"
    second = reader.read()
    assert not second.isNull() and second.pixelColor(32, 24).name() == "#ffffff"


def test_a_small_picture_is_fetched_in_full(app, tmp_path):  # noqa: F811
    server = Server({"a": picture("#c02020")}, small=("a",))
    out, poor = made(server, assets("a"), Look(gif=True, each=.5, size=64), tmp_path / "a.gif")
    assert out and poor == 0
    reader = QImageReader(str(out))
    assert reader.size().toTuple() == (64, 48) and reader.read().pixelColor(32, 24).name() == "#c02020"


def test_nothing_can_be_read_says_so(app, tmp_path):  # noqa: F811
    with pytest.raises(ValueError, match=tr("Ingen av bildene kunne leses.")):
        made(Server({}), assets("a", "b"), Look(), tmp_path / "a.gif")
    assert os.listdir(tmp_path) == []


def test_a_stopped_film_leaves_nothing(app, tmp_path):  # noqa: F811
    stop = threading.Event()
    stop.set()
    server = Server({"a": picture("#c02020")})
    assert made(server, assets("a"), Look(), tmp_path / "a.gif", cancel=stop) == (None, 0)
    assert os.listdir(tmp_path) == []


def test_an_mp4_is_made_too(app, tmp_path):  # noqa: F811
    server = Server({"a": picture("#c02020"), "b": picture("#2020c0")})
    path = tmp_path / "a.mp4"
    out, poor = made(server, assets("a", "b"), Look(gif=False, each=.3, size=64), path)
    assert out == path and poor == 0
    assert path.stat().st_size > 1000 and os.listdir(tmp_path) == ["a.mp4"]


def test_the_dialog_answers(app):  # noqa: F811
    dialog = AnimDialog(None, assets("a", "b", "c"), Look(gif=True, each=1.0, size=config.ANIM_SIZES[1]))
    assert dialog.look == Look(gif=True, each=1.0, size=config.ANIM_SIZES[1])
    assert dialog.each.parent() is dialog and dialog.layout().indexOf(dialog.each) >= 0    # the slider must be in the window, not just wired up
    assert dialog.pace.parent() is dialog and dialog.layout().indexOf(dialog.pace) >= 0
    dialog.format.setCurrentIndex(1)
    dialog.each.setValue(25)
    dialog.size_.setCurrentIndex(0)
    assert dialog.look == Look(gif=False, each=2.5, size=config.ANIM_SIZES[0])
    assert "0:08" in dialog.facts.text() and dialog.pace.text()
    dialog.deleteLater()