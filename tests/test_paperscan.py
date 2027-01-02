"""Old paper photos on the glass: synthetic scans that are found, straightened and cut. No library, no real photos."""

import math

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from core import paperscan
from test_ui import app  # noqa: F401 (a fixture)


def sheet(w=700, h=500, glass=(232, 232, 232)):
    out = QImage(w, h, QImage.Format.Format_RGB888)
    out.fill(QColor(*glass))
    return out


def photo(img, cx, cy, pw, ph, tilt=0.0, colour=(70, 60, 50)):
    """A rectangle in the middle of the scan, tilted `tilt` degrees: positive goes down to the right."""
    rad = math.radians(tilt)
    pts = [QPointF(cx + dx * math.cos(rad) - dy * math.sin(rad),
                   cy + dx * math.sin(rad) + dy * math.cos(rad))
           for dx, dy in ((-pw / 2, -ph / 2), (pw / 2, -ph / 2), (pw / 2, ph / 2), (-pw / 2, ph / 2))]
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(*colour))
    p.drawPolygon(pts)
    p.end()


def is_red(img, x, y):
    c = img.pixelColor(x, y)
    return c.red() > 150 and c.green() < 100 and c.blue() < 100


def test_one_photo_is_found(app):
    img = sheet()
    photo(img, 350, 250, 300, 200, tilt=8)
    finds = paperscan.find(img)
    assert len(finds) == 1
    one = finds[0]
    assert one.angle == pytest.approx(8, abs=2.5)          # down to the right is positive
    assert one.share == pytest.approx(300 * 200 / (700 * 500), rel=0.25)
    assert one.fill > 0.8
    assert one.sure
    assert one.upright is None                             # an even colour says nothing about up
    x0, y0, x1, y1 = one.box
    assert (x0 + x1) / 2 == pytest.approx(350, abs=8)
    assert (y0 + y1) / 2 == pytest.approx(250, abs=8)


def test_two_photos_on_one_glass_are_found_apart(app):
    img = sheet()
    photo(img, 190, 250, 220, 160, tilt=5)
    photo(img, 520, 260, 200, 150, tilt=-7)
    finds = paperscan.find(img)
    assert len(finds) == 2
    angles = sorted(one.angle for one in finds)
    assert angles[0] == pytest.approx(-7, abs=2.5)
    assert angles[1] == pytest.approx(5, abs=2.5)
    assert all(one.sure for one in finds)


def test_photos_that_touch_are_one(app):
    img = sheet()
    photo(img, 250, 250, 220, 160)                        # from x=140 to x=360
    photo(img, 470, 250, 220, 160)                        # from x=360: they touch
    assert len(paperscan.find(img)) == 1                  # taken as one; a new frame can be drawn between them


def test_specks_are_not_photos(app):
    img = sheet()
    photo(img, 350, 250, 300, 200)
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(40, 40, 40))
    for x, y in ((60, 60), (640, 80), (90, 430), (620, 420), (350, 30)):
        p.drawRect(x, y, 7, 7)
    p.end()
    assert len(paperscan.find(img)) == 1


def test_a_photo_of_a_light_colour_is_found(app):
    img = sheet(glass=(232, 232, 232))
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(210, 205, 195))
    p.drawRect(200, 150, 300, 200)
    p.setBrush(QColor(120, 110, 100))
    for y in range(160, 345, 24):
        p.drawRect(210, y, 280, 8)
    p.end()
    finds = paperscan.find(img)
    assert len(finds) == 1
    assert finds[0].fill > 0.5


def test_a_white_frame_is_left_out(app):
    img = sheet(glass=(232, 232, 232))
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(250, 250, 250))                     # a white frame, nearly the colour of the glass
    p.drawRect(190, 140, 320, 220)
    p.setBrush(QColor(70, 60, 50))                        # the photo inside it
    p.drawRect(210, 160, 280, 180)
    p.end()
    finds = paperscan.find(img)
    assert len(finds) == 1
    x0, y0, _x1, _y1 = finds[0].box
    assert x0 >= 205                                      # the crop starts at the photo, not at the frame


def test_upright_is_suggested(app):
    def with_halves(top, bottom):
        img = sheet(glass=(30, 30, 30))
        p = QPainter(img)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(*top))
        p.drawRect(220, 160, 260, 80)
        p.setBrush(QColor(*bottom))
        p.drawRect(220, 240, 260, 80)
        p.end()
        finds = paperscan.find(img)
        assert len(finds) == 1
        return finds[0]

    assert with_halves((220, 220, 220), (110, 110, 110)).upright is True     # bright top: sky up
    assert with_halves((110, 110, 110), (220, 220, 220)).upright is False
    assert with_halves((160, 160, 160), (170, 170, 170)).upright is None     # a coin flip


