"""The mouse wheel, and the pictures kept ready for it."""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QTreeWidget, QTreeWidgetItem, QWidget

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

import ui.glide
from core.library import Asset, Section, View
from test_ui import app, win  # noqa: F401
from ui import tiles


@pytest.fixture
def page(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ui.glide, "still", lambda: False)
    inside = QWidget()
    inside.setFixedSize(200, 5000)
    area = QScrollArea()
    area.setWidget(inside)
    area.resize(220, 400)
    area.glide = ui.glide.Glide(area)
    area.verticalScrollBar().setSingleStep(30)
    area.show()
    app.processEvents()
    yield area
    area.close()


def turn(area, by=-120, keys=Qt.KeyboardModifier.NoModifier):
    at = QPointF(50, 50)
    QApplication.sendEvent(area.viewport(), QWheelEvent(at, at, QPoint(), QPoint(0, by), Qt.MouseButton.NoButton, keys,
                                                        Qt.ScrollPhase.NoScrollPhase, False))


def rest(area, app):  # noqa: F811
    seen = []
    while area.glide.moving:
        app.processEvents()
        seen.append(area.verticalScrollBar().value())
    return seen


def test_the_page_glides_as_far_as_it_used_to_jump(page, app):  # noqa: F811
    notch = 30 * QApplication.wheelScrollLines()
    turn(page)
    assert 0 < page.verticalScrollBar().value() < notch         # it answers at once, but not all the way
    seen = rest(page, app)
    assert seen == sorted(seen) and len(set(seen)) > 3 and seen[-1] == notch
    turn(page)
    turn(page)                                                  # two turns are twice as far
    assert rest(page, app)[-1] == 3 * notch
    turn(page)
    turn(page, 120)                                             # turned round: straight away
    assert page.verticalScrollBar().value() <= 4 * notch and rest(page, app)[-1] < 4 * notch - notch // 2


def test_it_gives_way_to_everything_else(page, app, monkeypatch):  # noqa: F811
    bar = page.verticalScrollBar()
    turn(page)
    bar.setValue(2000)                                          # another place was chosen
    rest(page, app)
    assert bar.value() == 2000
    turn(page)
    QApplication.sendEvent(page, QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier))
    assert not page.glide.moving
    bar.setValue(bar.maximum() - 5)
    turn(page)
    rest(page, app)
    assert bar.value() == bar.maximum()
    turn(page)
    assert not page.glide.moving                                # nothing more to show
    monkeypatch.setattr(ui.glide, "still", lambda: True)        # animations are turned off in Windows
    bar.setValue(0)
    turn(page)
    assert bar.value() == 30 * QApplication.wheelScrollLines() and not page.glide.moving


def test_months_that_arrive_do_not_stop_it(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ui.glide, "still", lambda: False)
    asset = lambda i: Asset(f"x{i}", "2024-01-01T10:00:00", ratio=0.7)
    late = Section("Januar", 300, "2024-01-01")
    box = win.box
    box.section_wanted.disconnect()
    box.set_view(View("x", [late, Section("Desember", 300, "2023-12-01", [asset(i) for i in range(300)])], None))
    bar = box.verticalScrollBar()
    bar.setValue(box._tops[1] + 200)
    turn(box)
    late.assets = [asset(1000 + i) for i in range(300)]
    before = box._tops[1]
    box.section_loaded(late)
    assert box._tops[1] != before and box.glide.moving
    rest(box, QApplication.instance())
    assert bar.value() > box._tops[1] + 200


def test_ready_pictures_are_used_again_and_do_not_pile_up(app, monkeypatch):  # noqa: F811
    pm = QPixmap(300, 200)
    pm.fill(QColor("red"))
    made = tiles.Tiles()
    one = made.get(pm, QSize(150, 100), QRectF(pm.rect()), 4, 1.5)
    assert (one.width(), one.height()) == (225, 150) and made.get(pm, QSize(150, 100), QRectF(pm.rect()), 4, 1.5) is one
    image = one.toImage()
    assert image.pixelColor(0, 0).alpha() < 60 and image.pixelColor(100, 70) == QColor("red")
    monkeypatch.setattr(tiles, "TILES_BYTES", 3 * 225 * 150 * 4)
    for n in range(10):
        made.get(pm, QSize(140 + n, 100), QRectF(pm.rect()), 4, 1.5)
    assert len(made._made) <= 4 and made._bytes <= 3 * 225 * 150 * 4


def test_a_tile_is_not_reused_for_another_crop_or_corner(app):  # noqa: F811
    pm = QPixmap(300, 200)
    over = QPainter(pm)
    over.fillRect(QRect(0, 0, 150, 200), QColor("red"))
    over.fillRect(QRect(150, 0, 150, 200), QColor("blue"))
    over.end()
    made = tiles.Tiles()
    whole = made.get(pm, QSize(150, 100), QRectF(pm.rect()), 4, 1.0)
    left = made.get(pm, QSize(150, 100), QRectF(0, 0, 150, 200), 4, 1.0)
    cornered = made.get(pm, QSize(150, 100), QRectF(pm.rect()), 40, 1.0)
    assert made.get(pm, QSize(150, 100), QRectF(pm.rect()), 4, 1.0) is whole      # the same request still comes from the cache
    assert left is not whole and cornered is not whole
    assert left.toImage().pixelColor(120, 50) == QColor("red") and whole.toImage().pixelColor(120, 50) == QColor("blue")
    assert cornered.toImage().pixelColor(10, 10).alpha() < 60 and whole.toImage().pixelColor(10, 10).alpha() > 200


def test_the_numbers_in_the_side_list_stand_in_line(win):  # noqa: F811
    win.tree.clear()
    top = win.tree.add(win.tree.invisibleRootItem(), "Mapper")
    a = win.tree.add(top, "Album", ("x",), 77, "", "")
    win.tree.add(a, "Under", ("y",), 1)
    b = win.tree.add(top, "avatar", ("z",), 77)
    top.setExpanded(True)
    win.tree.resize(260, 400)
    image = win.tree.grab().toImage()
    ratio = image.devicePixelRatio()

    def edge(item):
        """Where the number ends: the last thing painted left of the place for the arrow."""
        r = win.tree.visualItemRect(item)
        y0, y1 = int((r.top() + 4) * ratio), int((r.bottom() - 4) * ratio)
        ground = image.pixelColor(int(180 * ratio), y0)
        return max(x for x in range(int((win.tree.viewport().width() - 40) * ratio)) if any(
            image.pixelColor(x, y) != ground for y in range(y0, y1)))
    assert edge(a) == edge(b)
