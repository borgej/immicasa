"""Newer versions: only the right file is put in place, and the app can always start."""

import hashlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from core import config, update
from tests.test_ui import app, win  # noqa: F401
from ui.updates import FETCHING, FOUND, READY, UpdateDialog
from version import __version__

NEW = b"MZ the new one" * 50_000


def answer(version="99.0.0", data=NEW, sha=None, name="ImmiCasa.exe", status=200):
    body = {"tag_name": "v" + version, "html_url": "https://evil.example/", "assets": [
        {"name": name, "size": len(data), "digest": "sha256:" + (sha or hashlib.sha256(data).hexdigest()),
         "browser_download_url": "https://evil.example/ImmiCasa.exe"}]}
    return lambda *_a, **_k: httpx.Response(status, json=body, request=httpx.Request("GET", "http://x"))


@pytest.fixture
def here(tmp_path, monkeypatch):
    """A program that can be replaced, and a GitHub that sends NEW."""
    exe = tmp_path / "ImmiCasa.exe"
    exe.write_bytes(b"MZ the old one")
    monkeypatch.setattr(update, "program", lambda: exe)
    monkeypatch.setattr(update.httpx, "get", answer())
    monkeypatch.setattr(update.newer, "__defaults__", (lambda *a, **k: update.httpx.get(*a, **k),))
    asked = []

    def stream(method, url, **kw):
        asked.append(url)
        return httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=NEW))).stream(method, url)
    monkeypatch.setattr(update.httpx, "stream", stream)
    return exe, asked


def test_only_a_newer_one_counts_and_never_an_address_from_outside():
    found = update.newer(answer())
    assert (found.version, found.page) == ("99.0.0", config.SOURCE + "/releases/tag/v99.0.0")
    assert found.file == config.SOURCE + "/releases/download/v99.0.0/ImmiCasa.exe"
    for other in (__version__, "0.1.0", "99.0", "99.0.0/../../x"):
        assert update.newer(answer(other)) is None
    assert update.newer(answer(status=404)) is None
    assert not update.newer(answer(name="Annet.exe")).file and not update.newer(answer(sha="1234")).file
    with pytest.raises(httpx.HTTPStatusError):
        update.newer(answer(status=500))


def test_the_new_one_is_put_in_place_and_the_old_one_leaves(here):
    exe, asked = here
    parts = []
    ready = update.fetch(update.newer(answer()), parts.append, threading.Event())
    assert parts[-1] == 1 and exe.read_bytes() == b"MZ the old one" and asked[0].startswith(config.SOURCE)
    update.put_in_place(ready)
    assert exe.read_bytes() == NEW and len(list(exe.parent.glob("ImmiCasa.old-*.exe"))) == 1
    (left := exe.with_name("ImmiCasa.new-1.part")).write_bytes(b"x")
    (now := exe.with_name("ImmiCasa.new-2.part")).write_bytes(b"x")
    os.utime(left, (time.time() - 2 * config.UPDATE_LEFT,) * 2)
    update.tidy()
    assert {p.name for p in exe.parent.iterdir()} == {exe.name, now.name}


@pytest.mark.parametrize("sha, weight", [("0" * 64, len(NEW)), (None, len(NEW) - 5), (None, len(NEW) + 5)])
def test_a_wrong_file_is_thrown_away(here, sha, weight):
    exe, _asked = here
    release = update.Release("99.0.0", "", config.SOURCE, weight, sha or hashlib.sha256(NEW).hexdigest())
    with pytest.raises(ValueError):
        update.fetch(release, lambda _p: None, threading.Event())
    assert [p.name for p in exe.parent.iterdir()] == [exe.name] and exe.read_bytes() == b"MZ the old one"


def test_the_old_one_comes_back_when_the_new_one_cannot_take_its_place(here, monkeypatch):
    exe, _asked = here
    (ready := exe.with_name("ImmiCasa.new-1.exe")).write_bytes(NEW)
    monkeypatch.setattr(config, "UPDATE_PAUSE", 0)
    real = Path.rename
    monkeypatch.setattr(Path, "rename", lambda self, to: (_ for _ in ()).throw(OSError("no")) if self == ready else real(self, to))
    assert not update.put_in_place(ready)
    assert exe.read_bytes() == b"MZ the old one" and ready.exists() and len(list(exe.parent.iterdir())) == 2


