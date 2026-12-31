"""The words follow the Windows text size, and the little sizes that are not in the style sheet follow with them."""
import pytest
from PySide6.QtWidgets import QApplication

from ui import theme


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def test_the_words_grow_with_the_windows_text_size(monkeypatch):
    monkeypatch.setattr(theme, "_scale", 1.0)
    monkeypatch.setattr(theme, "_read", lambda: 1.5)
    assert theme.refresh_scale()                       # the size changed, the window repaints
    assert not theme.refresh_scale()                  # and stays the same the next time
    assert theme.scale() == 1.5
    assert theme.px(14) == 21 and theme.px(12) == 18 and theme.px(22) == 33
    assert theme.font().pixelSize() == 21             # the body words, wherever they are asked for
    said = theme.stylesheet()
    assert f"font-size: {theme.px(theme.BODY)}px" in said
    assert f"font-size: {theme.px(theme.CAPTION)}px" in said
    assert f"font-size: {theme.px(theme.TITLE)}px" in said


def test_without_the_registry_the_words_stay_as_they_are(monkeypatch):
    def broken():
        raise OSError("no registry here")
    monkeypatch.setattr(theme, "_scale", 2.0)
    monkeypatch.setattr(theme, "_read", broken)
    assert theme.refresh_scale()                       # it fell back to 100 % and says so
    assert theme.scale() == 1.0 and theme.px(14) == 14 and theme.font().pixelSize() == 14