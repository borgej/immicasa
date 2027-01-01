import math
import random

import pytest

from core.collage import KINDS, arranged

MIXED = [1.5, .67, 1.5, 1.33, .75, 1.78, 1.5, 1, .67, 6.0, 1.5, 1.33]


@pytest.mark.parametrize("count", [1, 2, 3, 5, 9, 12, 60])
@pytest.mark.parametrize("sheet", [1, 16 / 9, .7])
def test_all_get_a_place_on_the_sheet(count, sheet):
    shapes = [MIXED[n % len(MIXED)] for n in range(count)]
    for kind in KINDS:
        places = arranged(kind, shapes, sheet, 3)
        assert len(places) == count
        for p in places:
            assert p.w > 0 and p.h > 0 and -.01 < p.x + p.w / 2 < 1.01 and -.01 < p.y + p.h / 2 < 1.01
        if kind in ("mosaic", "centre"):        # nothing is empty, and nothing is on top of another
            assert sum(p.w * p.h for p in places) == pytest.approx(1)
            assert all(p.x > -1e-9 and p.y > -1e-9 and p.x + p.w < 1 + 1e-9 and p.y + p.h < 1 + 1e-9 for p in places)
            for _ in range(200):
                x, y = random.random(), random.random()
                assert sum(p.x < x < p.x + p.w and p.y < y < p.y + p.h for p in places) == 1


def test_a_mosaic_crops_little():
    sheet, shapes = 1.5, [s for s in MIXED * 2 if s < 3]
    kept = [min(a, b) / max(a, b) for a, b in ((p.w * sheet / p.h, s) for p, s in zip(arranged("mosaic", shapes, sheet), shapes))]
    assert min(kept) > .75


def test_the_middle_one_is_the_largest_and_a_pile_is_the_same_again():
    places = arranged("centre", MIXED, 1.5)
    assert max(places, key=lambda p: p.w * p.h) == places[0] and places[0].x == .25
    assert arranged("pile", MIXED, 1.5, 4) == arranged("pile", MIXED, 1.5, 4) != arranged("pile", MIXED, 1.5, 5)
    assert arranged("mosaic", [], 1.5) == []


