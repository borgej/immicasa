"""Copies in another kind of file, another size, and no larger than wanted."""

import random
import sys
from pathlib import Path
from threading import Event

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ui.window as window_module
from PySide6.QtGui import QImage
from core import exif, transfer
from ui import convert, render
from ui.convert import JPEG, PNG, TIFF, WEBP, Shape, encoded
from ui.export import ExportDialog
from test_ui import app  # noqa: F401 (a fixture)
from test_ui_local import open_local, picture, win  # noqa: F401 (a fixture)


def noisy(w=600, h=400, form=QImage.Format.Format_RGB32) -> QImage:
    return QImage(random.Random(1).randbytes(w * h * 4), w, h, w * 4, form).copy()


@pytest.mark.parametrize("kind, start", [(JPEG, b"\xff\xd8"), (PNG, exif.PNG), (WEBP, b"RIFF"), (TIFF, b"II")])
def test_kinds_and_sizes(app, kind, start):  # noqa: F811
    made = encoded(noisy(), Shape(kind, 300))
    image = QImage.fromData(made)
    assert made.startswith(start) and (image.width(), image.height()) == (300, 200)
    small = QImage.fromData(encoded(noisy(60, 40), Shape(kind, 300)))
    assert small.width() == 60                  # never made larger


@pytest.mark.parametrize("kind", [JPEG, WEBP])
def test_a_largest_file(app, kind):  # noqa: F811
    full = len(encoded(noisy(), Shape(kind, quality=95)))
    for most in (full * 2, full * 2 // 3, full // 20):
        made = encoded(noisy(), Shape(kind, most=most))
        assert most * 0.4 < len(made) <= most or most > full >= len(made)
    assert QImage.fromData(made).width() < 600  # quality alone was not enough


def test_what_can_be_seen_through_becomes_white_in_a_jpeg(app):  # noqa: F811
    clear = QImage(20, 20, QImage.Format.Format_ARGB32)
    clear.fill(0)
    assert QImage.fromData(encoded(clear, Shape(JPEG))).pixelColor(5, 5).lightness() > 250
    assert QImage.fromData(encoded(clear, Shape(PNG))).pixelColor(5, 5).alpha() == 0


def test_the_camera_data_follows_only_when_wanted(app):  # noqa: F811
    tiff = b"II*\0\x08\0\0\0" + b"\x01\0" + b"\x12\x01\x03\0\x01\0\0\0\x06\0\0\0" + b"\0\0\0\0"
    plain = encoded(noisy(60, 40), Shape(JPEG))
    source = plain[:2] + b"\xff\xe1" + (len(tiff) + 8).to_bytes(2, "big") + b"Exif\0\0" + tiff + plain[2:]
    assert exif.find(encoded(noisy(60, 40), Shape(JPEG), source)) and exif.orientation(encoded(noisy(60, 40), Shape(JPEG), source)) == 1
    assert not exif.find(encoded(noisy(60, 40), Shape(JPEG, told=False), source))
    worded = noisy(60, 40)
    worded.setText("Comment", "hemmelig")
    assert b"hemmelig" not in encoded(worded, Shape(PNG))


def test_long_words_from_the_camera_do_not_take_the_room(app):  # noqa: F811
    plain = encoded(noisy(60, 40), Shape(JPEG))
    xmp = exif.XMP + b"x" * 60_000
    source = plain[:2] + b"\xff\xe1" + (len(xmp) + 2).to_bytes(2, "big") + xmp + plain[2:]
    assert len(encoded(noisy(60, 40), Shape(JPEG), source)) > 60_000
    made = encoded(noisy(60, 40), Shape(JPEG, most=20_000), source)
    assert len(made) <= 20_000 and QImage.fromData(made).width() == 60


def test_words_go_but_the_bits_stay(app):  # noqa: F811
    deep = noisy(60, 40).convertToFormat(QImage.Format.Format_Grayscale16)
    deep.setText("Comment", "hemmelig")
    made = encoded(deep, Shape(PNG))
    assert b"hemmelig" not in made and QImage.fromData(made).format() == QImage.Format.Format_Grayscale16


def test_nobody_waits_for_what_is_not_wanted(app):  # noqa: F811
    with pytest.raises(InterruptedError):
        encoded(noisy(), Shape(JPEG, most=1000), stopped=lambda: True)


def test_an_export_of_many(win, tmp_path):  # noqa: F811
    open_local(win)
    c, ids, out = win.client, [a.id for a in win.box.loaded_assets()], tmp_path / "ut"
    out.mkdir()
    seen = []
    done, errors = transfer.export(c, ids, out, lambda n, total, name: seen.append(n), Event(), convert.Maker(c, Shape(WEBP, 100)))
    assert (done, errors) == (len(ids), []) and seen == sorted(seen) and all(0 <= n <= len(ids) for n in seen)
    names = sorted(p.suffix for p in out.iterdir())
    assert len(names) == len(ids) and set(names) == {".webp"}
    assert all(max(render.decode(p.read_bytes()).size().toTuple()) == 100 for p in out.iterdir())
    stop = Event()
    stop.set()
    assert transfer.export(c, ids, out, lambda *a: None, stop, convert.Maker(c, Shape(WEBP))) == (0, [])


def test_one_bad_file_does_not_stop_the_rest(win, tmp_path):  # noqa: F811
    open_local(win)
    ids, out = [a.id for a in win.box.loaded_assets()], tmp_path / "ut"
    out.mkdir()
    Path(win.client.path(ids[0])).write_bytes(b"not a picture")
    done, errors = transfer.export(win.client, ids, out, lambda *a: None, Event(), convert.Maker(win.client, Shape(JPEG)))
    assert done == len(ids) - 1 and len(errors) == 1 and errors[0].startswith(Path(win.client.path(ids[0])).name) and len(list(out.iterdir())) == done


def test_the_window(win, monkeypatch, tmp_path):  # noqa: F811
    open_local(win)
    items = win.box.loaded_assets()
    d = ExportDialog(win, win.client, win.tasks, items)
    assert not d.side.isEnabled() and not d.quality.isEnabled()
    d.kind.setCurrentIndex(d.kind.findData(JPEG))
    win.until(lambda: "kB" in d.weight.text())
    assert d.quality.isEnabled() and d.side.isEnabled() and d.told.isEnabled()
    d.most.setCurrentIndex(1)
    assert not d.quality.isEnabled() and d.shape == Shape(JPEG, most=10_000_000)
    d.kind.setCurrentIndex(d.kind.findData(TIFF))
    assert not d.most.isEnabled() and not d.told.isEnabled() and not d.told.isChecked()     # it does not follow there
    d.kind.setCurrentIndex(d.kind.findData(JPEG))
    assert d.told.isChecked() and d.shape.told
    d.told.click()
    assert not d.shape.told and "animasjoner" in d.note.text()
    win.until(lambda: "kB" in d.weight.text())
    d.reject()
    d.deleteLater()

    class Chosen:
        shape = Shape(PNG, 1280)

        def __init__(self, _parent, _client, _tasks, _items, last):
            self.last = last
            asked.append(last)

        def exec(self): return True
        def deleteLater(self): pass
    asked, said, out = [], [], tmp_path / "ut"
    out.mkdir()
    monkeypatch.setattr(window_module, "ExportDialog", Chosen)
    monkeypatch.setattr(window_module.QFileDialog, "getExistingDirectory", lambda *a: str(out))
    monkeypatch.setattr(win, "_report", lambda *a: said.append(a))
    win.export(items[:2])
    win.until(lambda: said)
    win.export(items[:2])
    win.until(lambda: len(said) == 2)
    assert asked == [Shape(), Shape(PNG, 1280)] and len(list(out.glob("*.png"))) == 4


def test_a_damaged_choice_is_left_out():
    assert Shape.kept({"kind": "png", "side": "x", "new": 1}) == Shape("png")
