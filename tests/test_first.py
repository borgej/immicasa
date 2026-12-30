"""The question at the first start: faces, content and text in the pictures on the PC."""

import pytest
from PySide6.QtCore import Qt

from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import ALWAYS, win  # noqa: F401
from ui import window as module
from ui.faces import FETCHING, WAITING


@pytest.fixture
def new(win, monkeypatch):  # noqa: F811
    """Folders are chosen for the first time. Nothing is fetched: it is only told that it is on its way."""
    def choose(self):
        self.modes = {str(win.pictures): ALWAYS}
        return 1
    monkeypatch.setattr(module.FolderDialog, "exec", choose)
    monkeypatch.setattr(module.parts, "usable", lambda: True)
    monkeypatch.setattr(module.parts, "ready", lambda *_a: False)
    from ui import faces, seeing
    win.fetched = []

    def bring(folder, wanted, mark, cancel, told):
        win.fetched.append((folder.name, wanted))
        cancel.wait(5)
        return False
    monkeypatch.setattr(faces, "bring", bring)
    monkeypatch.setattr(seeing, "bring", bring)
    return win


def answer(monkeypatch, yes, *names):
    asked = []

    def exec_(self):
        asked.append(self)
        assert not self.ok.isEnabled() and not self.chosen          # nothing is chosen for the user
        for n in names:
            self.toggles[n].click()
        assert self.ok.isEnabled() == bool(names) and ("MB" in self.ok.text() or "GB" in self.ok.text()) == bool(names)
        return yes
    monkeypatch.setattr(module.FirstDialog, "exec", exec_)
    return asked


def test_what_is_chosen_is_fetched_one_at_a_time(new, monkeypatch):
    asked = answer(monkeypatch, 1, "faces", "content", "text")
    new.open_source("local")
    new.until(lambda: asked and new.fetched)
    assert new.conf["faces"] == "on" and new.conf["content"] is True and new.conf["text"] is True and new.conf["offered"]
    new.until(lambda: len(new.box.loaded_assets()) == 4 and not new.finder.running)
    assert new.recognition.state == FETCHING and new.seeing.state == new.reading.state == WAITING
    assert [w for _f, w in new.fetched] == [new.recognition.wanted]
    new.choose_folders()                        # the same folders once more
    assert len(asked) == 1


@pytest.mark.parametrize("name", ["content", "text"])
def test_only_one_of_them(new, monkeypatch, name):
    asked = answer(monkeypatch, 1, name)
    new.open_source("local")
    new.until(lambda: asked and new.fetched and len(new.box.loaded_assets()) == 4 and not new.finder.running)
    assert [n for n in ("faces", "content", "text") if new.conf[n]] == [name]
    assert [w for _f, w in new.fetched] == [{"content": new.seeing, "text": new.reading}[name].wanted]


def test_not_now_fetches_nothing_and_is_not_asked_again(new, monkeypatch):
    asked = answer(monkeypatch, 0, "faces")
    new.open_source("local")
    new.until(lambda: asked and len(new.box.loaded_assets()) == 4 and not new.finder.running)
    assert not new.fetched and not new.conf["faces"] and new.conf["offered"]
    new.offer_parts()
    assert len(asked) == 1


def test_those_who_have_folders_already_are_not_asked(new, monkeypatch):
    asked = answer(monkeypatch, 0)
    new._library().set_modes({str(new.pictures): ALWAYS})
    new.open_source("local")
    new.until(lambda: len(new.box.loaded_assets()) == 4 and not new.finder.running)
    new.choose_folders()
    assert not asked


def test_the_window_is_whole_and_has_letters(new, app):  # noqa: F811
    from PySide6.QtGui import QKeySequence
    d = module.FirstDialog(new, {"faces": new.recognition, "content": new.seeing, "text": new.reading})
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    letters = [QKeySequence.mnemonic(b.text()).toString() for b in (*d.toggles.values(), d.ok, d.no)]
    assert all(letters) and len(set(letters)) == 5
    for on in d.toggles.values():
        on.click()
    app.processEvents()
    assert d.chosen == ["faces", "content", "text"] and d.ok.sizeHint().width() <= d.ok.width() and "GB" in d.ok.text()
    d.deleteLater()
