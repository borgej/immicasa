"""What the app keeps on the PC: how much it is, and clearing the thumbnails."""

import os

from core.storage import measure
from test_local import jpeg, pc, write  # noqa: F401
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui import storage_page
from ui.settings_dialog import PAGES, SettingsDialog


def test_each_kind_is_counted_once(tmp_path):
    for name, size in (("thumbs/ab/x-1", 10), ("thumbs/swept", 1), ("library.db", 100), ("library.db-wal", 20), ("library-2026.damaged", 7), ("content/a/b/m", 300),
                       ("settings.json", 5), ("else/x", 2)):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x" * size)
    sizes = measure(tmp_path)
    assert sizes == {"thumbs": 11, "library": 127, "content": 300, "faces": 0, "text": 0, "map": 0, "program": 0, "rest": 7}
    assert not any(measure(tmp_path / "not there").values())


def made(win) -> None:  # noqa: F811
    open_local(win)
    thumbs, assets = win.thumbs, win.box.loaded_assets()
    thumbs.want([(a.cache_key, "asset", a.id) for a in assets], replace=False)
    # none may still be on its way in: it would be put on the disk after they were cleared
    win.until(lambda: all(a.cache_key in thumbs._memory for a in assets) and not (thumbs._queue or thumbs._extra or thumbs._busy))
    for a in assets:
        assert not thumbs.fetch(win.client, a.cache_key, "asset", a.id).isNull()
    assert any(win.thumbs._dir.glob("*/*-*"))


def test_the_thumbnails_are_cleared(win, monkeypatch):  # noqa: F811
    made(win)
    pictures = {p: p.read_bytes() for p in win.pictures.rglob("*.jpg")}
    dialog = SettingsDialog(win, win.conf)
    page = dialog.storage
    assert not page._asked                      # nothing is counted until somebody looks
    dialog.index.setCurrentRow([name for name, *_ in PAGES].index("data"))
    page.count()
    win.until(page.b_clear.isEnabled)
    assert page.where.text() == str(win.thumbs._dir.parent) and "i alt" in page.total.text()
    assert page.rows["faces"][0].isHidden() and not page.rows["library"][0].isHidden()
    other = win.thumbs._dir / "ab" / "holiday.txt"               # somebody else's
    other.parent.mkdir(exist_ok=True)
    other.write_text("x")
    monkeypatch.setattr(storage_page, "ask", lambda *_a, **_k: False)
    page.b_clear.click()
    assert any(win.thumbs._dir.glob("*/*-*")) and page.b_clear.isEnabled()
    shown = dict(win.thumbs._memory)
    monkeypatch.setattr(storage_page, "ask", lambda *_a, **_k: True)
    page.b_clear.click()
    assert not page.b_clear.isEnabled()
    win.until(lambda: not any(win.thumbs._dir.glob("*/*-*")) and page.rows["thumbs"][0].text() == "1 kB")
    assert other.exists()
    other.unlink()
    page.count()
    win.until(lambda: page.rows["thumbs"][0].text() == "Tomt")
    assert not any(win.thumbs._dir.glob("*/*")) and not page.b_clear.isEnabled() and not win.thumbs.clearing
    assert shown.keys() <= win.thumbs._memory.keys() and pictures == {p: p.read_bytes() for p in win.pictures.rglob("*.jpg")}
    asset = win.box.loaded_assets()[0]          # and it is made again
    assert not win.thumbs.fetch(win.client, asset.cache_key, "asset", asset.id).isNull() and any(win.thumbs._dir.glob("*/*-*"))
    dialog.done(0)


def test_a_thumbnail_in_use_is_left_and_the_settings_may_be_closed(win, monkeypatch):  # noqa: F811
    made(win)
    held, said = next(win.thumbs._dir.glob("*/*-*")), []
    real = os.unlink

    def unlink(path, *a, **k):
        if str(path) == str(held):
            raise PermissionError
        real(path, *a, **k)
    monkeypatch.setattr(os, "unlink", unlink)
    monkeypatch.setattr(storage_page, "ask", lambda *_a, **_k: True)
    monkeypatch.setattr(win, "toast", lambda text, *_a, **_k: said.append(text))
    page = storage_page.StoragePage(win)
    page.clear()
    page.deleteLater()
    later = storage_page.StoragePage(win)       # opened again: it follows what the first one began
    win.until(lambda: said and later.b_clear.isEnabled())
    assert said == ["1 miniatyr kunne ikke slettes."] and "kB" in later.rows["thumbs"][0].text() and held.exists() and not win.thumbs.clearing


def test_what_goes_wrong_is_said(win, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(storage_page, "ask", lambda *_a, **_k: True)
    monkeypatch.setattr(win, "toast", lambda text, *_a, **_k: said.append(text))

    def closed():
        raise PermissionError(13, "no")
    monkeypatch.setattr(win.thumbs, "clear", closed)
    page = storage_page.StoragePage(win)
    page.clear()
    win.until(lambda: said and "i alt" in page.total.text())
    assert "Tømmer" not in page.rows["thumbs"][0].text()
    page.deleteLater()
