"""What happens when things go wrong, and that much work does not stop the window."""

import ast
import builtins
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

from core import config, transfer
from core.api import NoAnswer
from core.catalog import Catalog, Halted
from test_local import jpeg, pc, write  # noqa: F401
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui import trouble
from ui.tasks import Thumbnails


def test_a_mistake_of_ours_does_not_cost_the_library(tmp_path, monkeypatch):
    c = Catalog(tmp_path / "library.db", None, None)
    c.close()
    monkeypatch.setattr(Catalog, "_prepare", lambda self: (_ for _ in ()).throw(sqlite3.IntegrityError("ours")))
    with pytest.raises(sqlite3.IntegrityError):
        Catalog(tmp_path / "library.db", None, None)
    assert (tmp_path / "library.db").exists() and not list(tmp_path.glob("*.damaged"))


def test_two_damaged_libraries_are_both_kept(tmp_path, monkeypatch):
    for n in range(2):
        (tmp_path / "library.db").write_bytes(b"ikke en database %d" % n * 100)
        c = Catalog(tmp_path / "library.db", None, None)
        c.close()
        c.damaged.rename(tmp_path / f"{n}.kept")                # the names have seconds in them
        assert b"%d" % n in (tmp_path / f"{n}.kept").read_bytes()


def test_it_is_told_the_next_time_if_nobody_was_told(tmp_path):
    (tmp_path / "library.db").write_bytes(b"ikke en database" * 100)
    first = Catalog(tmp_path / "library.db", None, None)
    first.close()
    second = Catalog(tmp_path / "library.db", None, None)
    assert second.damaged == first.damaged and second.damaged.exists()
    second.told_damaged()
    second.close()
    third = Catalog(tmp_path / "library.db", None, None)
    third.close()
    assert third.damaged is None


def test_leave_releases_the_connection_of_its_thread(tmp_path):
    c = Catalog(tmp_path / "library.db", None, None)
    arrived = threading.Event()

    def worker():
        c.db.execute("SELECT COUNT(*) FROM files").fetchone()
        arrived.set()
        c.leave()

    gone = threading.Thread(target=worker)
    gone.start()
    assert arrived.wait(5)
    gone.join(5)
    assert not gone.is_alive()
    assert len(c._open) == 1                                # the worker released its own connection
    c.close()
    assert not c._open


def test_the_user_is_told_about_a_damaged_library(win, monkeypatch, tmp_path):  # noqa: F811
    from ui import window
    asked, shown = [], []
    monkeypatch.setattr(window, "ask", lambda _w, title, text, *_a, **_k: asked.append(text) or True)
    monkeypatch.setattr(window.shell, "show_file", shown.append)
    c = win._library()
    c.damaged = tmp_path / "x.damaged"
    win._tell_damaged(c)
    assert str(tmp_path / "x.damaged") in asked[0] and shown == [str(tmp_path / "x.damaged")] and c.damaged is None


def test_an_export_gives_up_when_the_server_is_gone(tmp_path):
    asked = []

    class Gone:
        def asset(self, i):
            asked.append(i)
            raise NoAnswer("nei")
    done, errors = transfer.export(Gone(), [str(n) for n in range(50)], tmp_path, lambda *_a: None, threading.Event(), None, notes := [])
    assert done == 0 and len(asked) == len(errors) == config.BATCH_GIVE_UP and "47" in notes[0]


def test_an_export_that_is_stopped_in_a_file_is_no_mistake(tmp_path):
    stop = threading.Event()

    class Slow:
        def asset(self, i):
            return {"originalFileName": "a.mp4", "fileCreatedAt": "2024-05-17T12:00:00Z"}

        def download(self, _i, _path, cancel, got=None):
            cancel.set()
            return False
    assert transfer.export(Slow(), ["a", "b"], tmp_path, lambda *_a: None, stop) == (0, []) and not list(tmp_path.iterdir())


def test_other_mistakes_do_not_stop_an_export(tmp_path):
    class Odd:
        def asset(self, i):
            raise ValueError("denne")
    assert len(transfer.export(Odd(), [str(n) for n in range(9)], tmp_path, lambda *_a: None, threading.Event())[1]) == 9