def test_cut_straightens_and_keeps_the_photo(app):
    img = sheet()
    photo(img, 350, 250, 300, 200, tilt=8)
    one = paperscan.find(img)[0]
    out = paperscan.cut(img, one.corners, one.angle)
    assert out is not None
    assert out.width() == pytest.approx(300, abs=10)
    assert out.height() == pytest.approx(200, abs=10)
    mid = out.pixelColor(out.width() // 2, out.height() // 2)
    assert (mid.red(), mid.green(), mid.blue()) == (70, 60, 50)
    kept = sum(1 for y in range(0, out.height(), 4) for x in range(0, out.width(), 4)
               if (lambda c: (c.red(), c.green(), c.blue()))(out.pixelColor(x, y)) == (70, 60, 50))
    assert kept > 0.7 * (out.width() // 4 + 1) * (out.height() // 4 + 1)


def test_cut_turns_and_mirrors(app):
    img = sheet()
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(70, 60, 50))
    p.drawRect(200, 150, 300, 200)
    p.setBrush(QColor(220, 30, 30))
    p.drawRect(205, 155, 30, 30)                          # a red mark in the top-left of the photo
    p.end()
    corners = [(200, 150), (500, 150), (500, 350), (200, 350)]
    plain = paperscan.cut(img, corners, 0.0)
    assert (plain.width(), plain.height()) == (300, 200)
    assert is_red(plain, 10, 10)
    turned = paperscan.cut(img, corners, 0.0, turn=1)
    assert (turned.width(), turned.height()) == (200, 300)
    twice = paperscan.cut(img, corners, 0.0, turn=2)
    assert (twice.width(), twice.height()) == (300, 200)
    flipped = paperscan.cut(img, corners, 0.0, mirror=(True, False))
    assert is_red(flipped, flipped.width() - 10, 10)      # the mark moved to the top-right
    assert not is_red(flipped, 10, 10)


def test_an_empty_sheet_finds_nothing(app):
    assert paperscan.find(sheet()) == []


def test_a_photo_close_to_the_edge_is_marked_for_a_look(app):
    img = sheet()
    photo(img, 103, 250, 200, 160)                        # three pixels from the left edge
    finds = paperscan.find(img)
    assert len(finds) == 1
    assert not finds[0].sure
    assert finds[0].upright is None


def test_a_photo_smaller_than_the_examined_copy(app):
    img = sheet(400, 300)
    photo(img, 200, 150, 180, 120, tilt=-6)
    finds = paperscan.find(img)
    assert len(finds) == 1
    assert finds[0].angle == pytest.approx(-6, abs=2.5)


def test_revive_brings_back_faded_colors(app):
    piece = QImage(60, 40, QImage.Format.Format_RGB888)
    piece.fill(QColor(70, 60, 50))                          # a faded photo: dark colours in a narrow range
    out = paperscan.revive(piece)
    assert out.pixelColor(30, 20).red() > piece.pixelColor(30, 20).red() + 5
    assert piece.pixelColor(30, 20).red() == 70             # the piece itself is not changed


def test_grown_pushes_the_frame_out_and_back(app):
    corners = [(100.0, 100.0), (200.0, 100.0), (200.0, 200.0), (100.0, 200.0)]
    out = paperscan.share_grown(corners, 0.1)               # 10 % of the short side (100 px): 10 px out
    for (x0, y0), (x1, y1) in zip(corners, out):
        assert math.hypot(x1 - x0, y1 - y0) == pytest.approx(10.0)
    back = paperscan.grown(out, -10.0)
    for (x0, y0), (x1, y1) in zip(corners, back):
        assert x1 == pytest.approx(x0, abs=1e-6) and y1 == pytest.approx(y0, abs=1e-6)

def test_notes_of_another_picture_are_left_alone(app, tmp_path):  # noqa: F811
    raw, theirs = tmp_path / "Skann 01.cr2", tmp_path / "Skann 01.xmp"
    raw.write_bytes(b"raw")
    theirs.write_bytes(b"stars from another program")
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    frame = paperscan.Frame([(10, 10), (290, 10), (290, 190), (10, 190)])
    saved, errors = paperscan.save_all(image, [frame], tmp_path, "Skann", moment="1986-07-04T12:00:00")
    assert (saved, errors) == (1, []) and theirs.read_bytes() == b"stars from another program"
    assert (tmp_path / "Skann 01.jpg").exists() and b"1986-07-04" in (tmp_path / "Skann 01.jpg.xmp").read_bytes()
