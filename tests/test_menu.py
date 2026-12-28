"""The menu of an open picture, and what it does with the files."""

import os
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent, QKeySequence
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))

from core.rename import moved
from core.scanner import covers
from test_ui import app, viewing  # noqa: F401 (a fixture)
from test_ui import win as cloud  # noqa: F401 (a fixture)
from test_ui_local import open_local, win  # noqa: F401 (a fixture)
from ui import window as window_module


def menu_of(w, monkeypatch, choose="") -> dict:
    """The texts in the menu and whether they can be chosen. choose: the beginning of the one that is, without its letter."""
    seen = {}

    def exec_(self, _pos):
        for a in self.actions():
            if not a.isSeparator():
                seen[a.text().replace("&", "").split("\t")[0]] = a.isEnabled()
        keys = [QKeySequence.mnemonic(a.text()).toString() for a in self.actions() if not a.isSeparator()]
        assert all(keys) and len(set(keys)) == len(keys), keys
        assert not any(a.icon().isNull() for a in self.actions() if not a.isSeparator())
        if choose:
            next(a for a in self.actions() if a.text().replace("&", "").startswith(choose)).trigger()
    monkeypatch.setattr("ui.viewer.Menu.exec", exec_)
    v = w.viewer
    v.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, v.canvas.mapTo(v, v.canvas.target().center().toPoint()), QPoint()))
    return seen


def opened(w, at=(0, 0)):
    open_local(w)
    w.box.go_to(at)
    w._open_viewer()
    w.until(lambda: w.viewer._plain is not None and w.viewer.info)
    return w.viewer


def test_all_that_can_be_done_with_a_file(win, monkeypatch):  # noqa: F811
    v = opened(win)
    there = menu_of(win, monkeypatch)
    assert list(there) == ["Fullskjerm", "Lysbilder herfra", "Hele bildet", "Faktisk størrelse (100 %)", "Beskjær", "Roter mot venstre", "Roter mot høyre", "Kopier",
                           "Eksporter …", "Legg i album …", "Skriv ut …", "Flytt til mappe …", "Gi nytt navn …", "Endre dato …", "Papirkurv", "Åpne med …", "Vis i Utforsker",
                           "Egenskaper", "Finn like bilder", "Samme dag hvert år"]
    assert not there["Hele bildet"] and all(on for text, on in there.items() if text != "Hele bildet")
    menu_of(win, monkeypatch, "Faktisk")
    assert v.canvas.scale == pytest.approx(v.canvas.real) and v.canvas.real != 1
    assert menu_of(win, monkeypatch, "Hele")["Hele bildet"] and v.canvas.scale == 1
    menu_of(win, monkeypatch, "Beskjær")
    win.until(lambda: v.editing and v.canvas.crop is not None)


def test_in_immich_nothing_is_about_files(cloud, monkeypatch):  # noqa: F811
    viewing(cloud)
    there = menu_of(cloud, monkeypatch)
    assert not {"Flytt til mappe …", "Gi nytt navn …", "Åpne med …", "Vis i Utforsker", "Egenskaper"} & set(there)
    assert {"Kopier", "Eksporter …", "Legg i album …", "Flytt til låst mappe …", "Fullskjerm"} <= set(there)


def test_windows_is_asked_about_the_file(win, monkeypatch):  # noqa: F811
    v, asked = opened(win), []
    monkeypatch.setattr(window_module.shell, "open_with", lambda path: asked.append(("open", path)))
    monkeypatch.setattr(window_module.shell, "properties", lambda path, _window: asked.append(("properties", path)))
    path = win.client.path(v.asset.id)
    menu_of(win, monkeypatch, "Åpne")
    menu_of(win, monkeypatch, "Egenskaper")
    assert asked == [("open", path), ("properties", path)]


