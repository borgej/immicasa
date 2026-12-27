"""Without a server, nothing in the app speaks of Immich."""

import pytest

from core import credentials, settings
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, win  # noqa: F401
from ui import window as window_module
from ui.settings_dialog import SettingsDialog


def shown(menu) -> str:
    return " ".join(a.text().replace("&", "") for a in menu.actions() if a.isVisible())


def menus(win, monkeypatch) -> str:
    seen = []
    monkeypatch.setattr(window_module.Menu, "exec", lambda self, *_a: seen.append(shown(self)))
    win._context_menu(None)
    win._source_menu(("timeline", "x", {"folder": str(win.pictures)}), None)
    return " ".join(seen)


def test_only_the_pc_until_a_server_is_added(win, monkeypatch):  # noqa: F811
    win.conf["server"] = ""
    open_local(win)
    win.box.select_all()
    said = menus(win, monkeypatch)
    assert "Immich" not in said and "Utforsker" in said
    assert not win.switch.buttons["immich"].isVisible() and win.switch.buttons["local"].isVisible() and win.b_upload.isHidden()
    assert not win.b_lock.isVisible() and not win.b_import.isVisible()
    dialog = SettingsDialog(win, win.conf)
    assert dialog.faces_immich.isHidden() and dialog.b_forget.isHidden() and "Legg til" in dialog.b_server.text()
    dialog.deleteLater()
    win.conf["server"] = "http://immich.test"
    win._show_source()
    assert win.switch.buttons["immich"].isVisible() and not win.b_upload.isHidden()
    assert menus(win, monkeypatch).count("Finnes det i Immich?") == 2


def test_the_server_is_added_from_the_settings(win, monkeypatch):  # noqa: F811
    win.conf["server"] = ""
    asked = []
    monkeypatch.setattr(win, "ask_connection", lambda: asked.append(True))

    def use(dialog):
        dialog.loop.setChecked(True)
        dialog.b_server.click()
        return dialog.result()
    monkeypatch.setattr(window_module.SettingsDialog, "exec", use)
    win.open_settings()
    win.until(lambda: asked)
    assert win.conf["loop"]                     # the rest is saved as well


@pytest.mark.parametrize("yes", [False, True])
def test_a_server_is_removed_and_the_pc_takes_over(win, monkeypatch, yes):  # noqa: F811
    open_local(win)
    gone = []
    monkeypatch.setattr(credentials, "delete_key", gone.append)
    win.connect_to("http://immich.test", "k", remember=True)
    win.until(lambda: win._online and win.box.loaded_assets())
    monkeypatch.setattr(window_module, "ask", lambda *_a, **_: yes)
    win.forget_server()
    if not yes:
        assert win.conf["server"] and win.immich and not gone
        return
    win.until(lambda: win.local and len(win.box.loaded_assets()) == 4)
    assert not win.has_immich and win.immich is None and gone == ["http://immich.test"]
    assert settings.load()["server"] == "" and settings.load()["read_only"] and not win.switch.buttons["immich"].isVisible()


def test_saying_no_to_the_connection_leaves_the_pc(win, monkeypatch):  # noqa: F811
    win.conf["server"] = ""
    monkeypatch.setattr(window_module.ConnectDialog, "exec", lambda _self: 0)
    win.open_source("immich")
    assert win.switch.buttons["local"].isVisible() and not win.switch.buttons["immich"].isVisible() and not win.has_immich


@pytest.mark.parametrize("problem, there, words", [(None, True, "Koblet til http://immich.test."), ("nede", False, "Ikke koblet til http://immich.test: nede"),
                                                   ("key", False, "API-nøkkelen mangler")])
def test_the_settings_say_whether_immich_can_be_used(win, monkeypatch, problem, there, words):  # noqa: F811
    from core.api import NoAnswer
    win.conf["server"], win.immich = "http://immich.test", None
    monkeypatch.setattr(credentials, "load_key", lambda server: "" if problem == "key" else "k")

    class Client:
        def __init__(self, server, key, read_only):
            assert read_only

        def me(self):
            if problem:
                raise NoAnswer(problem)
    monkeypatch.setattr(window_module, "ImmichClient", Client)
    seen = []

    def look(dialog):
        seen.append(dialog.contact.there)
        win.until(lambda: dialog.contact.there is not None)
        seen.extend((dialog.contact.there, dialog.contact.said.text()))
        return 0
    monkeypatch.setattr(window_module.SettingsDialog, "exec", look)
    win.open_settings()
    assert seen[:2] == [None, there] and words in seen[2]
