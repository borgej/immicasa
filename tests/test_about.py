"""The window about the app."""

import threading

import httpx
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices

from core import config, update
from tests.test_ui import app, win  # noqa: F401
from ui.about import AboutDialog
from ui.updates import FETCHING
from version import __version__


def test_who_made_it_and_where_the_links_go(win, monkeypatch):  # noqa: F811
    opened, seen = [], []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))

    def look(dialog):
        from PySide6.QtWidgets import QLabel
        seen.extend(x.text() for x in dialog.findChildren(QLabel))
        dialog.b_terms.click()
        dialog.b_coffee.click()
        dialog.b_source.click()
        return 0
    monkeypatch.setattr(AboutDialog, "exec", look)
    win.show_about()
    assert opened == [config.TERMS, config.COFFEE, config.SOURCE]
    assert config.TERMS in open("LICENSE", encoding="utf-8").read()          # the same terms in both places
    assert any("BJSolutions" in x for x in seen) and any(__version__ in x for x in seen)


def test_whether_there_is_a_newer_version_is_told_in_the_window(win, monkeypatch):  # noqa: F811
    wait, answers = threading.Event(), [None, httpx.ConnectError("no"), update.Release("99.0.0", "")]

    def newer():
        wait.wait(5)
        wait.clear()
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(update, "newer", newer)
    toasts, updated = [], []
    monkeypatch.setattr(win, "toast", lambda *a, **_k: toasts.append(a))
    monkeypatch.setattr(win, "_update", lambda: updated.append(1))

    def look(d):
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        whole = lambda: all(w.height() >= w.sizeHint().height() for w in (d.name, d.said, d.b_next) if shown(w))      # nothing is cut
        shown = lambda w: not w.isHidden()
        win.updates.look()                      # the app looks by itself already, and the user is answered all the same
        d.b_look.click()
        assert shown(d.ring) and not shown(d.b_look) and d.said.text() == "Ser etter ny versjon …"
        wait.set()
        win.until(lambda: not shown(d.ring) and whole())
        assert d.said.text() == "Du har den nyeste versjonen." and shown(d.sign) and not shown(d.b_look) and not shown(d.b_next)
        d._look()
        wait.set()
        win.until(lambda: not shown(d.ring) and whole())
        assert d.said.text().startswith("Fikk ikke") and "\n" in d.said.text() and d.said.property("problem") and not shown(d.sign) and d.b_next.text() == "&Prøv igjen"
        d.b_next.click()
        assert not d.said.property("problem") and shown(d.ring) and not shown(d.b_next)
        wait.set()
        win.until(lambda: not shown(d.ring) and whole())
        assert d.said.text() == "ImmiCasa 99.0.0 er kommet." and not shown(d.b_look)
        d.b_next.click()
        return d.result()
    monkeypatch.setattr(AboutDialog, "exec", look)
    win.show_about()
    assert updated == [1] and not toasts and not answers


def test_the_answer_while_the_new_version_is_fetched(win):  # noqa: F811
    win.updates.release, win.updates.state = update.Release("99.0.0", ""), FETCHING
    d = AboutDialog(win, win.updates)
    d.b_look.click()
    win.until(lambda: not d.b_next.isHidden())
    assert "hentes nå" in d.said.text() and d.b_next.text() == "V&is …"
    d.deleteLater()
    win.updates.release, win.updates.state = None, ""
