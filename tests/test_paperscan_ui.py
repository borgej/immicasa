"""Old paper photos on the scanner glass: the review window finds them, lets the user fix each frame,
and saves every picture as its own file. Synthetic sheets only, nothing real is ever written."""

import re
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtGui import QKeySequence as Q, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QAbstractButton, QLabel

from core import flatbed, paperscan
from core.language import tr
from tests.test_paperscan import photo, sheet
from tests.test_ui import app, wait  # noqa: F401 (a fixture)
from ui import paperscan as scan_ui
from ui.paperscan import Look, ScanDialog


def until(check, ms=6000):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        if check():
            return True
        wait(20)
    return check()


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


def test_the_window_is_called_photo_scanning(dlg):
    assert dlg.windowTitle() == tr("Fotoskanning")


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


def test_the_preview_follows_the_frame_and_colour_choices(dlg):
    plain = dlg.preview.pixmap().toImage()
    dlg.white.setChecked(True)
    wait(20)
    framed = dlg.preview.pixmap().toImage()
    assert (framed.width(), framed.height()) != (plain.width(), plain.height())
    spread = lambda im: sum(max(c) - min(c) for c in
                            (im.pixelColor(im.width() * i // 4, im.height() * j // 4).getRgb()[:3]
                             for i in range(1, 4) for j in range(1, 4)))
    dlg.colours.setChecked(True)
    wait(20)
    lively = dlg.preview.pixmap().toImage()
    assert spread(lively) > spread(framed)


def test_enter_in_the_fields_keeps_the_review_open(dlg):
    for field in (dlg.where, dlg.name, dlg.day):
        field.setFocus()
        QTest.keyClick(field, Qt.Key.Key_Return)
        wait(30)
        assert dlg.isVisible() and not dlg._closed
    dlg.frames[0].sure = False
    dlg.view.selected = 0
    dlg.view.setFocus()
    QTest.keyClick(dlg.view, Qt.Key.Key_Return)
    assert dlg.frames[0].sure and dlg.isVisible()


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
    look = Look(folder="Bilder/ferie", prefix="Ferie", day="2026-07-04", frame=True, revive=True,
                scanner="epson-1", dpi=600, colour="gray")
    assert Look.kept(look.stored) == look
    usual = Look()
    assert Look.kept({"folder": 17, "prefix": "X", "frame": "ja", "ukjent": True}) == replace(usual, prefix="X")
    assert Look.kept({"dpi": 123, "colour": "sepia", "scanner": 5}) == usual


def test_the_dialog_has_a_letter_for_each_choice(dlg):
    texts = ([b.text() for b in dlg.findChildren(QAbstractButton) if b.isVisible()]
             + [x.text() for x in dlg.findChildren(QLabel) if x.buddy()])
    keys = [k for k in (Q.mnemonic(x).toString() for x in texts) if k]
    assert len(keys) >= 5 and len(set(keys)) == len(keys), texts


# ---- the wizard: scanner, settings, scan, review and save
@pytest.fixture
def fake_scanner(monkeypatch):
    devices = [flatbed.Device("epson-1", "Epson Perfection V370 Photo"), flatbed.Device("canon-2", "Canon LiDE 300")]
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: list(devices))
    return devices


def wizard(last=None):
    d = ScanDialog(None, None, last)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    wait(20)
    assert until(lambda: d._started and not d._listing)
    return d


def glass_file(tmp_path, image):
    src = tmp_path / "glass.png"
    image.save(str(src), "PNG")
    return src.read_bytes()


def test_the_wizard_starts_with_the_scanners_it_found(app, fake_scanner):
    d = wizard()
    assert d.pages.currentIndex() == 0 and d.steps.isVisible()
    assert d.scanner_choice.count() == 2
    assert d.scanner_choice.currentText() == "Epson Perfection V370 Photo"
    assert d.scanner_note.text() == "" and d.pick_next.isEnabled()
    d.reject()


def test_no_scanner_offers_an_already_scanned_file(app, monkeypatch):
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: [])
    d = wizard()
    assert d.pages.currentIndex() == 0
    assert d.scanner_note.text() == tr("Fant ingen skanner. Kontroller at den er slått på og tilkoblet.")
    assert not d.pick_next.isEnabled() and d.open_file.isEnabled()
    d.reject()


def test_finding_scanners_again_lists_a_new_one(app, monkeypatch):
    devices = []
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: list(devices))
    d = wizard()
    assert not d.pick_next.isEnabled()
    devices.append(flatbed.Device("epson-1", "Epson Perfection V370 Photo"))
    QTest.mouseClick(d.refresh, Qt.MouseButton.LeftButton)
    assert until(lambda: d.scanner_choice.count() == 1 and d.pick_next.isEnabled())
    assert d.scanner_note.text() == ""
    d.reject()