def test_a_picture_is_copied(win, monkeypatch):  # noqa: F811
    v, held = opened(win), []
    monkeypatch.setattr(window_module.QApplication, "clipboard", lambda: type("Clip", (), {"setMimeData": staticmethod(held.append)}))
    QTest.keyClick(v, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    win.until(lambda: held)
    assert held[0].urls()[0].toLocalFile() == Path(win.client.path(v.asset.id)).as_posix() and held[0].hasImage()
    win._close_viewer()
    win.copy(win.box.loaded_assets())
    win.until(lambda: len(held) == 2)
    assert len(held[1].urls()) == 4 and not held[1].hasImage()


def to_folder(monkeypatch, folder) -> None:
    monkeypatch.setattr(window_module.QFileDialog, "getExistingDirectory", lambda *_a: str(folder))


def test_a_file_is_moved_and_back(win, monkeypatch):  # noqa: F811
    v = opened(win)
    c, old = win.client, win.client.path(v.asset.id)
    c.update_assets([v.asset.id], isFavorite=True)
    target = win.pictures / "Nye"
    target.mkdir()
    to_folder(monkeypatch, target)
    menu_of(win, monkeypatch, "Flytt")
    win.until(lambda: "Flyttet 1 fil til «Nye»" in win._toast.text())
    new = str(target / Path(old).name)
    assert os.path.exists(new) and not os.path.exists(old) and c.asset(c.at(new))["isFavorite"] and c.total() == 4
    for p in Path(old).parent.iterdir():
        p.rename(target / ("x" + p.name))
    Path(old).parent.rmdir()                                    # it is made again
    win.regret()
    win.until(lambda: "tilbake der den var" in win._toast.text())
    assert os.path.exists(old) and not os.path.exists(new) and c.asset(c.at(old))["isFavorite"]


def test_a_file_is_not_moved_out_of_the_library(win, monkeypatch, tmp_path):  # noqa: F811
    v = opened(win)
    old, away = win.client.path(v.asset.id), tmp_path / "utenfor"
    away.mkdir()
    said = []
    win.toast = lambda text, *_a, **_k: said.append(text)
    to_folder(monkeypatch, away)
    win.move_files([v.asset])
    to_folder(monkeypatch, Path(old).parent)
    win.move_files([v.asset])
    assert "ikke med i biblioteket" in said[0] and "fra før" in said[1] and os.path.exists(old)
    for name in ("mer", ".thumbs"):
        (win.pictures / "Ferie" / name).mkdir()
    (win.pictures / "Annet").mkdir()
    assert not covers(win.client, str(win.pictures / "Ferie" / ".thumbs"))       # the search does not look there
    assert covers(win.client, str(win.pictures / "Ferie" / "mer")) and not covers(win.client, "Q:\\")
    win.client.set_modes({str(win.pictures): "always", str(win.pictures / "Ferie"): "never"})
    assert not covers(win.client, str(win.pictures / "Ferie" / "mer")) and covers(win.client, str(win.pictures / "Annet"))


def test_a_taken_name_gets_a_number(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for folder, names in ((a, ("x.jpg", "Y.JPG", "z.jpg")), (b, ("X.jpg", "x (2).jpg", "y.xmp"))):
        folder.mkdir()
        for n in names:
            (folder / n).write_bytes(b"1")
    assert [Path(p).name for p in moved([str(a / n) for n in ("x.jpg", "Y.JPG", "z.jpg")], str(b))] == ["x (3).jpg", "Y (2).JPG", "z.jpg"]
    with pytest.raises(FileNotFoundError):
        moved([str(a / "x.jpg")], str(tmp_path / "borte"))


def test_two_with_the_same_name_from_two_folders(tmp_path):
    for n in "ab":
        (tmp_path / n).mkdir()
        (tmp_path / n / "x.jpg").write_bytes(b"1")
    (tmp_path / "c").mkdir()
    names = [Path(p).name for p in moved([str(tmp_path / n / "x.jpg") for n in "ab"], str(tmp_path / "c"))]
    assert names == ["x.jpg", "x (2).jpg"]


def test_notes_and_pairs_keep_to_their_own(tmp_path):
    for n in "abc":
        (tmp_path / n).mkdir()
    for f in ("a/i.jpg", "a/i.xmp", "a/i.cr2", "b/i.png", "b/i.xmp", "a/n.jpg", "c/n.jpg.xmp"):
        (tmp_path / f).write_bytes(b"1")
    names = [Path(p).name for p in moved([str(tmp_path / f) for f in ("a/i.jpg", "b/i.png", "a/i.cr2", "a/n.jpg")], str(tmp_path / "c"))]
    assert names == ["i.jpg", "i (2).png", "i.cr2", "n (2).jpg"]


def test_what_was_copied_later_stays(win, monkeypatch):  # noqa: F811
    v, held = opened(win), []
    monkeypatch.setattr(window_module.QApplication, "clipboard", lambda: type("Clip", (), {"setMimeData": staticmethod(held.append)}))
    waiting = []
    monkeypatch.setattr(win.tasks, "run", lambda fn, done=None, failed=None, *_a, **_k: waiting.append((fn, done)))
    win.copy([v.asset])
    win._clip_changed()                                         # in another program
    fn, done = waiting.pop(0)
    done(fn())
    assert not held
    monkeypatch.setattr(window_module, "IN_CLOUD", 0xFFFFFFFF)
    win.copy([v.asset])
    fn, done = waiting.pop(0)
    done(fn())
    assert held[0].hasUrls() and not held[0].hasImage()         # nothing was read


def test_a_file_that_is_gone_says_so(win, monkeypatch):  # noqa: F811
    v, said = opened(win), []
    win.toast = lambda text, *_a, **_k: said.append(text)
    gone = type(v.asset)("borte", v.asset.taken)
    win._from_menu("open", gone)
    win.move_files([gone])
    assert len(said) == 2 and "ikke lenger" in said[1]
