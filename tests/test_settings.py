import json

import pytest

from core import settings


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    monkeypatch.setattr(settings, "SAVE_TRIES", (0,))
    monkeypatch.setattr(settings, "_known", {})
    return tmp_path


def test_an_older_window_does_not_take_away_the_server(home):
    old = settings.load()
    began = dict(settings._known)
    new = settings.load()
    new["server"], new["source"] = "http://immich.test", "immich"
    assert settings.save(new)
    settings._known.clear()
    settings._known.update(began)               # the older window, which knows nothing of it
    old["volume"] = 30
    assert settings.save(old)
    now = settings.load()
    assert (now["server"], now["source"], now["volume"]) == ("http://immich.test", "immich", 30)


def test_settings_of_a_newer_version_are_kept(home):
    (home / "settings.json").write_text(json.dumps({"server": "http://immich.test", "later": 1}))
    conf = settings.load()
    conf["volume"] = 5
    settings.save(conf)
    assert json.loads((home / "settings.json").read_text())["later"] == 1


@pytest.mark.parametrize("damage", ("", "{", "[]", None))
def test_a_lost_or_damaged_file_comes_back_from_the_copy(home, damage):
    settings.save(settings.load() | {"server": "http://immich.test"})
    path = home / "settings.json"
    path.unlink() if damage is None else path.write_text(damage)
    conf = settings.load()
    assert conf["server"] == "http://immich.test"
    conf["volume"] = 7
    settings.save(conf)
    assert settings.load()["server"] == "http://immich.test" and not list(home.glob("*.tmp"))
