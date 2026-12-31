"""Old paper photos on the scanner glass: the review window finds them, lets the user fix each frame,
and saves every picture as its own file. Synthetic sheets only, nothing real is ever written."""

import re
import time
from dataclasses import replace

import pytest
from PySide6.QtCore import QDate, QPoint, QPointF, Qt
from PySide6.QtGui import QKeySequence as Q, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QAbstractButton, QLabel

from core import paperscan
from core.language import tr
from tests.test_paperscan import photo, sheet
from tests.test_ui import app, wait  # noqa: F401 (a fixture)
from ui import paperscan as scan_ui
from ui.paperscan import Look, ScanDialog


def scanned():
    """A scan with two tilted photos on it, the way the glass sees them."""
    img = sheet(700, 500)
    photo(img, 200, 250, 180, 140, tilt=4.0)
    photo(img, 500, 250, 180, 140, tilt=-3.0)
    return img


def spot(view, x, y):
    """A whole-pixel widget point for an image point, however the view is scaled."""
    p = view._widget(x, y)
    return QPoint(round(p.x()), round(p.y()))


@pytest.fixture
def dlg(app):
    d = ScanDialog(None, scanned())
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    return d


def settled(d, ms=5000):
    """Wait for the save to finish: `saved` is set, or the dialog is done."""
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        wait(20)
        if d.saved or d.result() == QDialog.DialogCode.Accepted:
            return True
    return False


def test_it_finds_the_photos_on_the_glass(dlg):
    assert len(dlg.frames) == 2
    assert all(f.sure for f in dlg.frames)          # both lie with room to spare: no second look needed
    assert dlg.count.text() == tr("{n} bilder på flaten", n=2)


def test_an_empty_glass_says_so(app):
    d = ScanDialog(None, sheet())
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    assert not d.frames
    assert d.count.text() == tr("Ingen bilder funnet — tegn en ramme rundt et bilde.")
    d.deleteLater()


def test_the_count_tells_how_many_are_unsure(dlg):
    dlg.frames[0].sure = False
    dlg._refresh()
    assert dlg.count.text() == tr("{n} bilder, {m} å se over", n=2, m=1)


def test_enter_approves_and_delete_removes(dlg):
    dlg.frames[1].sure = False
    dlg.view.selected = 1
    QTest.keyClick(dlg.view, Qt.Key.Key_Return)
    assert dlg.frames[1].sure
    QTest.keyClick(dlg.view, Qt.Key.Key_Right)      # wraps around to the first
    assert dlg.view.selected == 0
    QTest.keyClick(dlg.view, Qt.Key.Key_Delete)
    assert len(dlg.frames) == 1 and dlg.view.selected == 0


def test_a_new_frame_can_be_drawn_on_the_glass(dlg):
    before = len(dlg.frames)
    QTest.mousePress(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(dlg.view, 30, 30))
    QTest.mouseMove(dlg.view, spot(dlg.view, 150, 120))
    QTest.mouseRelease(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(dlg.view, 150, 120))
    assert len(dlg.frames) == before + 1
    assert dlg.view.selected == before
    assert dlg.frames[-1].angle == pytest.approx(0.0)


def test_a_corner_can_be_dragged(dlg):
    frame = dlg.frames[0]
    dlg.view.selected = 0
    corner = frame.corners[0]
    QTest.mousePress(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(dlg.view, *corner))
    QTest.mouseMove(dlg.view, QPoint(spot(dlg.view, *corner).x() - 20, spot(dlg.view, *corner).y()))
    QTest.mouseRelease(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(spot(dlg.view, *corner).x() - 20, spot(dlg.view, *corner).y()))
    assert frame.corners[0] != corner                # it moved, and the frame is still a quadrilateral
    assert len(frame.corners) == 4