def test_the_file_is_left_alone_while_another_window_uses_it(here):
    exe, asked = here
    release = update.newer(answer())
    ready = update.fetch(release, lambda _p: None, threading.Event())
    name = "ImmiCasa-" + hashlib.sha256(str(exe).casefold().encode()).hexdigest()[:24]
    other = subprocess.Popen([sys.executable, "-c", "import ctypes; k = ctypes.windll.kernel32; k.CreateMutexW(None, False, '"
                              + name + "'); print('on', flush=True); input()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        other.stdout.readline()
        update.take_part()
        assert not update.put_in_place(ready) and exe.read_bytes() == b"MZ the old one"
    finally:
        other.communicate(b"\n")
    assert update.fetch(release, lambda _p: None, threading.Event()) == ready and len(asked) == 1       # not once more
    assert update.put_in_place(ready) and exe.read_bytes() == NEW


def test_the_button_the_window_and_starting_again(win, here, monkeypatch):  # noqa: F811
    exe, _asked = here
    assert win.b_update.isHidden()
    win.look_for_update()
    win.until(lambda: win.updates.state == FOUND)
    assert not win.b_update.isHidden() and exe.read_bytes() != NEW
    seen = []

    def use(dialog):
        seen.append(dialog.words.text())
        dialog.go.click()
        assert win.updates.state == FETCHING and dialog.go.isHidden()
        win.until(lambda: win.updates.state == READY)
        assert "hentet" in dialog.words.text() and win.updates.ready.read_bytes() == NEW and exe.read_bytes() != NEW
        dialog.go.click()
        return dialog.result()
    monkeypatch.setattr(UpdateDialog, "exec", use)
    closed = []
    monkeypatch.setattr(win, "close", lambda: closed.append(True))
    win._update()
    assert closed and win._restart and __version__ in seen[0]


def test_what_goes_wrong_is_said_and_can_be_tried_again(win, here, monkeypatch):  # noqa: F811
    exe, _asked = here
    win.updates.look()
    win.until(lambda: win.updates.state == FOUND)
    monkeypatch.setattr(update, "fetch", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "no")))
    win.updates.fetch()
    win.until(lambda: win.updates.problem)
    dialog = UpdateDialog(win, win.updates)
    assert win.updates.state == FOUND and not dialog.problem.isHidden() and not dialog.go.isHidden() and "nedlastingssiden" in dialog.go.text().replace("&", "") and exe.read_bytes() == b"MZ the old one"
    dialog.deleteLater()


def test_by_itself_only_when_the_user_has_said_so(win, here, monkeypatch):  # noqa: F811
    exe, _asked = here
    looked = []
    monkeypatch.setattr(update, "newer", lambda: looked.append(1) or update.Release("99.0.0", "", config.SOURCE, len(NEW), hashlib.sha256(NEW).hexdigest()))
    win.conf["updates"], win.conf["updates_auto"] = False, True
    win.look_for_update()
    assert not win.updates._asking and not looked
    win.conf["updates"] = True
    win.look_for_update()
    win.until(lambda: win.updates.state == READY)
    assert win.updates.ready.read_bytes() == NEW and not win.again and "neste gang" in win._toast.property("whole")


def test_from_its_source_only_the_page_is_offered(win, here, monkeypatch):  # noqa: F811
    monkeypatch.setattr(update, "program", lambda: None)
    opened = []
    monkeypatch.setattr("ui.updates.QDesktopServices.openUrl", lambda url: opened.append(url.toString()))
    win.updates.look(auto=True)
    win.until(lambda: win.updates.state == FOUND)
    dialog = UpdateDialog(win, win.updates)
    dialog.go.click()
    assert opened == [config.SOURCE + "/releases/tag/v99.0.0"] and win.updates.state == FOUND
    dialog.deleteLater()


def test_starting_again_is_forgotten_when_the_user_stays(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win.viewer, "may_close", lambda _again: False)
    win.pages.setCurrentWidget(win.viewer)
    win._restart = True
    assert not win.close() and win.again        # it may still be saving
    assert not win.close() and not win.again    # but this time the user only wanted to close


def test_an_answer_that_comes_late_changes_nothing(win, here):  # noqa: F811
    win.updates.look()
    win.until(lambda: win.updates.state == FOUND)
    win.updates.look()
    win.updates.fetch()
    win.until(lambda: win.updates.state == READY and not win.updates._asking)
    assert win.updates.state == READY and win.updates.ready
