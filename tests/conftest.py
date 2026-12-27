"""No test may touch the settings, the library or the keys of whoever runs them. This comes before all else: a window that is
closed after a test has put its own folder back would otherwise write in the real one, and the address of the server is lost."""

import atexit
import os
import shutil
import sys
import tempfile

import pytest

HOME = tempfile.mkdtemp(prefix="immicasa_test_")
os.environ["IMMICHASA_HOME"] = HOME
atexit.register(shutil.rmtree, HOME, True)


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
def no_real_releases(monkeypatch):
    from core import config
    monkeypatch.setattr(config, "RELEASES", "http://127.0.0.1:9/latest")


@pytest.fixture(autouse=True)
def no_real_registry(monkeypatch):
    """Windows is never told anything by a test. tests/test_opener.py has a key of its own."""
    from core import opener
    for name in ("HOME", "LISTED", "CLASSES"):
        monkeypatch.setattr(opener, name, rf"Software\ImmiCasa-no-test\{name}")
