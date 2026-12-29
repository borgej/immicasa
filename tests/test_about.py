"""The window about the app."""

from PySide6.QtGui import QDesktopServices

from core import config
from tests.test_ui import app, win  # noqa: F401
from ui.about import AboutDialog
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
