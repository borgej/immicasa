"""A picture opened from Explorer: a window with that folder only."""

import os
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ui.window as window_module
from core import loose
from core.catalog import ALWAYS
from test_ui import app  # noqa: F401 (a fixture)
from test_ui_local import picture, win  # noqa: F401 (a fixture)


@pytest.fixture
def look(win, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    for n in (1, 2, 10):
        picture(win.pictures / "Ute" / f"bilde {n}.png")
    picture(win.pictures / "Ute" / "Under" / "x.png")
    return win


def names(w):
    return [w.client.name_of(a.id) for s in w.box.view_data.sections for a in s.assets]


def test_the_rest_of_the_folder_and_no_library(look):
    w, v = look, look.viewer
    w.look_at(str(w.pictures / "Ute" / "bilde 2.png"))
    w.until(lambda: w.box.view_data and w.box.view_data.total == 3 and v._plain is not None)
    assert names(w) == ["bilde 1.png", "bilde 2.png", "bilde 10.png"] and v.pos == (0, 1)      # as Explorer has them
    assert w.pages.currentWidget() is v and v.b_star.isHidden() and v.caption_box.isHidden() and v.b_label.isHidden()
    v.step(1)
    assert w.client.name_of(v.asset.id) == "bilde 10.png"
    w.star([v.asset])
    w.label([v.asset])
    assert not w.client.db.execute("SELECT 1 FROM marks").fetchone()
    assert not (Path(os.environ["IMMICHASA_HOME"]) / "library.db").exists()
    was, room = w.conf["window"], w.client.room
    w.filter_colours()                          # there are none to choose from here
    w.refresh()
    assert w.isVisible() and not w.finder.running
    v.go_back()
    assert not w.isVisible() and not room.exists() and w.conf["window"] == was


def test_what_is_deleted_or_added_meanwhile(look):
    w, v = look, look.viewer
    w.look_at(str(w.pictures / "Ute" / "bilde 2.png"))
    w.until(lambda: w.box.view_data and w.box.view_data.total == 3 and v._plain is not None)
    picture(w.pictures / "Ute" / "bilde 3.png")

    def removed():                              # it may be read for the strip just now
        try:
            os.remove(w.pictures / "Ute" / "bilde 1.png")
        except PermissionError:
            return False
        return True
    w.until(removed)
    w.reload()
    w.until(lambda: names(w) == ["bilde 2.png", "bilde 3.png", "bilde 10.png"])
    assert v.pos == (0, 0) and w.client.name_of(v.asset.id) == "bilde 2.png"
    w.trash([v.asset])
    w.until(lambda: w.client.name_of(v.asset.id) == "bilde 3.png")
    assert [os.path.basename(p) for p in w.binned] == ["bilde 2.png"]


def test_the_original_is_found_again_later(tmp_path):
    """What was edited in a folder outside the library can be brought back, also when the folder is opened anew."""
    file, library = tmp_path / "Ute" / "a.png", tmp_path / "library.db"
    picture(file)
    before = file.read_bytes()
    picture(tmp_path / "ny.png", 0xff112233)
    c = loose.open_for(str(file), library, None, lambda p: True)
    c.replace(c.at(str(file)), (tmp_path / "ny.png").read_bytes())
    c.end()
    assert library.exists() and file.read_bytes() != before
    c = loose.open_for(str(file), library, None, lambda p: True)
    c.bring_back(c.at(str(file)))
    c.end()
    assert file.read_bytes() == before


def test_nothing_is_saved_when_the_original_cannot_be_noted(tmp_path, monkeypatch):
    file = tmp_path / "Ute" / "a.png"
    picture(file)
    before = file.read_bytes()
    c = loose.open_for(str(file), tmp_path / "library.db", None, lambda p: True)
    monkeypatch.setattr(c, "library", tmp_path)                 # a folder is no database
    with pytest.raises(sqlite3.Error):
        c.replace(c.at(str(file)), b"new")
    c.end()
    assert file.read_bytes() == before


def test_the_file_asked_for_stays_whatever_it_is_called(tmp_path):
    file = tmp_path / "Ute" / ".skjult.jfif"
    picture(tmp_path / "Ute" / "b.png")
    file.write_bytes((tmp_path / "Ute" / "b.png").read_bytes())
    c = loose.open_for(str(file), tmp_path / "library.db", None, lambda p: True)
    c.read(threading.Event())
    assert len(c.known(str(tmp_path / "Ute"))) == 2
    c.end()


def test_a_folder_in_the_library_keeps_its_stars(look):
    w, v = look, look.viewer
    c = w._library()
    c.set_modes({str(w.pictures): ALWAYS})
    w.open_source("local")
    w.until(lambda: not w.finder.running and w.box.view_data and w.box.view_data.total == 8)
    w.client = w.catalog = None
    w.look_at(str(w.pictures / "Ute" / "bilde 10.png"))
    w.until(lambda: w.client and v.asset and w.client.name_of(v.asset.id) == "bilde 10.png")
    assert not w.client.is_loose and names(w) == ["bilde 1.png", "bilde 2.png", "bilde 10.png"] and not v.b_star.isHidden()
    w.star([v.asset])
    w.until(lambda: c.db.execute("SELECT COUNT(*) FROM marks WHERE star").fetchone()[0] == 1)


def test_a_file_that_is_gone(look, monkeypatch):
    said, closed = [], []
    monkeypatch.setattr(window_module.Message, "warning", lambda *a: said.append(a[-1]))
    look.close = lambda: closed.append(True)
    look.look_at(str(look.pictures / "Ute" / "borte.png"))
    look.until(lambda: closed)
    assert "borte.png" in said[0] and not list(Path(tempfile.gettempdir()).glob(loose.NAME + "*"))