def test_deleting_many_can_be_stopped(pc, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "TRASH_STEP", 2)
    paths = [write(pc.pictures / f"{n}.jpg", jpeg(40 + n, 30)) for n in range(6)]
    pc.set_modes({str(pc.pictures): "always"})
    pc.scan()
    ids = [pc.at(p) for p in paths]
    stop, seen = threading.Event(), []

    def told(n, total, _name):
        seen.append((n, total))
        if n == 3:
            stop.set()
    with pytest.raises(Halted) as e:
        pc.trash_assets(ids, told, stop)
    assert e.value.ids == ids[4:] and [Path(p).exists() for p in paths] == [False] * 4 + [True] * 2
    assert [pc.at(p) is None for p in paths] == [True] * 4 + [False] * 2


def test_old_thumbnails_are_cleared_away(app, tmp_path, monkeypatch):  # noqa: F811
    t = Thumbnails(tmp_path)
    try:
        now = time.time()

        def put(name, age, size=10):
            path = tmp_path / name[:2] / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"x" * size)
            os.utime(path, (now - age, now - age))
        put("aa11-old", 500)
        put("aa11-new", 100)
        put("aa22-only", 9000)
        put("person-aa-1", 50)
        put("person-aa-2", 60)
        put("aa33-x.12.tmp", 90000)
        put("aa44-x.12.tmp", 5)
        t.tidy()
        left = lambda: sorted(p.name for p in tmp_path.rglob("*") if p.is_file() and p.name != "swept")  # noqa: E731
        assert left() == ["aa11-new", "aa22-only", "aa44-x.12.tmp", "person-aa-1", "person-aa-2"]
        put("aa11-older", 700)
        t.tidy()
        assert "aa11-older" in left()                           # not again so soon
        (tmp_path / "swept").unlink()
        monkeypatch.setattr(config, "THUMBS_DISK", 35)
        t.tidy()
        assert left() == ["aa11-new", "aa44-x.12.tmp", "person-aa-1", "person-aa-2"]
        t.forget(["aa11"])
        t.forget_files(["aa11"])
        assert left() == ["aa44-x.12.tmp", "person-aa-1", "person-aa-2"]
    finally:
        t.stop()


def test_a_mistake_is_written_down_and_told_once(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "__stderr__", None)
    said, log = [], tmp_path / "errors.log"
    trouble.listen(log, said.append)
    for n in range(3):
        try:
            raise RuntimeError(f"feil {n}")
        except RuntimeError as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
    text = log.read_text("utf-8")
    assert len(said) == 1 and "errors.log" in said[0] and all(f"feil {n}" in text for n in range(3))
    monkeypatch.setattr(config, "LOG_MOST", 100)
    trouble.write(log, ValueError, ValueError("sist \ud800"), None)
    assert "sist" in log.read_text("utf-8") and "feil 0" not in log.read_text("utf-8")


def test_rotating_many_does_not_look_at_the_files(win, monkeypatch):  # noqa: F811
    from ui import window
    open_local(win)
    win.box.selected.update({a.id: a for a in win.box.loaded_assets()})
    asked = []
    monkeypatch.setattr(win.client, "asset", lambda i: pytest.fail("one by one"))
    monkeypatch.setattr(window, "ask_save", lambda *a, **_k: asked.append(a))
    win.turn(90)
    assert asked


def test_many_files_go_to_the_trash_with_a_sign_of_how_far(win, monkeypatch):  # noqa: F811
    from ui import window
    open_local(win)
    monkeypatch.setattr(window, "TRASH_TOLD", 2)
    monkeypatch.setattr(window, "ask", lambda *_a, **_k: True)
    some, told = win.box.loaded_assets()[:3], []
    real = win._transfer
    monkeypatch.setattr(win, "_transfer", lambda title, *a, **k: told.append(title) or real(title, *a, **k))
    win.trash(some)
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    assert told and win.client.total() == 1
    assert any("3 bilder" in t and "papirkurven på PC-en" in t for t in told)    # what is going on, and where


