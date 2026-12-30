"""No test may touch the settings, the library or the keys of whoever runs them. This comes before all else: a window that is
closed after a test has put its own folder back would otherwise write in the real one, and the address of the server is lost."""

import atexit
import ctypes
import os
import shutil
import sys
import tempfile

import pytest

HOME = tempfile.mkdtemp(prefix="immicasa_test_")
os.environ["IMMICHASA_HOME"] = HOME
atexit.register(shutil.rmtree, HOME, True)


def desktop_of_its_own() -> None:
    """The windows of the tests cannot be seen, but Windows gives them the keyboard now and then, and then what somebody writes in
    another program ends up in a test. On another desktop they never meet. Before the first window; nobody writes on a runner."""
    if sys.platform != "win32" or os.environ.get("CI"):
        return
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = ctypes.c_void_p
    there = user.CreateDesktopW(f"immicasa_test_{os.getpid()}", None, None, 0, 0x10000000, None)      # GENERIC_ALL. It goes with the program
    if not there or not user.SetThreadDesktop(ctypes.c_void_p(there)):
        raise OSError(ctypes.get_last_error(), "no desktop for the tests")


desktop_of_its_own()


@pytest.fixture(autouse=True)
def no_real_keys(monkeypatch):
    from core import credentials
    kept: dict[str, str] = {}
    monkeypatch.setattr(credentials, "save_key", kept.__setitem__)
    monkeypatch.setattr(credentials, "load_key", kept.get)
    monkeypatch.setattr(credentials, "delete_key", lambda server: kept.pop(server, None))


@pytest.fixture(autouse=True)
def no_real_maps(monkeypatch):
    from core import config
    monkeypatch.setattr(config, "MAP_TILES", "http://127.0.0.1:9/{z}/{x}/{y}.png")
    monkeypatch.setattr(config, "MAP_SEARCH", "http://127.0.0.1:9/search")


@pytest.fixture(autouse=True)
def no_real_server(monkeypatch):
    from core import api
    monkeypatch.setattr(api, "answers", lambda _server: True)
    if window := sys.modules.get("ui.window"):
        monkeypatch.setattr(window, "answers", lambda _server: True)


@pytest.fixture(autouse=True)
def no_question_at_the_first_start(monkeypatch):
    """It would wait for an answer, and yes is a download. Those who test it answer themselves."""
    if first := sys.modules.get("ui.first"):
        monkeypatch.setattr(first.FirstDialog, "exec", lambda self: 0)


@pytest.fixture(autouse=True)
def no_real_releases(monkeypatch):
    from core import config
    monkeypatch.setattr(config, "RELEASES", "http://127.0.0.1:9/latest")


@pytest.fixture(autouse=True)
def no_real_registry(monkeypatch):
    """Windows is never told anything by a test. tests/test_opener.py has a key of its own."""
    from core import opener
    for name in ("HOME", "LISTED", "CLASSES"):
        monkeypatch.setattr(opener, name, rf"Software\ImmiCasa-no-test\{name}")