def test_a_broken_scanner_listing_is_explained(app, monkeypatch):
    def fail(*_a, **_k):
        raise flatbed.ScannerError("WIA svarer ikke")
    monkeypatch.setattr(flatbed, "available", fail)
    d = wizard()
    assert d.scanner_note.text() == "WIA svarer ikke" and not d.pick_next.isEnabled()
    d.reject()


def test_the_wizard_remembers_the_scanner_and_its_settings(app, fake_scanner):
    d = wizard(Look(scanner="canon-2", dpi=600, colour="gray"))
    assert d.scanner_choice.currentData() == "canon-2"
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    assert d.pages.currentIndex() == 1
    assert d.dpi.currentData() == 600 and d.colour.currentData() == "gray"
    d.dpi.setCurrentIndex(d.dpi.findData(200))
    d.colour.setCurrentIndex(d.colour.findData("bw"))
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    assert d.pages.currentIndex() == 2
    assert d.look.scanner == "canon-2" and d.look.dpi == 200 and d.look.colour == "bw"
    assert "200 dpi" in d.scan_summary.text() and tr("Svart-hvitt") in d.scan_summary.text()
    QTest.mouseClick(d.scan_back, Qt.MouseButton.LeftButton)
    assert d.pages.currentIndex() == 1
    d.reject()


def test_the_wizard_scans_reviews_and_saves(app, fake_scanner, tmp_path, monkeypatch):
    img = sheet(700, 500)
    photo(img, 420, 250, 280, 200)
    photo(img, 78, 130, 150, 120)                 # close to the edge: needs a look
    data = glass_file(tmp_path, img)
    calls = []

    def acquire(device, dpi, colour, target, stop=None, timeout=None):
        calls.append((device, dpi, colour))
        Path(target).write_bytes(data)
        return target

    monkeypatch.setattr(flatbed, "acquire", acquire)
    d = wizard()
    d.scanner_choice.setCurrentIndex(d.scanner_choice.findData("canon-2"))
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    d.dpi.setCurrentIndex(d.dpi.findData(600))
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert until(lambda: d.pages.currentIndex() == 3)
    assert len(calls) == 1 and calls[0][0].id == "canon-2" and calls[0][1] == 600 and calls[0][2] == "color"
    assert len(d.frames) == 2
    unsure = [i for i, f in enumerate(d.frames) if not f.sure]
    assert len(unsure) == 1 and unsure[0] != 0 and d.view.selected == unsure[0]
    assert d.count.text() == tr("{n} bilder, {m} å se over", n=2, m=1)
    assert d._temp_dir is None                  # the scan is copied in, nothing left behind
    out = tmp_path / "ut"
    d.where.setText(str(out))
    QTest.mouseClick(d.yes, Qt.MouseButton.LeftButton)
    assert until(lambda: d.saved == 2 and d.pages.currentIndex() == 2)
    assert d.isVisible() and not d._closed              # the wizard stays open for the next batch
    assert d.scan_note.text() == tr("{n} kopier er lagret.", n=2)
    assert len(list(out.glob("*.jpg"))) == 2
    assert d.look.scanner == "canon-2" and d.look.dpi == 600 and d.look.colour == "color"
    d.reject()


def test_a_second_batch_can_be_scanned_after_saving(app, fake_scanner, tmp_path, monkeypatch):
    """Batch after batch without starting the wizard over: every save goes back to the glass."""
    img = sheet(700, 500)
    photo(img, 420, 250, 280, 200)
    data = glass_file(tmp_path, img)

    def acquire(device, dpi, colour, target, stop=None, timeout=None):
        Path(target).write_bytes(data)
        return target

    monkeypatch.setattr(flatbed, "acquire", acquire)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    out = tmp_path / "ut"
    for batch in (1, 2):
        QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
        assert until(lambda: d.pages.currentIndex() == 3 and len(d.frames) == 1)
        d.where.setText(str(out))
        QTest.mouseClick(d.yes, Qt.MouseButton.LeftButton)
        assert until(lambda: d.saved == batch and d.pages.currentIndex() == 2)
    assert d.isVisible() and not d._closed
    assert d.scan_note.text() == tr("{n} kopier er lagret.", n=2)
    assert len(list(out.glob("*.jpg"))) == 2            # the second batch gets names of its own
    assert d.look.folder == str(out) and d.look.scanner == "epson-1"
    d.reject()


