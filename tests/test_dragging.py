"""Pictures pulled out of the window."""

import os
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QDragEnterEvent
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))

from test_ui import app  # noqa: F401 (a fixture)
from test_ui import win as cloud  # noqa: F401 (a fixture)
from test_ui_local import open_local, win  # noqa: F401 (a fixture)
from ui import dragging

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def runs(monkeypatch, tmp_path):
    """What would have been given to Windows. Nothing is really dragged: that would take the user's mouse."""
    seen = []
    monkeypatch.setattr(dragging, "run", lambda source, data, shown: seen.append((data, shown)))
    monkeypatch.setattr(dragging, "_all", lambda: tmp_path / "drag")
    return seen


def middle(box, n: int) -> QPoint:
    return box._cell_rect(0, n).translated(0, -box.verticalScrollBar().value()).center()


def pull(box, n: int, far: int = 60) -> None:
    QTest.mousePress(box.viewport(), LEFT, pos=middle(box, n))
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    to = QPointF(middle(box, n) + QPoint(far, 0))
    box.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, to, to, Qt.MouseButton.NoButton, LEFT, Qt.KeyboardModifier.NoModifier))


def test_all_that_are_chosen_are_pulled_and_a_click_chooses_one(win, runs):  # noqa: F811
    open_local(win)
    box = win.box
    pull(box, 0, far=2)                         # a hand is never quite still
    QTest.mouseRelease(box.viewport(), LEFT, pos=middle(box, 0))
    assert not runs and len(box.selected) == 1
    QTest.mouseClick(box.viewport(), LEFT, Qt.KeyboardModifier.ControlModifier, middle(box, 1))
    chosen = list(box.selected)
    assert len(chosen) == 2
    pull(box, 0)
    data, shown = runs.pop()
    paths = [u.toLocalFile() for u in data.urls()]
    assert len(paths) == 2 and all(map(os.path.exists, paths)) and not shown.isNull() and list(box.selected) == chosen
    assert {win.catalog.at(os.path.normpath(p)) for p in paths} == set(chosen)
    QTest.mouseClick(box.viewport(), LEFT, pos=middle(box, 0))
    assert list(box.selected) == chosen[:1]
    pull(box, 1)                                # one that was not chosen
    assert list(box.selected) == chosen[1:] and len(runs.pop()[0].urls()) == 1


def test_pictures_in_immich_are_fetched_when_they_are_let_go(cloud, runs, monkeypatch, tmp_path):  # noqa: F811
    win, held = cloud, [True]  # noqa: F811
    monkeypatch.setattr(dragging, "_holds", lambda: held[0])
    win.until(lambda: win.box.loaded_assets() and win.box._asset(0, 0))
    pull(win.box, 0)
    data, _shown = runs.pop()
    before = len(win.fake.reads)
    assert data.hasUrls() and len(data.urls()) == 1 and not os.path.exists(data.urls()[0].toLocalFile()) and not (tmp_path / "drag").exists()        # above a folder
    assert not [r for r in win.fake.reads[before:] if r.endswith("/original")]
    held[0] = False
    paths = [Path(u.toLocalFile()) for u in data.urls()]
    assert len(paths) == 1 and paths[0].is_file() and paths[0].stat().st_size
    fetched = [r for r in win.fake.reads if r.endswith("/original")]
    assert [Path(u.toLocalFile()) for u in data.urls()] == paths and [r for r in win.fake.reads if r.endswith("/original")] == fetched     # once
    assert not win.fake.writes
    held[0] = True
    pull(win.box, 0)
    monkeypatch.setattr("ui.window.transfer.export", lambda *a: (0, []))        # the user stops it
    held[0] = False
    assert runs.pop()[0].urls() == [] and not win._fetching
    told = []
    monkeypatch.setattr(win, "_report", lambda *about: told.append(about))
    held[0] = True
    pull(win.box, 0)
    monkeypatch.setattr("ui.window.transfer.export", lambda *about: about[-1].append("resten") or (0, []))      # the server is gone
    held[0] = False
    runs.pop()[0].urls()
    win.until(lambda: told)
    assert told[0][-1] == ["resten"]


