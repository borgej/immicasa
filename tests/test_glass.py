"""Glass must never make words hard to read, and never be slow."""

import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

from core.config import TITLE_ROOM
from tests.test_ui import app, wait  # noqa: F401
from tests.test_ui_local import open_local, win  # noqa: F401
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QMessageBox, QPushButton

from ui import dialogs, glass, theme as themes, window as window_module
from ui.glass import SHADOW, Glass, Small, calm, glow, out_of_focus, paint
from ui.settings_dialog import SettingsDialog
from ui.theme import Choice, theme


@pytest.fixture(autouse=True)
def as_it_was():
    before = glass.on()
    glass.choose("on")
    yield
    glass.choose("on" if before else "off")


@pytest.fixture(params=["dark", "light"])
def mode(app, request):  # noqa: F811
    before = themes.theme()
    themes.set_mode(request.param)
    yield request.param
    themes.set_mode("dark" if before is themes.DARK else "light")


def light_of(c: QColor) -> float:
    parts = [v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    return sum(k * v for k, v in zip((.2126, .7152, .0722), parts))


def contrast(a: QColor, b: QColor) -> float:
    one, two = sorted((light_of(a), light_of(b)))
    return (two + .05) / (one + .05)


@pytest.mark.parametrize("t", [themes.LIGHT, themes.DARK], ids=["light", "dark"])
def test_disabled_words_stay_readable(t):
    """Words on a button that cannot be used now are still words: at least 3:1 against the panel they stand on."""
    assert contrast(t.faint, t.panel) >= 3


def painted(size: QSize, back) -> QImage:
    image = QImage(size, QImage.Format.Format_RGB32)
    image.fill(themes.theme().canvas)
    p = QPainter(image)
    paint(p, size, back)
    p.end()
    return image


@pytest.mark.parametrize("behind", ["white", "black", "red", "yellow", "cyan", "blue", "#808080"])
def test_words_can_be_read_over_any_picture(mode, behind):
    back = QPixmap(20, 10)
    back.fill(calm(QColor(behind)))
    image = painted(QSize(400, 60 + 2 * SHADOW), back)
    k, worst = glass.look(), {}
    for name, colour in (("text", themes.theme().text), ("muted", QColor(k.muted)), ("accent", QColor(k.accent))):
        worst[name] = min(contrast(colour, image.pixelColor(200, y)) for y in range(SHADOW + 6, SHADOW + 54))
    assert all(v >= 4.5 for v in worst.values()), worst


def test_what_is_behind_shows_through(mode):
    red, blue = QPixmap(8, 8), QPixmap(8, 8)
    red.fill(calm(QColor("red")))
    blue.fill(calm(QColor("blue")))
    size = QSize(200, 80)
    a, b = (painted(size, x).pixelColor(100, 40) for x in (red, blue))
    assert a.red() > b.red() + 15 and b.blue() > a.blue() + 15
    assert painted(size, None).pixelColor(100, 40).isValid()


def test_out_of_focus_has_no_sharp_edges(mode):
    def draw(p):
        p.fillRect(0, 0, 200, 60, QColor("black"))
        p.fillRect(200, 0, 200, 60, QColor("white"))
    image = out_of_focus(QSize(400, 60), draw).toImage()
    row = [image.pixelColor(x, image.height() // 2).red() for x in range(image.width())]
    assert row[0] < 40 and row[-1] > 215 and max(abs(a - b) for a, b in zip(row, row[1:])) < 90


def test_glass_asks_for_what_lies_under_it(mode):
    asked = []
    g = Glass(None, lambda area: asked.append(area))
    g.place(QRect(100, 100, 300, 50))
    assert g.inside().size() == QSize(300, 50)
    g.grab()
    assert asked and asked[0].size() == QSize(300, 50)
    g.resize(4, 4)                              # smaller than its own shadow
    g.grab()


def test_quick_enough_to_scroll(mode):
    pictures = []
    for i in range(12):
        pm = QPixmap(250, 190)
        pm.fill(QColor.fromHsv(i * 30, 200, 200))
        pictures.append(pm)
    small, size = Small(), QSize(1300, 64)

    def draw(p):
        for i, pm in enumerate(pictures):
            tiny = small.get(pm)
            p.drawPixmap(QRect(i * 110, -20, 104, 120), tiny, tiny.rect())
    painted(size, out_of_focus(size, draw))     # the first time everything is made
    began = time.perf_counter()
    for _ in range(20):
        painted(size, out_of_focus(size, draw))
    assert (time.perf_counter() - began) / 20 < .012


def test_only_the_colours(mode):
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    c = glow(image).toImage().pixelColor(30, 50)
    assert c.green() > c.red() and c.green() > c.blue()


def test_the_setting_is_followed(win, monkeypatch):  # noqa: F811
    changed = []
    monkeypatch.setattr(window_module.settings, "save", lambda conf: changed.append(conf["glass"]))
    for answer, now in (("off", False), ("on", True), ("off", False)):
        monkeypatch.setattr(SettingsDialog, "exec", lambda d, a=answer: d.glass.setCurrentIndex(d.glass.findData(a)) or 1)
        win.open_settings()
        assert glass.on() is now and themes.glassy is now and changed[-1] == answer
    monkeypatch.setattr(SettingsDialog, "exec", lambda d: d.glass.setCurrentIndex(d.glass.findData("on")) and 0)
    win.open_settings()                         # cancelled
    assert win.conf["glass"] == "off" and not glass.on()


def test_the_switch_in_windows_is_followed(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win, "isActiveWindow", lambda: True)
    back = QEvent(QEvent.Type.ActivationChange)
    for mode, wanted, now in (("auto", True, True), ("auto", False, False), ("on", False, True), ("auto", False, False), ("off", True, False)):
        win.conf["glass"] = mode
        monkeypatch.setattr(glass, "wanted", lambda w=wanted: w)
        if mode != "auto":
            win.restyle()
        win.changeEvent(back)
        assert glass.on() is now, (mode, wanted)


@pytest.mark.parametrize("way", ["on", "off"])
def test_menus_lists_and_dialogs_are_of_the_same_glass(win, way):  # noqa: F811
    """Without glass they are all one plain surface. With it, what is below colours them."""
    win.conf["glass"] = way
    win.restyle()
    dialog = SettingsDialog(win, win.conf)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    dialog.fit.showPopup()
    for w in (dialog, dialog.fit.view().window()):
        win.until(lambda: w.isVisible() and w.property("glass"))
        at = w.grab().toImage().pixelColor(3, w.height() // 2)
        assert at.alpha() == 255
        assert way == "on" or at.rgb() == theme().panel.rgb(), (type(w).__name__, at.name(), theme().panel.name())
    dialog.fit.hidePopup()
    dialog.close()


def test_the_picture_on_the_chosen_row_keeps_its_colours(win):  # noqa: F811
    box = Choice(win)
    red = QPixmap(16, 16)
    red.fill(QColor("#c02020"))
    box.addItem(QIcon(red), "Rød")
    box.show()
    box.showPopup()
    view = box.view()
    win.until(lambda: view.isVisible())
    row = view.visualRect(box.model().index(0, 0))
    colours = {view.viewport().grab().toImage().pixelColor(x, row.center().y()).name() for x in range(row.x(), row.x() + 40)}
    box.hidePopup()
    assert "#c02020" in colours


def test_a_box_without_room_keeps_its_icon_and_its_list(win):  # noqa: F811
    long = win.kind.sizeHint().width()
    win.kind.shorten(True)
    assert win.kind.sizeHint().width() == Choice.SHORT < long and win.kind.accessibleName()
    win.kind.showPopup()
    win.until(lambda: win.kind.view().isVisible())
    assert win.kind.view().width() >= long      # the words can be read in the list
    win.kind.hidePopup()
    win.kind.shorten(False)
    assert win.kind.sizeHint().width() == long


@pytest.mark.parametrize("width", [860, 940, 1100, 1280, 1500, 1900])
def test_nothing_in_the_bar_is_cut_at_any_width(win, width):  # noqa: F811
    open_local(win)
    win.resize(width, 720)
    win.until(lambda: win.bar.inside().width() > 0 and win.view_title.width() >= min(TITLE_ROOM, win.view_title.sizeHint().width()))
    wait(50)                                    # until the words that came back have their room
    last = 0
    for w in (win.view_title, win.view_count, win.order, win.kind, win.colours, win.b_all, win.b_newest, win.zoom, win.b_show):
        if w.isHidden():
            continue
        place = w.geometry()
        assert place.x() >= last and place.right() <= win.bar.inside().right() + 1, (type(w).__name__, width)
        assert w is win.view_title or w.width() >= w.minimumSizeHint().width(), (type(w).__name__, width)
        last = place.right()
    tight = win._tight
    before = win.width()                        # the narrowest there is may be wider than what was asked for
    win.resize(before + 1, 720)
    win.until(lambda: win.width() == before + 1)
    assert abs(win._tight - tight) <= 1         # it does not swing between two looks


def test_one_from_a_list_or_something_new(win, monkeypatch):  # noqa: F811
    from ui import dialogs
    seen = []

    def answer(d):
        box, ok = d.findChild(Choice), next(b for b in d.findChildren(QPushButton) if b.isDefault())
        assert ok.isEnabled() and box.currentText() == "Ferie" and not box.isHidden()
        box.setEditText("  ")
        assert not ok.isEnabled()               # an album must have a name
        box.setEditText("Hytta")
        seen.append(ok.text())
        return 1
    monkeypatch.setattr(dialogs.Dialog, "exec", answer)
    assert dialogs.pick(win, "Legg i album", "Velg et album, eller skriv et nytt navn.", ["Ferie", "Tur"]) == ("Hytta", True)
    assert seen == ["Legg i album"]


def test_the_two_sources_are_not_cut(win):  # noqa: F811
    open_local(win)
    for b in win.switch.buttons.values():
        assert b.width() >= b.sizeHint().width(), b.text()


def test_every_question_can_be_asked(win, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: seen.append((box.windowTitle(), box.parent())) or QMessageBox.StandardButton.Cancel)
    assert win.viewer._ask_save() == QMessageBox.StandardButton.Cancel
    win._report("Eksport", "x", ["y"])
    glass.Message.warning(win, "Advarsel", "x")
    dialogs.ask(win, "Slette?", "x", "Slett")
    assert [title for title, _parent in seen] == ["Lagre endringene?", "Eksport", "Advarsel", "Slette?"] and all(p for _title, p in seen)


def test_the_fast_way_to_calm_a_picture_gives_the_same_colours():
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    for n in range(256):
        image.setPixelColor(n % 16, n // 16, QColor(n, n * 7 % 256, n * 31 % 256))
    out = glass.calmed(image)
    for n in range(256):
        a, b = out.pixelColor(n % 16, n // 16), calm(image.pixelColor(n % 16, n // 16))
        assert max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue())) <= 2


def test_the_mouse_goes_through_the_shadow_of_a_bar(win):  # noqa: F811
    open_local(win)
    bar = win.bar
    edge = bar.mapTo(win.library, bar.inside().bottomLeft())
    assert win.library.childAt(edge + QPoint(200, 5)) is win.box.viewport()
    assert win.library.childAt(edge + QPoint(200, -3)) is not win.box.viewport()


def test_a_hidden_menu_costs_nothing_when_the_look_changes(win, monkeypatch):  # noqa: F811
    made = []
    monkeypatch.setattr(glass, "Below", lambda window: made.append(window))
    win.restyle()
    wait(50)
    assert not made


@pytest.mark.parametrize("typed, answer", [("", "Ferie"), ("Ny", "Ny"), ("Hytta", "Hytta")])
def test_enter_answers_with_what_is_written(win, monkeypatch, typed, answer):  # noqa: F811
    class Unseen(glass.Dialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            QTimer.singleShot(200, self.answer)
            QTimer.singleShot(1500, self.reject)

        def answer(self):
            box = self.findChild(QComboBox)
            names = box.completer().popup()
            names.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            QTest.keyClicks(box.lineEdit(), typed)
            QTest.keyClick(names if names.isVisible() else box.lineEdit(), Qt.Key.Key_Return)
    monkeypatch.setattr(dialogs, "Dialog", Unseen)
    assert dialogs.pick(win, "Legg i album", "x", ["Ferie", "Hytta", "Nyttår"]) == (answer, True)


def test_scrolling_past_a_box_does_not_change_it(win):  # noqa: F811
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    for box in (win.colours, win.kind, win.order):
        before = box.currentIndex()
        e = QWheelEvent(QPointF(9, 9), QPointF(9, 9), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        box.wheelEvent(e)
        assert box.currentIndex() == before and not e.isAccepted()