def test_an_empty_glass_is_told_in_the_window(app, fake_scanner, tmp_path, monkeypatch):
    data = glass_file(tmp_path, sheet(700, 500))

    def acquire(device, dpi, colour, target, stop=None, timeout=None):
        Path(target).write_bytes(data)
        return target

    monkeypatch.setattr(flatbed, "acquire", acquire)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert until(lambda: not d._scanning and d.scan_go.isVisible())
    assert d.pages.currentIndex() == 2 and not d.frames
    assert d.scan_note.text() == tr("Fant ingen bilder på glasset. Legg bildene på glasset og prøv igjen.")
    assert d.scan_go.isEnabled()
    d.reject()


def test_a_failed_scan_is_told_in_the_window(app, fake_scanner, monkeypatch):
    def fail(*_a, **_k):
        raise flatbed.ScannerError(tr("Fant ikke skanneren. Kontroller at den er slått på og tilkoblet."))

    monkeypatch.setattr(flatbed, "acquire", fail)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert until(lambda: not d._scanning and d.scan_go.isVisible())
    assert d.pages.currentIndex() == 2
    assert d.scan_note.text() == tr("Fant ikke skanneren. Kontroller at den er slått på og tilkoblet.")
    d.reject()


def slow_scan(*_a, **_k):
    stop = _k.get("stop")
    end = time.monotonic() + 5
    while (stop is None or not stop.is_set()) and time.monotonic() < end:
        time.sleep(0.01)
    raise flatbed.Cancelled(tr("Skanningen ble avbrutt."))


def test_a_scan_can_be_cancelled(app, fake_scanner, monkeypatch):
    monkeypatch.setattr(flatbed, "acquire", slow_scan)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert d._scanning and not d.scan_go.isVisible() and d.busy.isVisible()
    QTest.mouseClick(d.scan_cancel, Qt.MouseButton.LeftButton)
    assert until(lambda: not d._scanning and d.scan_go.isVisible())
    assert d.scan_note.text() == tr("Skanningen ble avbrutt.")
    assert d.isVisible() and not d._closed
    assert d.scan_back.isEnabled() and d.scan_go.isEnabled()
    d.reject()


def test_a_failed_temp_folder_does_not_lock_the_wizard(app, fake_scanner, monkeypatch):
    def no_temp(*_a, **_k):
        raise OSError("disken er full")
    monkeypatch.setattr(scan_ui.tempfile, "mkdtemp", no_temp)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert not d._scanning and d.scan_go.isVisible() and d.scan_go.isEnabled()
    assert d.scan_note.text() == tr("Kunne ikke skanne: {why}", why="disken er full")
    d.reject()
    assert d._closed and d.result() == QDialog.DialogCode.Rejected


def test_closing_while_looking_for_scanners_stops_the_search(app, monkeypatch):
    started, finished, seen = threading.Event(), threading.Event(), {}

    def slow(stop=None, timeout=None):
        seen["stop"] = stop
        started.set()
        end = time.monotonic() + 5
        while stop is not None and not stop.is_set() and time.monotonic() < end:
            time.sleep(0.01)
        finished.set()
        return []

    monkeypatch.setattr(flatbed, "available", slow)
    d = ScanDialog(None, None)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    try:
        assert until(lambda: started.is_set())
        d.reject()
        assert d._closed and seen["stop"] is not None and seen["stop"].is_set()
        assert finished.wait(2)
    finally:
        d.deleteLater()


def test_cancelling_while_the_scan_is_read_stops_it(app, fake_scanner, tmp_path, monkeypatch):
    data = glass_file(tmp_path, scanned())
    box, entered = {}, threading.Event()

    def acquire(device, dpi, colour, target, stop=None, timeout=None):
        box["stop"] = stop
        Path(target).write_bytes(data)
        return target

    real_find = paperscan.find

    def slow_find(image):
        entered.set()
        end = time.monotonic() + 5
        while not box["stop"].is_set() and time.monotonic() < end:
            time.sleep(0.01)
        return real_find(image)

    monkeypatch.setattr(flatbed, "acquire", acquire)
    monkeypatch.setattr(scan_ui.paperscan, "find", slow_find)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert entered.wait(3)
    QTest.mouseClick(d.scan_cancel, Qt.MouseButton.LeftButton)
    assert until(lambda: not d._scanning and d.scan_go.isVisible())
    assert d.pages.currentIndex() == 2 and d.scan_note.text() == tr("Skanningen ble avbrutt.")
    d.reject()


def test_closing_during_a_scan_waits_for_it_to_stop(app, fake_scanner, monkeypatch):
    monkeypatch.setattr(flatbed, "acquire", slow_scan)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert d._scanning
    d.close()
    assert d._closing
    assert until(lambda: d._closed)
    assert d.result() == QDialog.DialogCode.Rejected
    assert d._temp_dir is None