def test_a_frame_can_be_moved(dlg):
    frame = dlg.frames[0]
    dlg.view.selected = 0
    scale = dlg.view._fit()[0]
    cx, cy = frame.center
    start = spot(dlg.view, cx, cy)
    before = list(frame.corners)
    QTest.mousePress(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(dlg.view, QPoint(start.x() + 15, start.y() - 10))
    QTest.mouseRelease(dlg.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(start.x() + 15, start.y() - 10))
    for (x0, y0), (x1, y1) in zip(before, frame.corners):
        assert x1 == pytest.approx(x0 + 15 / scale, abs=2 / scale)
        assert y1 == pytest.approx(y0 - 10 / scale, abs=2 / scale)


def test_the_preview_shows_the_selected_picture(dlg):
    assert not dlg.preview.pixmap().isNull()
    dlg.view.selected = 1
    dlg._show_preview()
    assert not dlg.preview.pixmap().isNull()


def test_saving_writes_a_copy_of_each_picture(dlg, tmp_path):
    out = tmp_path / "ut"
    dlg.where.setText(str(out))
    QTest.mouseClick(dlg.yes, Qt.MouseButton.LeftButton)
    assert settled(dlg)
    assert dlg.saved == 2 and dlg.result() == QDialog.DialogCode.Accepted
    copies = sorted(out.glob("*.jpg"))
    assert len(copies) == 2 and all(p.stat().st_size > 0 for p in copies)
    sidecars = sorted(out.glob("*.xmp"))
    assert len(sidecars) == 2
    text = sidecars[0].read_bytes()
    assert re.search(rb"<exif:DateTimeOriginal>\d{4}-\d{2}-\d{2}T12:00:00</exif:DateTimeOriginal>", text), text
    assert not dlg.image.isNull() and dlg.image.width() == 700      # the scan itself is untouched


def test_saving_with_the_white_frame_and_revived_colors(dlg, tmp_path):
    out = tmp_path / "ramme"
    dlg.where.setText(str(out))
    dlg.white.setChecked(True)
    dlg.colours.setChecked(True)
    dlg.day.setDate(QDate(2026, 7, 4))
    QTest.mouseClick(dlg.yes, Qt.MouseButton.LeftButton)
    assert settled(dlg)
    copies = sorted(out.glob("*.jpg"))
    assert len(copies) == 2
    sidecar = sorted(out.glob("*.xmp"))[0].read_bytes()
    assert b"<exif:DateTimeOriginal>2026-07-04T12:00:00</exif:DateTimeOriginal>" in sidecar
    frame = dlg.frames[0]
    plain = paperscan.cut(dlg.image, frame.corners, frame.angle)
    saved = QImage()
    assert saved.load(str(copies[0]))
    assert saved.width() > plain.width() and saved.height() > plain.height()      # the white frame comes along
    spot = saved.pixelColor(saved.width() // 2, saved.height() // 2).getRgb()[:3]
    middle = plain.pixelColor(plain.width() // 2, plain.height() // 2).getRgb()[:3]
    assert max(spot) - min(spot) > max(middle) - min(middle) + 5    # faded colours brought back: wider spread


def test_it_asks_for_a_folder_first(dlg, monkeypatch):
    said = []
    monkeypatch.setattr(scan_ui.Message, "warning", lambda parent, title, text: said.append(text))
    QTest.mouseClick(dlg.yes, Qt.MouseButton.LeftButton)
    wait(100)
    assert said == [tr("Velg en mappe å lagre i.")]
    assert not dlg.saved and dlg.result() != QDialog.DialogCode.Accepted


def test_the_settings_survive_a_restart():
    look = Look(folder="Bilder/ferie", prefix="Ferie", day="2026-07-04", frame=True, revive=True)
    assert Look.kept(look.stored) == look
    usual = Look()
    assert Look.kept({"folder": 17, "prefix": "X", "frame": "ja", "ukjent": True}) == replace(usual, prefix="X")


def test_the_dialog_has_a_letter_for_each_choice(dlg):
    texts = ([b.text() for b in dlg.findChildren(QAbstractButton) if b.isVisible()]
             + [x.text() for x in dlg.findChildren(QLabel) if x.buddy()])
    keys = [k for k in (Q.mnemonic(x).toString() for x in texts) if k]
    assert len(keys) >= 5 and len(set(keys)) == len(keys), texts