"""What others have made: nothing in the app without its license."""

import json
from pathlib import Path

import pytest
from PySide6.QtGui import QDesktopServices

from core import credits
from tests.test_ui import app, win  # noqa: F401
from ui.about import AboutDialog
from ui.credits import CreditsDialog


def test_everything_in_the_app_has_its_license(tmp_path, monkeypatch):
    needed = {line.split(">")[0].strip().lower() for line in Path("requirements.txt").read_text().splitlines() if line.strip()} - {"pyside6"}
    everyone = credits.everyone()
    names = {c.name.lower() for c in everyone}
    assert needed <= names and {"python", "ffmpeg", "qt for python (pyside6)", "certifi"} <= names
    assert all(c.license and c.url.startswith("https://") and (c.text or c.use) for c in everyone)
    assert "Version 3, 29 June 2007" in everyone[0].text and "OpenSSL" in next(c.text for c in everyone if c.name == "Python")
    credits.write(["httpx.x", "PySide6.QtCore", "json"], tmp_path / credits.PACKAGES)          # as when the app is built
    assert [c["name"] for c in json.loads((tmp_path / credits.PACKAGES).read_text(encoding="utf-8"))] == ["httpx"]
    monkeypatch.setattr(credits, "_license", lambda *_: "")
    with pytest.raises(LookupError):
        credits.packages(["httpx"])


def test_nothing_that_is_only_gpl_is_built_into_the_app():
    spec = Path("ImmiCasa.spec").read_text(encoding="utf-8")
    assert "VirtualKeyboard" in spec and "assert not" in spec


def test_the_window_with_licenses(win, monkeypatch):  # noqa: F811
    opened, shown = [], []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(CreditsDialog, "exec", lambda d: shown.append(d.words.toPlainText()) or 0)
    monkeypatch.setattr(AboutDialog, "exec", lambda d: d.b_credits.click() or 0)
    win.show_about()
    assert "LESSER GENERAL PUBLIC LICENSE" in shown[0]
    d = CreditsDialog(win)
    last = len(d.all) - 1
    d.list.setCurrentRow(last)
    assert d.name.text() == "OpenStreetMap" and "følger ikke med" in d.words.toPlainText() and "ODbL" in d.about.text()
    d.b_site.click()
    assert opened == [d.all[last].url]
    d.deleteLater()