def test_destroying_the_wizard_stops_a_running_scan(app, fake_scanner, monkeypatch):
    finished, seen = threading.Event(), {}

    def slow(device, dpi, colour, target, stop=None, timeout=None):
        seen["stop"] = stop
        end = time.monotonic() + 2
        while stop is not None and not stop.is_set() and time.monotonic() < end:
            time.sleep(0.01)
        finished.set()
        raise flatbed.Cancelled(tr("Skanningen ble avbrutt."))

    monkeypatch.setattr(flatbed, "acquire", slow)
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
    QTest.mouseClick(d.scan_go, Qt.MouseButton.LeftButton)
    assert d._scanning and until(lambda: seen.get("stop") is not None)
    d.deleteLater()
    assert until(finished.is_set)
    assert seen["stop"].is_set()


def test_a_sheet_scanned_earlier_can_be_opened_instead(app, tmp_path, monkeypatch):
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: [])
    src = tmp_path / "ark.png"
    scanned().save(str(src), "PNG")
    monkeypatch.setattr(scan_ui.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(src), ""))
    d = wizard()
    QTest.mouseClick(d.open_file, Qt.MouseButton.LeftButton)
    assert until(lambda: d.pages.currentIndex() == 3 and len(d.frames) == 2)
    assert not d.image.isNull() and d.image.width() == 700
    out = tmp_path / "ut"
    d.where.setText(str(out))
    QTest.mouseClick(d.yes, Qt.MouseButton.LeftButton)
    assert settled(d)
    assert d.saved == 2


def test_opening_a_sheet_after_picking_a_scanner_is_one_and_done(app, tmp_path, monkeypatch):
    """A scanner was chosen first, but the sheet opened by hand is still a single review: it closes."""
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: [flatbed.Device("epson-1", "Epson")])
    src = tmp_path / "ark.png"
    scanned().save(str(src), "PNG")
    monkeypatch.setattr(scan_ui.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(src), ""))
    d = wizard()
    QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)      # a scanner is chosen: device is set
    assert d.device is not None
    QTest.mouseClick(d.open_file, Qt.MouseButton.LeftButton)
    assert until(lambda: d.pages.currentIndex() == 3 and len(d.frames) == 2)
    assert not d._scanned                                         # an opened sheet is not a scan of the glass
    out = tmp_path / "ut"
    d.where.setText(str(out))
    QTest.mouseClick(d.yes, Qt.MouseButton.LeftButton)
    assert settled(d)
    assert d.saved == 2 and d.result() == QDialog.DialogCode.Accepted
    said = []
    monkeypatch.setattr(flatbed, "available", lambda stop=None, timeout=None: [])
    monkeypatch.setattr(scan_ui.Message, "warning", lambda parent, title, text: said.append(text))
    bad = tmp_path / "ark.png"
    bad.write_text("not a picture", encoding="utf-8")
    monkeypatch.setattr(scan_ui.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(bad), ""))
    d = wizard()
    QTest.mouseClick(d.open_file, Qt.MouseButton.LeftButton)
    wait(50)
    assert said == [tr("Det skannede arket kunne ikke leses.")]
    assert d.pages.currentIndex() == 0
    d.reject()


def test_the_selected_picture_can_be_turned_and_flipped(dlg):
    dlg.view.selected = 0
    before = dlg.frames[0].turn
    QTest.mouseClick(dlg.turn_right, Qt.MouseButton.LeftButton)
    assert dlg.frames[0].turn == (before + 1) % 4
    QTest.mouseClick(dlg.turn_left, Qt.MouseButton.LeftButton)
    assert dlg.frames[0].turn == before
    QTest.keyClick(dlg.view, Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier)
    assert dlg.frames[0].turn == (before + 1) % 4
    QTest.keyClick(dlg.view, Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier)
    assert dlg.frames[0].turn == before
    assert dlg.frames[0].mirror == (False, False)
    QTest.mouseClick(dlg.mirror, Qt.MouseButton.LeftButton)
    assert dlg.frames[0].mirror == (True, False)
    assert not dlg.preview.pixmap().isNull()


def test_the_wizard_has_a_letter_for_each_choice(app, fake_scanner):
    def keys(d):
        texts = ([b.text() for b in d.findChildren(QAbstractButton) if b.isVisible()]
                 + [x.text() for x in d.findChildren(QLabel) if x.buddy() and x.isVisible()])
        return [k for k in (Q.mnemonic(x).toString() for x in texts) if k]

    d = wizard()
    for page in range(4):
        found = keys(d)
        assert len(found) >= (5 if page == 3 else 3), (page, found)
        assert len(set(found)) == len(found), (page, found)
        if page == 0:
            QTest.mouseClick(d.pick_next, Qt.MouseButton.LeftButton)
        elif page == 1:
            QTest.mouseClick(d.settings_next, Qt.MouseButton.LeftButton)
        elif page == 2:
            d._set_image(scanned())
            d._go(3)
    d.reject()