def test_the_bin_dialog_lets_pictures_fall_while_the_files_go(app, monkeypatch):  # noqa: F811
    """While the delete dialog is open, pictures fall into the little bin, and the falling stops with the dialog."""
    from PySide6.QtCore import Qt
    from ui import trashbin
    from ui.trashbin import TrashDialog
    monkeypatch.setattr(trashbin, "animations", lambda: True)
    dlg = TrashDialog("Flytter 3 bilder til papirkurven på PC-en …")
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert dlg._bin._falling                    # pictures are on their way down
    dlg.setLabelText("1 av 3: a.jpg")
    assert dlg._label.text() == "1 av 3: a.jpg"
    dlg.hide()
    assert not dlg._bin._timer.isActive()


def test_the_bin_stands_still_when_windows_should_show_less_motion(app, monkeypatch):  # noqa: F811
    """With the Windows animation setting off the pictures do not fall; the words and the bar still say everything."""
    from PySide6.QtCore import Qt
    from ui import trashbin
    from ui.trashbin import TrashDialog
    monkeypatch.setattr(trashbin, "animations", lambda: False)
    dlg = TrashDialog("Flytter 3 bilder til papirkurven på PC-en …")
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not dlg._bin._falling


def test_the_download_dialog_lets_pictures_fall_while_they_come(app, monkeypatch):  # noqa: F811
    """While the download dialog is open, pictures fall into the little folder, and the falling stops with the dialog."""
    from PySide6.QtCore import Qt
    from ui import busy
    from ui.busy import JobDialog
    monkeypatch.setattr(busy, "animations", lambda: True)
    dlg = JobDialog("Henter bildene …")
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert dlg._job._falling                      # pictures are on their way down
    dlg.setMaximum(3)
    dlg.setValue(1)
    assert dlg._bar.maximum() == 3 and dlg._bar.value() == 1
    dlg.setLabelText("1 av 3: a.jpg")
    assert dlg._label.text() == "1 av 3: a.jpg"
    stopped = []
    dlg.canceled.connect(lambda: stopped.append(True))
    dlg.hide()
    assert not dlg._job._timer.isActive()
    dlg.close()
    assert stopped                                 # closing the dialog is the same as pressing «Avbryt»


def test_the_download_folder_stands_still_when_windows_should_show_less_motion(app, monkeypatch):  # noqa: F811
    """With the Windows animation setting off the pictures do not fall; the words and the bar still say everything."""
    from PySide6.QtCore import Qt
    from ui import busy
    from ui.busy import JobDialog
    monkeypatch.setattr(busy, "animations", lambda: False)
    dlg = JobDialog("Henter bildene …")
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not dlg._job._falling


def test_the_pencil_dialog_writes_while_the_job_goes_on(app, monkeypatch):  # noqa: F811
    """For the jobs that work on the pictures, the pencil writes on a little card."""
    from PySide6.QtCore import Qt
    from ui import busy
    from ui.busy import JobDialog
    monkeypatch.setattr(busy, "animations", lambda: True)
    dlg = JobDialog("Redigerer …", folder=False)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    first = dlg._job._write
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert dlg._job._write != first                 # the pencil has moved along the card
    dlg.hide()
    assert not dlg._job._timer.isActive()


def test_every_name_that_is_used_is_known():
    """One that is not would first be noticed when something goes wrong, for that is where few have been."""
    here = Path(__file__).parent.parent
    for path in (*here.glob("ui/*.py"), *here.glob("core/*.py"), here / "main.py"):
        nodes = list(ast.walk(ast.parse(path.read_text("utf-8"))))
        known = {*dir(builtins), "__file__"}
        for n in nodes:
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                known |= {(a.asname or a.name).split(".")[0] for a in n.names}
            elif isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
                known.add(n.name)
            elif isinstance(n, ast.arg):
                known.add(n.arg)
            elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                known.add(n.id)
        assert not {f"{path.name}:{n.lineno}: {n.id}" for n in nodes if isinstance(n, ast.Name) and n.id not in known}


def test_an_empty_note_about_a_damaged_library_stops_nothing(tmp_path):
    from core.catalog import Catalog
    (tmp_path / "library.untold").write_text("")                # there was no room on the disk for the name
    c = Catalog(tmp_path / "library.db", None, None)
    assert c.damaged is None
    c.close()
