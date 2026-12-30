"""The GIF is written here without any library beyond Qt. The files are read back with QImageReader."""

import os

import pytest
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

from core import gif
from core.language import tr
from test_ui import app  # noqa: F401 (a fixture)


def picture(colour, w=60, h=40):
    out = QImage(w, h, QImage.Format.Format_RGB32)
    out.fill(QColor(colour))
    return out


def gradient(w=320, h=240):
    """Every pixel its own colour: many codes, and the table has to restart now and then."""
    out = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(out)
    try:
        for x in range(w):
            p.setPen(QColor(x * 255 // max(1, w - 1), 255 - x * 255 // max(1, w - 1), (x * 7) % 256))
            p.drawLine(x, 0, x, h - 1)
    finally:
        p.end()
    return out


def read_back(path):
    reader = QImageReader(str(path))
    size, count = reader.size().toTuple(), reader.imageCount()     # before it is read through to the end
    frames = []
    while True:
        image = reader.read()
        if image.isNull():
            break
        frames.append(image)
    return size, count, frames


def test_a_film_is_written_and_read_back(app, tmp_path):  # noqa: F811
    path = tmp_path / "Åse.gif"
    colours = ("#c02020", "#20c020", "#2020c0")
    assert gif.write(path, [picture(c) for c in colours], 50) == path
    assert os.listdir(tmp_path) == ["Åse.gif"]                      # nothing left of the .part
    size, count, frames = read_back(path)
    assert size == (60, 40) and count == 3 and len(frames) == 3
    for image, colour in zip(frames, colours):
        assert image.pixelColor(30, 20).name() == colour
    data = path.read_bytes()
    assert data[:6] == b"GIF89a" and data[-1] == 0x3B and b"NETSCAPE2.0" in data      # it loops forever
    stops = [(i, data[i + 3], int.from_bytes(data[i + 4:i + 6], "little")) for i in range(len(data) - 8) if data[i:i + 3] == b"\x21\xf9\x04"]
    assert [s[2] for s in stops] == [50, 50, 50] and all(s[1] == 0 for s in stops)     # each picture stands still half a second


def test_exact_colours_stay_exact(app, tmp_path):  # noqa: F811
    colours = ["#%02x%02x%02x" % (r * 36, g * 36, b * 36) for r in range(2) for g in range(2) for b in range(2)]
    path = tmp_path / "a.gif"
    assert gif.write(path, [picture(c, 320, 240) for c in colours], 10) == path
    size, count, frames = read_back(path)
    assert size == (320, 240) and count == 8 and len(frames) == 8
    for image, colour in zip(frames, colours):
        assert image.pixelColor(160, 120).name() == colour


def test_a_long_film_restarts_the_table(app, tmp_path):  # noqa: F811
    """More than 4096 codes: the encoder has to clear and start over, and still be right."""
    path = tmp_path / "a.gif"
    assert gif.write(path, [gradient() for _ in range(3)], 20) == path
    _, _, frames = read_back(path)
    assert len(frames) == 3 and all(f.size().toTuple() == (320, 240) for f in frames)


def test_a_stopped_film_leaves_nothing(app, tmp_path):  # noqa: F811
    import threading
    stop = threading.Event()
    stop.set()
    assert gif.write(tmp_path / "a.gif", [picture("#c02020")], 10, stop) is None
    assert os.listdir(tmp_path) == []


def test_pictures_of_different_sizes_are_refused(app, tmp_path):  # noqa: F811
    with pytest.raises(ValueError, match=tr("Bildene må ha samme størrelse.")):
        gif.write(tmp_path / "a.gif", [picture("#c02020", 60, 40), picture("#20c020", 40, 60)])
    with pytest.raises(ValueError):
        gif.write(tmp_path / "a.gif", [])
    assert os.listdir(tmp_path) == []


def test_a_place_that_is_not_there_says_so(app, tmp_path):  # noqa: F811
    with pytest.raises(OSError, match=tr("GIF-en kunne ikke lagres")):
        gif.write(tmp_path / "borte" / "a.gif", [picture("#c02020")])