def test_a_dialog_with_falling_pictures_shows_while_they_come(cloud, runs, monkeypatch, tmp_path):  # noqa: F811
    """The pictures pulled out of Immich come behind a dialog where they fall into a folder, not a plain progress box."""
    from ui.busy import JobDialog
    seen = []
    real = JobDialog

    class Seen(real):
        def __init__(self, title, folder=True, parent=None):
            super().__init__(title, folder=folder, parent=parent)
            seen.append(self)

    monkeypatch.setattr("ui.window.JobDialog", Seen)
    monkeypatch.setattr(dragging, "_holds", lambda: False)
    monkeypatch.setattr("ui.window.transfer.export", lambda *a: (0, []))
    win = cloud
    win.until(lambda: win.box.loaded_assets() and win.box._asset(0, 0))
    pull(win.box, 0)
    data, _shown = runs.pop()
    data.urls()                                    # let go: the fetch runs behind the dialog
    assert seen and isinstance(seen[0], real) and seen[0].isVisible() is False   # gone again once the files are there


def test_the_dialog_says_how_fast_the_pictures_come(cloud, runs, monkeypatch):  # noqa: F811
    """While the pictures are on their way, the dialog says how fast they arrive."""
    from ui.busy import JobDialog
    seen = []
    real = JobDialog

    class Seen(real):
        def __init__(self, title, folder=True, parent=None):
            super().__init__(title, folder=folder, parent=parent)
            seen.append(self)

    monkeypatch.setattr("ui.window.JobDialog", Seen)
    monkeypatch.setattr(dragging, "_holds", lambda: False)

    def coming(_client, _ids, _folder, progress, cancel, _make=None, _notes=None):
        progress(0.5, 1, "big.mp4", 12 * 2**20)
        cancel.wait(0.2)                          # let the dialog show it before the files are there
        return (1, [])

    monkeypatch.setattr("ui.window.transfer.export", coming)
    win = cloud
    win.until(lambda: win.box.loaded_assets() and win.box._asset(0, 0))
    pull(win.box, 0)
    runs.pop()[0].urls()                         # let go: the fetch runs behind the dialog, and ends
    assert seen and "MiB/s" in seen[0]._label.text()


def test_files_that_are_gone_are_left_out(win, runs):  # noqa: F811
    open_local(win)
    QTest.mouseClick(win.box.viewport(), LEFT, pos=middle(win.box, 0))
    QTest.mouseClick(win.box.viewport(), LEFT, Qt.KeyboardModifier.ControlModifier, middle(win.box, 1))
    paths = [p for _i, p, _t in win.catalog.listed(list(win.box.selected))]
    os.remove(paths[0])
    pull(win.box, 0)
    assert [os.path.normpath(u.toLocalFile()) for u in runs.pop()[0].urls()] == paths[1:]


def test_what_is_pulled_is_not_uploaded_to_where_it_came_from(cloud, tmp_path):  # noqa: F811
    class Own(QDragEnterEvent):
        def source(self):
            return cloud.box
    data = dragging.at_hand([str(tmp_path / "a.jpg")])
    e = Own(QPoint(300, 300), Qt.DropAction.CopyAction, data, LEFT, Qt.KeyboardModifier.NoModifier)
    e.ignore()
    cloud.dragEnterEvent(e)
    assert not cloud._drop.isVisible()


def test_old_files_are_taken_away(runs, tmp_path):
    old, new = dragging.new_folder(), dragging.new_folder()
    (old / "a.jpg").write_bytes(b"x")
    os.utime(old, (1, 1))
    dragging.new_folder()
    assert not old.exists() and new.exists()


def test_the_picture_that_follows_the_mouse(app):  # noqa: F811
    from PySide6.QtGui import QPixmap
    from core.config import DRAG_SIDE
    shown = QPixmap(400, 200)
    shown.fill(Qt.GlobalColor.darkGreen)
    one, many = dragging.picture(shown, 1), dragging.picture(shown, 1234)
    assert one.size() == many.size() and DRAG_SIDE <= one.width() < DRAG_SIDE * 2
    assert one.toImage() != many.toImage()