def seen(places, sheet, fine=30):
    """How much of the sheet is empty, and how much is seen of the one that is hidden the most."""
    turned = [((p.x + p.w / 2) * sheet, p.y + p.h / 2, p.w * sheet / 2, p.h / 2, math.cos(math.radians(p.angle)), math.sin(math.radians(p.angle))) for p in places]
    wide, on_top, empty = round(fine * sheet), [0] * len(places), 0
    for n in range(wide * fine):
        x, y = (n % wide + .5) / fine, (n // wide + .5) / fine
        here = [k for k, (cx, cy, w, h, c, s) in enumerate(turned) if abs((x - cx) * c + (y - cy) * s) < w and abs((y - cy) * c - (x - cx) * s) < h]
        if here:
            on_top[here[-1]] += 1
        empty += not here
    return empty / (wide * fine), min(k / (4 * w * h * fine * fine) for k, (_x, _y, w, h, _c, _s) in zip(on_top, turned))


@pytest.mark.parametrize("sheet", [16 / 9, .7])
def test_a_pile_covers_the_sheet_and_hides_nobody(sheet):
    for shapes in ([1.5] * 24, [s for s in MIXED * 2 if s < 3]):
        for count in (2, 4, 6, 8, 13, 20):
            for seed in range(4):
                places = arranged("pile", shapes[:count], sheet, seed)
                empty, least = seen(places, sheet)
                assert empty < (.13 if count > 6 else .25 if count > 3 else .35) and least > .45, (count, seed)
                for p in places:                # and the corners stay inside, or nearly
                    c, s = math.cos(math.radians(p.angle)), abs(math.sin(math.radians(p.angle)))
                    wide, high = p.w * c + p.h * s / sheet, p.h * c + p.w * sheet * s
                    x, y = p.x + p.w / 2, p.y + p.h / 2
                    assert min(x - wide / 2, y - high / 2, 1 - x - wide / 2, 1 - y - high / 2) > -.006, (count, seed)


class Shelf:
    """A library with pictures of one colour each."""
    is_local = True
    colours = {"r": ("red", 600, 400), "g": ("green", 400, 600), "b": ("blue", 600, 400)}

    def asset(self, i):
        if i == "bad":
            raise ValueError("no such picture")
        _c, w, h = self.colours[i]
        return {"id": i, "originalFileName": f"{i}.png", "exifInfo": {"exifImageWidth": w, "exifImageHeight": h}}

    def thumbnail(self, i, *_a, **_k):
        from PySide6.QtCore import QBuffer
        from PySide6.QtGui import QColor, QImage
        colour, w, h = self.colours[i]
        image = QImage(w, h, QImage.Format.Format_RGB32)
        image.fill(QColor(colour))
        b = QBuffer()
        b.open(QBuffer.OpenModeFlag.WriteOnly)
        image.save(b, "PNG")
        return bytes(b.data())

    original = thumbnail


class Now:
    def run(self, fn, done=None, failed=None, quiet=False):
        try:
            r = fn()
        except Exception as exc:
            return failed(exc)
        done(r)


@pytest.fixture
def dialog(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from ui.collage import CollageDialog
    app = QApplication.instance() or QApplication([])
    d = CollageDialog(None, Shelf(), Now(), [SimpleNamespace(id=i, is_image=True) for i in ("r", "bad", "g", "b")])
    d._draw()
    yield d
    d.deleteLater()
    app.processEvents()


def test_the_window_leaves_out_what_cannot_be_shown_and_swaps(dialog):
    d = dialog
    assert [a.id for a in d.assets] == ["r", "g", "b"] == [n[0] for n in d.names] and d.b_save.isEnabled() and not d.missing.isHidden()
    d._swap(0, 2)
    assert [a.id for a in d.assets] == ["b", "g", "r"] and d.shapes == [1.5, 400 / 600, 1.5]
    d._first(1)
    assert [a.id for a in d.assets] == ["g", "b", "r"]
    d.upright.setChecked(True)
    d._draw()
    d.kind.setCurrentIndex(d.kind.findData("pile"))
    assert d.shadow.isChecked()
    d.kind.setCurrentIndex(d.kind.findData("contact"))
    assert not d.shadow.isChecked() and d.with_names.isChecked()
    d.with_names.click()
    d.kind.setCurrentIndex(d.kind.findData("grid"))
    d.kind.setCurrentIndex(d.kind.findData("contact"))
    assert not d.with_names.isChecked()                 # the user's own choice
    d._draw()
    assert d.board.look.shape == 9 / 16 and d.board.sheet().width() < d.board.sheet().height()


def test_a_background_from_the_pictures(dialog):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui import collage
    d = dialog
    d.b_drop.click()
    d.board.grab()
    middle = d.board.sheet().topLeft() + d.board._rooms[0].center()
    QTest.mouseClick(d.board, Qt.MouseButton.LeftButton, pos=middle.toPoint())
    assert d.look.paper == "#ff0000" and not d.board.picking and d.other.isChecked() and [a.id for a in d.assets] == ["r", "g", "b"]
    d.blur.click()
    d._draw()
    image, _poor = collage.made(d.client, d.assets, d.shapes, d.names, d.look, d.back)
    edge = image.pixelColor(2, 2)
    assert edge.red() > 120 and edge.green() < 10 and not d.other.isChecked()


def test_what_is_saved_is_what_is_seen(dialog, tmp_path, monkeypatch):
    from threading import Event
    from core import config
    from ui import collage
    monkeypatch.setattr(config, "COLLAGE_SIDE", 800)
    d = dialog
    for kind in KINDS:
        d.kind.setCurrentIndex(d.kind.findData(kind))
        d._draw()
        seen = d.board.grab().toImage()
        image, poor = collage.made(d.client, d.assets, d.shapes, d.names, d.look)
        assert not poor
        assert (image.width(), image.height()) == (800, 450)
        for p in d.board.places:
            x, y = p.x + p.w / 2, p.y + p.h * .4
            a, sheet = image.pixelColor(int(x * 800), int(y * 450)), d.board.sheet()
            b = seen.pixelColor(int((sheet.x() + x * sheet.width()) * seen.devicePixelRatio()), int((sheet.y() + y * sheet.height()) * seen.devicePixelRatio()))
            assert a.name() == b.name(), kind
    collage.write(image, tmp_path / "a.png")
    assert [f.name for f in tmp_path.iterdir()] == ["a.png"]
    stop = Event()
    stop.set()
    assert collage.made(d.client, d.assets, d.shapes, d.names, d.look, None, (), None, stop)[0] is None


def test_one_that_is_gone_does_not_stop_it_and_a_low_screen_has_room(dialog, monkeypatch):
    from ui import collage
    d = dialog
    del_g = {k: v for k, v in Shelf.colours.items() if k != "g"}
    monkeypatch.setattr(Shelf, "colours", del_g)
    monkeypatch.setattr(Shelf, "thumbnail", lambda self, i, *_a, _was=Shelf.thumbnail: _was(self, i) if i in self.colours else (_ for _ in ()).throw(ValueError()))
    image, poor = collage.made(d.client, d.assets, d.shapes, d.names, d.look, None, d.images)
    p = d.board.places[1]
    assert poor == 1 and image.pixelColor(int((p.x + p.w / 2) * image.width()), int((p.y + p.h / 2) * image.height())).green() > 100
    assert d.minimumSizeHint().height() < 560


def test_a_place_that_is_taken_asks_again_without_making_it_twice(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from ui import collage, window
    d = SimpleNamespace(exec=lambda: True, wallpaper=False, paper=None, assets=[1, 2], shapes=[], names=[], look=None, back=None, images=[], deleteLater=lambda: None)
    made, places, said = [], [str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")], []
    monkeypatch.setattr(collage, "CollageDialog", lambda *_a: d)
    monkeypatch.setattr(collage, "made", lambda *_a: (made.append(1), ("image", 0))[1])

    def write(_image, path):
        if path.name == "a.jpg":
            raise PermissionError
    monkeypatch.setattr(collage, "write", write)
    monkeypatch.setattr(window.QFileDialog, "getSaveFileName", lambda *_a: (places.pop(0), ""))
    w = SimpleNamespace(conf={"print": {}}, tray=lambda: [SimpleNamespace(is_image=True)] * 2, client=object(), tasks=None, box=SimpleNamespace(setFocus=lambda: None),
                        toast=said.append, _failed=said.append, _transfer=lambda _t, work, done, **_k: done(work(None, None)))
    window.Window.make_collage(w)
    assert made == [1] and places == [] and isinstance(said[0], PermissionError) and "b.jpg" in said[1]
