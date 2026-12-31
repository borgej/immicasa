"""Light, effects, straightening and Exif, on pictures made here."""

import struct

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QGuiApplication, QImage, QTransform

from core import exif
from core.tone import Tone, apply, find_levels
from ui import render
from ui.effects import EFFECTS, FRAMED, with_effect


@pytest.fixture(scope="module", autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    return QGuiApplication.instance() or QApplication([])


def picture(w=60, h=40, low=60, high=180):
    image = QImage(w, h, QImage.Format.Format_RGB32)
    for x in range(w):
        for y in range(h):
            v = low + (high - low) * x // (w - 1)
            image.setPixelColor(x, y, QColor(v, v * 9 // 10, v * 7 // 10))
    return image


def jpeg(image):
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "JPG", 95)
    return bytes(buf.data())


def with_orientation(data, value):
    body = b"Exif\0\0II*\0" + struct.pack("<IHHHIII", 8, 1, 0x112, 3, 1, value, 0)
    return data[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + data[2:]


def test_neutral_changes_nothing():
    data = bytes(range(256)) * 4
    assert apply(data, Tone().tables()) == data


@pytest.mark.parametrize("tone, darkest, lightest", [
    (Tone(brightness=50), 1, 1), (Tone(brightness=-50), -1, -1), (Tone(gamma=50), 0, 0), (Tone(fill=80), 0, 0),
    (Tone(highlights=60), 0, 0), (Tone(shadows=60), 0, 0), (Tone(contrast=60), 0, 0)])
def test_tables_rise_and_keep_the_ends(tone, darkest, lightest):
    for table in tone.tables():
        assert list(table) == sorted(table)
        assert darkest or table[0] == 0
        assert lightest or table[255] == 255


def test_fill_lifts_shadows_most():
    table = Tone(fill=100).tables()[1]
    assert table[40] - 40 > table[200] - 200 >= 0


def test_auto_contrast_widens_and_auto_colour_evens_out():
    data = render.pixels(picture())
    wide = apply(data, Tone(levels=find_levels("contrast", data)).tables())
    assert max(wide[0::4]) - min(wide[0::4]) > max(data[0::4]) - min(data[0::4])
    even = apply(data, Tone(levels=find_levels("colour", data)).tables())
    cast = lambda d: sum(d[0::4]) - sum(d[2::4])
    assert 0 <= cast(even) < cast(data)


@pytest.mark.parametrize("name", EFFECTS)
def test_effects_keep_the_size_and_change_something(name):
    image = picture(900, 600)
    for x in range(300, 600):
        for y in range(200, 400):
            image.setPixelColor(x, y, QColor(200, 40, 60))
    out = with_effect(image, name, 100)
    assert out.size() == image.size() and render.pixels(out) != render.pixels(image)
    assert render.pixels(with_effect(image, name, 0)) == render.pixels(image)


def test_effects_keep_half_transparency():
    image = QImage(300, 200, QImage.Format.Format_RGBA8888)
    image.fill(QColor(180, 90, 40, 100))
    for name in set(EFFECTS) - set(FRAMED):      # behind a frame there is paper
        for strength in (50, 100):
            assert with_effect(image, name, strength).pixelColor(150, 100).alpha() == 100, name


def test_effects_keep_transparency():
    image = picture().convertToFormat(QImage.Format.Format_RGBA8888)
    for x in range(20):
        for y in range(40):
            image.setPixelColor(x, y, QColor(0, 0, 0, 0))
    for name in set(EFFECTS) - set(FRAMED):      # behind a frame there is paper
        assert with_effect(image, name, 100).pixelColor(3, 3).alpha() == 0, name


@pytest.mark.parametrize("degrees", (-10, -1, 3, 10))
def test_straightening_leaves_no_empty_corners(degrees):
    for size in ((300, 200), (200, 300)):
        out = render.straightened(picture(*size), degrees)
        for x, y in ((1, 1), (out.width() - 2, 1), (1, out.height() - 2), (out.width() - 2, out.height() - 2)):
            assert out.pixelColor(x, y).red() >= 55
        assert abs(out.width() / out.height() - size[0] / size[1]) < .03


@pytest.mark.parametrize("value", range(1, 9))
def test_orientation_as_qt_understands_it(value):
    from PySide6.QtGui import QImageReader
    data = with_orientation(jpeg(picture()), value)
    assert exif.orientation(data) == value
    buf = QBuffer()
    buf.setData(data)
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf)
    reader.setAutoTransform(True)
    wanted, got = reader.read(), render.decode(data)
    assert got.size() == wanted.size()
    for x, y in ((2, 2), (got.width() - 3, 2), (2, got.height() - 3)):
        assert abs(got.pixelColor(x, y).red() - wanted.pixelColor(x, y).red()) < 6


def test_exif_follows_the_copy_upright():
    source = with_orientation(jpeg(picture()), 6)
    copy = exif.carry(source, jpeg(picture(40, 60)), 40, 60)
    assert exif.find(copy) and exif.orientation(copy) == 1 and not QImage.fromData(copy).isNull()


def test_turned_rewrites_the_tag_and_nothing_else():
    data = with_orientation(jpeg(picture()), 1)
    out = exif.turned(data, 6)
    assert exif.orientation(out) == 6 and len(out) == len(data)
    assert out[:2] == data[:2] and out[-8:] == data[-8:]          # the start and the scan are untouched
    assert exif.turned(data, 1) == data                           # the very same tag changes nothing


def test_turned_needs_an_orientation_tag_to_set():
    assert exif.turned(jpeg(picture()), 3) is None                # no Exif at all
    body = b"Exif\0\0II*\0" + struct.pack("<HI", 0, 0)            # Exif with no orientation tag
    no_tag = b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + b"\xff\xda\x00\xff\xd9"
    assert exif.turned(no_tag, 3) is None
    assert exif.turned(b"\x89PNG\r\n\x1a\n", 3) is None           # not a JPEG
    assert exif.turned(with_orientation(jpeg(picture()), 1), 0) is None


def test_turned_sets_the_xmp_too_and_handles_big_endian_files():
    part = lambda marker, body: b"\xff" + bytes([marker]) + struct.pack(">H", len(body) + 2) + body
    tiff = b"MM\x00*" + struct.pack(">IHHHIII", 8, 1, 0x112, 3, 1, 1, 0)
    xmp = b"http://ns.adobe.com/xap/1.0/\0<x:xmpmeta><tiff:Orientation>1</tiff:Orientation></x:xmpmeta>"
    data = b"\xff\xd8" + part(0xE1, b"Exif\0\0" + tiff) + part(0xE1, xmp) + b"\xff\xda\x00\xff\xd9"
    out = exif.turned(data, 5)
    assert exif.orientation(out) == 5 and b"<tiff:Orientation>5<" in out


def test_garbage_is_refused():
    with pytest.raises(ValueError):
        render.decode(b"not a picture")
    assert exif.orientation(b"\xff\xd8\xff\xe1\x00\x10Exif\0\0II*\0\xff\xff\xff\xff") == 1


@pytest.mark.parametrize("fmt", ["RGB32", "RGB888", "Grayscale8", "ARGB32"])
def test_large_pictures_are_changed_in_strips_with_the_same_result(monkeypatch, fmt):
    image = picture(83, 61).convertToFormat(getattr(QImage.Format, f"Format_{fmt}"))
    turns = [QTransform().rotate(a) * QTransform().scale(m, 1) for a in (0, 90, 180, 270) for m in (1, -1)]
    light = Tone(brightness=30, contrast=20), Tone(gamma=-40, look="sepia"), Tone(look="bw")
    small = [render.turned(image, t) for t in turns] + [render.toned(image, t) for t in light]
    before = image.copy()
    monkeypatch.setattr(render.config, "PIXELS_AT_ONCE", 83 * 7)
    assert [render.turned(image, t) for t in turns] + [render.toned(image, t) for t in light] == small
    assert image == before and all(s.size() == image.transformed(t).size() for s, t in zip(small, turns))


def test_a_picture_is_read_as_qt_does_it():
    data = jpeg(picture(200, 120))
    whole = render.decode(data)
    assert whole == QImage.fromData(data)
    with pytest.raises(ValueError):
        render.decode(b"not a picture at all")


@pytest.mark.parametrize("angle", [90, 270])
def test_two_colours_stay_when_turned_and_mirrored(angle):
    image = QImage(40, 20, QImage.Format.Format_Mono)
    image.setColorTable([0xffcc2200, 0xff0033ee])
    image.fill(1)
    out = render.turned(image, QTransform().rotate(angle) * QTransform().scale(-1, 1))
    assert out.pixelColor(5, 5) == QColor("#0033ee")


def test_a_full_disk_says_so(monkeypatch):
    def full(**_how):
        raise OSError(28, "full")
    monkeypatch.setattr(render.tempfile, "NamedTemporaryFile", full)
    with pytest.raises(ValueError, match="plass"):
        render.decode(jpeg(picture()))


def test_an_effect_has_the_colour_and_the_place_that_were_chosen():
    image = picture(300, 200)
    image.fill(QColor(200, 60, 60))
    red, blue = (with_effect(image, "tint", 100, c).pixelColor(150, 100) for c in ("#c0392b", "#3b7dc4"))
    assert red.red() > red.blue() and blue.blue() > blue.red()
    assert with_effect(image, "border", 100, "#1c1c1c").pixelColor(1, 1) == QColor("#1c1c1c")
    left = with_effect(image, "focal_bw", 100, spot=(0.1, 0.5))
    assert left.pixelColor(30, 100).red() > 190 and left.pixelColor(280, 100).saturation() == 0


def test_a_frame_is_as_wide_as_the_strength_says():
    image = picture(300, 200)
    image.fill(QColor(200, 60, 60))
    wide, narrow = (with_effect(image, "border", much) for much in (100, 40))
    assert wide.pixelColor(10, 100) == QColor("white") and narrow.pixelColor(10, 100) == QColor(200, 60, 60)
