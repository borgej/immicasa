"""Being a program for pictures in Windows. The registry is only touched below a key of its own."""

import os
import sys
import uuid

import pytest

from core import config, opener


@pytest.fixture
def keys(monkeypatch, tmp_path):
    own = rf"Software\ImmiCasa-test-{uuid.uuid4().hex}"
    for name in ("HOME", "LISTED", "CLASSES"):
        monkeypatch.setattr(opener, name, rf"{own}\{name}")
    monkeypatch.setattr(opener, "_tell", lambda: None)
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path / "home"))
    yield own
    opener._drop(own)
    assert not opener._read(own + r"\LISTED", "ImmiCasa")


@pytest.fixture
def single(monkeypatch, tmp_path):
    inside = tmp_path / "inside"
    (inside / "ui").mkdir(parents=True)
    (inside / opener.QUICK).write_bytes(b"program")
    (inside / "ui" / "norsk.qm").write_bytes(b"words")
    monkeypatch.setattr(sys, "_MEIPASS", str(inside), raising=False)
    return inside


def test_windows_is_told_and_forgets_again(keys, single):
    assert not opener.registered()
    opener.turn_on()
    program = opener.quick()
    assert program.read_bytes() == b"program" and (program.parent / "_internal" / "ui" / "norsk.qm").exists()
    assert not (program.parent / "_internal" / opener.QUICK).exists()
    assert opener.registered() and opener._command() == f'"{program}" "%1"'
    about = opener._read(opener.LISTED, "ImmiCasa")
    assert {s: opener._read(about + r"\FileAssociations", s) for s in config.PICKED} == dict.fromkeys(config.PICKED, opener.KIND)
    opener.unregister()
    assert not opener.registered() and not opener._read(opener.LISTED, "ImmiCasa") and not program.exists()


def test_a_new_version_takes_over_and_an_old_one_does_not(keys, single, monkeypatch):
    opener.keep_up()
    assert not opener.registered() and not opener._programs().exists()     # never of its own accord
    monkeypatch.setattr(opener, "__version__", "0.34.0")
    opener.turn_on()
    old = opener.quick()
    monkeypatch.setattr(opener, "__version__", "0.35.0")
    opener.keep_up()
    assert str(opener.quick()) in opener._command() and opener.quick().exists() and not old.parent.exists()
    monkeypatch.setattr(opener, "__version__", "0.34.0")
    command = opener._command()
    opener.keep_up()
    assert opener._command() == command


def test_nothing_half_done_is_left(keys, single, monkeypatch):
    monkeypatch.setattr(opener.shutil, "copy2", lambda *_a: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        opener.turn_on()
    assert not opener.registered() and os.listdir(opener._programs()) == []


def test_from_its_source_the_app_itself_is_named(keys):
    opener.turn_on()
    assert opener._command().startswith(f'"{sys.executable}"')
