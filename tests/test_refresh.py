"""Pictures that are fetched anew while the user is in the middle of something, answers that are late or never come, and
a library that takes its time to open."""

import os
import time

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest

from core.catalog import ALWAYS
from core.tone import Tone
from tests.test_batch import answer
from tests.test_stays import TROMSO, choose, ids, immich, look_at, pc, quiet, said, search, source, viewing  # noqa: F401
from tests.test_ui import app, wait  # noqa: F401
from tests.test_ui_local import picture, win  # noqa: F401
from ui import folders, settings_dialog
from ui import window as window_module
from ui.words import Words


def upload(w) -> str:
    """A new picture on the server, and the app hears that it is ready to be shown."""
    new = f"new-{len(w.fake.all)}"
    w.fake.add(new, "2026-12-30T10:00:00")
    w._copy_arrived()
    return new


def low(w) -> None:
    """So little room that the user has to scroll."""
    w.zoom.setValue(300)
    w.resize(1000, 640)
    quiet(w)


class Lists:
    """Counts the requests for a list of months, holds each of them, and lets some of them fail."""

    def __init__(self, w, wait=0.0, fails=()):
        self.count = 0
        w.fake.delay = lambda _m, path: self._next(wait) if path == "/timeline/buckets" else 0
        w.fake.broken = lambda _m, path: path == "/timeline/buckets" and self.count in fails

    def _next(self, wait):
        self.count += 1
        return wait


# ---- while something is on its way
def test_new_pictures_that_waited_come_with_the_next_colour(immich):
    w = immich
    w.filter_colours()
    quiet(w)
    choose(w, *ids(w)[:2])
    new = upload(w)
    quiet(w)
    assert new not in ids(w)
    w.colours.choose("red")
    quiet(w)
    w.colours.choose("")
    quiet(w)
    assert new in ids(w)


def test_a_colour_chosen_on_the_way_back(immich):
    w = immich
    w.filter_colours()
    w._visit("Tromsø", lambda: window_module.filter_view(w.client, "Tromsø", city="Tromsø", **w._as_shown), None)
    quiet(w)
    choose(w, ids(w)[0])
    w.star()
    quiet(w)
    Lists(w, .3)
    w.b_back.click()
    wait(30)
    w.colours.choose("blue")
    quiet(w)
    assert w.view_title.text() == "Alle bilder" and len(ids(w)) == 7
    w.colours.choose("")
    quiet(w)
    assert len(ids(w)) == 20


def test_a_picture_opened_before_the_way_back_has_come(pc):
    w = pc
    search(w, "ferie")
    w.box.go_to((0, 1))
    w.star()
    quiet(w)
    real = w.catalog.buckets
    w.catalog.buckets = lambda *a, **k: (time.sleep(.2), real(*a, **k))[1]
    w._leave_hits()
    wait(30)
    w._open_viewer()
    quiet(w, .3)
    assert viewing(w)
    w.viewer.leave()
    quiet(w, .3)
    assert w.view_title.text() == "Alle bilder" and len(ids(w)) == 16


def test_new_pictures_come_by_themselves_after_a_way_back_that_failed(immich):
    w = immich
    look_at(w, (2, 1))
    w.viewer._follow(TROMSO)
    quiet(w)
    choose(w, ids(w)[0])
    w.star()
    quiet(w)
    Lists(w, fails=(1,))
    w.b_back.click()
    quiet(w)
    w.refresh()
    quiet(w)
    for _ in range(2):
        new = upload(w)
        quiet(w)
        assert new in ids(w)


def test_the_user_stays_where_they_have_gone_while_an_album_is_fetched_again(immich):
    w = immich
    low(w)
    source(w, "Tur")
    asked = Lists(w, .2)
    upload(w)
    w.until(lambda: asked.count == 2)
    last = len(w.box.view_data.sections) - 1, 0
    w.box.go_to(last)
    one, y = w.box.asset_at(last).id, w.box.verticalScrollBar().value()
    quiet(w, .3)
    assert list(w.box.selected) == [one] and w.box.asset_at(w.box.position()).id == one
    assert abs(w.box.verticalScrollBar().value() - y) < 60
    QTest.keyClick(w.box, Qt.Key.Key_Return)
    quiet(w)
    assert viewing(w) and w.viewer.asset.id == one


def test_pictures_stay_when_a_refresh_nobody_asked_for_fails(immich):
    w = immich
    source(w, "Tur")
    before = ids(w)
    choose(w, before[0])
    Lists(w, fails=(2,))
    new = upload(w)
    quiet(w)
    assert ids(w) == before and list(w.box.selected) == before[:1] and "HTTP 500" in said(w)
    w.fake.in_album["A1"][1].add(new)
    w.box.clear_selection()                                     # and it is tried again
    quiet(w)
    assert new in ids(w)


@pytest.mark.parametrize("order", [0, 2, 4])
def test_the_picture_opens_again_in_every_order(pc, order):
    w = pc
    w.order.setCurrentIndex(order)
    quiet(w)
    was = look_at(w, (0, 0))
    w.viewer._follow(("day", w.viewer.asset.taken[:10], "x"))
    quiet(w)
    w.box.go_to((0, 0))
    w.star()
    quiet(w)
    w.b_back.click()
    quiet(w, .2)
    assert viewing(w) and w.viewer.asset.id == was


# ---- what is chosen, and where
def test_shift_and_enter_go_on_from_the_chosen_picture_when_new_files_have_come(pc):
    w = pc
    low(w)
    for n in range(12):
        picture(w.pictures / "Jul" / f"IMG_2020{1 + n:02}10_120000.png")
    w.find_pictures()
    w.until(lambda: len(w.box.view_data.sections) >= 16 and not w.finder.running)
    quiet(w, .3)
    w.box.go_to((0, 0))
    one, bar = list(w.box.selected)[0], w.box.verticalScrollBar()
    bar.setValue(bar.maximum())
    quiet(w, .3)
    picture(w.pictures / "Jul" / "IMG_20190510_120000.png")
    w.find_pictures()
    w.until(lambda: not w.finder.running and w.box.view_data.total == 29)
    quiet(w, .3)
    assert w.box._anchor == w.box.position() == (0, 0)
    w.box.setFocus()
    QTest.keyClick(w.box, Qt.Key.Key_Return)
    quiet(w)
    assert viewing(w) and w.viewer.asset.id == one


def test_a_chosen_file_that_is_gone_leaves_the_tray(pc):
    w = pc
    w.box.go_to((0, 2))
    path = w.catalog.path(list(w.box.selected)[0])
    os.rename(path, path.replace("IMG_", "ny_"))                # in Explorer
    w.find_pictures()
    w.until(lambda: not w.finder.running)
    quiet(w, .2)
    assert not w.tray() and not w.strip.items


def test_chosen_and_held_pictures_are_as_the_server_has_them(immich):
    w = immich
    a, b = ids(w)[0], ids(w)[-1]
    choose(w, b)
    w.hold()
    w.box.go_to((0, 0))
    for i in (a, b):
        w.fake.all[i]["star"] = True                            # on the phone
    w.refresh()
    quiet(w)
    assert {x.id: x.favorite for x in w.tray()} == {a: True, b: True}
    w.star()
    quiet(w)
    assert not w.fake.star(a) and not w.fake.star(b)


def test_the_first_arrow_goes_to_a_picture_that_can_be_seen(pc):
    w = pc
    w.zoom.setValue(w.zoom.maximum())
    w.resize(1500, 420)
    quiet(w)
    bar = w.box.verticalScrollBar()
    rows = sorted({r.top() for _s, _i, r in w.box._cells(0, 10 ** 6)})
    bar.setValue(rows[2] + 30)                                  # no row begins on the screen
    quiet(w)
    w.box._cursor = None
    seen = {(s, i) for s, i, r in w.box._cells(bar.value(), bar.value() + w.box.viewport().height())}
    QTest.keyClick(w.box, Qt.Key.Key_Right)
    assert w.box.position() in seen


def test_colours_are_for_the_wall_only(immich):
    w = immich
    source(w, "Personer")
    w.filter_colours()
    assert w.colours.isHidden() and w.middle.currentWidget() is w.people


# ---- a library that takes its time
@pytest.fixture
def slow(monkeypatch):
    """The library opens when the list has something in it."""
    real, go = window_module.Catalog, []

    def catalog(*a):
        while not go:
            time.sleep(.01)
        return real(*a)
    monkeypatch.setattr(window_module, "Catalog", catalog)
    yield go
    go.append(1)


def test_a_picture_being_edited_is_left_alone_when_the_library_is_ready(immich, monkeypatch):
    w, real, go = immich, window_module.Catalog, []

    def catalog(*a):
        while not go:
            time.sleep(.01)
        return real(*a)
    monkeypatch.setattr(window_module, "Catalog", catalog)
    monkeypatch.setattr(w, "catalog", None)
    w.open_source("local")
    w.box.go_to((0, 0))
    w._open_viewer()
    w.until(lambda: w.viewer.info and w.viewer._plain is not None)
    w.viewer._set_tone(Tone(brightness=20))
    go.append(1)
    w.until(lambda: not w._opening)
    assert viewing(w) and not w.local and w.viewer.tone == Tone(brightness=20) and "er klart" in said(w)
    w.viewer._set_tone(Tone())


def test_folders_are_asked_about_once_the_library_is_open_and_the_pictures_shown(win, slow, monkeypatch):  # noqa: F811
    w = win
    w.open_source("local")
    w.choose_folders()
    asked = answer(monkeypatch, folders.FolderDialog, lambda _d: None, yes=0)
    slow.append(1)
    w.until(lambda: w.catalog and not w._opening)
    quiet(w)
    assert len(asked) == 1 and "Åpner" not in w.box.message     # no folders yet: one question, and then the first page
    w.catalog.set_modes({str(w.pictures): ALWAYS})
    w.catalog.close()
    w.catalog = None
    w._leave("Åpner biblioteket …")
    w.open_source("local")
    w.choose_folders()
    w.until(lambda: len(asked) == 2)
    w.until(lambda: len(ids(w)) == 4)


def test_a_closed_window_does_not_ask_about_folders(win, slow, monkeypatch):  # noqa: F811
    asked = answer(monkeypatch, folders.FolderDialog, lambda _d: None, yes=0)
    win.open_source("local")
    win.choose_folders()
    wait(30)
    slow.append(1)
    win.close()
    wait(200)
    assert not asked


def test_f5_can_be_pressed_again_and_again(win, monkeypatch):  # noqa: F811
    w, tries = win, []

    def never():
        tries.append(1)
        raise OSError("nei")
    w._leave("")
    w._could_not("Kunne ikke åpne bildene: nei", never)
    for _ in range(3):
        w.refresh()
    assert len(tries) == 3 and "Trykk F5" in w.box.message


def test_a_key_windows_will_not_keep(win, monkeypatch):  # noqa: F811
    w = win

    def refuse(*_a):
        raise OSError("fullt")
    monkeypatch.setattr(window_module.credentials, "save_key", refuse)
    w.connect_to("http://immich.test", "k", remember=True)
    assert not w._opening and w.b_import.isVisibleTo(w)
    w.until(lambda: w.client)
    assert "kunne ikke lagres" in said(w)


def test_immich_that_is_being_connected_to_is_not_this_pc(win, slow):  # noqa: F811
    w = win
    w.open_source("local")
    w.connect_to("http://immich.test", "k")
    assert not w.b_folders.isVisibleTo(w) and w.b_lock.isVisibleTo(w)
    slow.append(1)
    w.until(lambda: w.client)


# ---- dialogs and words
@pytest.fixture
def words(app):  # noqa: F811
    """As `main` does it."""
    norwegian = Words(app)
    app.installTranslator(norwegian)
    yield
    app.removeTranslator(norwegian)


def test_folders_are_removed_from_the_list_one_after_another(win):  # noqa: F811
    for name in "abc":
        picture(win.pictures / name / "x.jpg")
    d = folders.FolderDialog(win, {str(win.pictures / n): ALWAYS for n in "abc"}, win.tasks)
    d.show()
    d.activateWindow()
    d.included.setCurrentRow(1)
    d.b_remove.setFocus()
    for left in (["a", "c"], ["a"], []):
        d.b_remove.click()
        assert [os.path.basename(p) for p, m in sorted(d.modes.items()) if m == ALWAYS] == left
        assert d.focusWidget() is (d.b_remove if left else d.tree)
    d.reject()


def test_a_long_message_fits_in_the_window_for_connecting(win):  # noqa: F811
    d = window_module.ConnectDialog("http://immich.test", win)
    d.show()
    before = d.height()
    d.key.setText("ø" * 40)
    d._check()
    QCoreApplication.processEvents()
    assert d.height() > before and d.problem.height() >= d.problem.heightForWidth(d.problem.width())
    d.reject()


def test_words_from_qt_are_norwegian(words):
    native = QKeySequence.SequenceFormat.NativeText
    assert QKeySequence(Qt.Key.Key_Space).toString(native) == "Mellomrom"
    assert QCoreApplication.translate("QWidgetTextControl", "&Select All") == "&Merk alt"
    assert QCoreApplication.translate("QScrollBar", "Scroll here") == "Rull hit"


def test_a_key_that_is_taken_is_called_what_it_says_on_the_keyboard(win, words):  # noqa: F811
    d = settings_dialog.SettingsDialog(win, win.conf)
    d.next_key.setKeySequence(QKeySequence("Space"))
    assert "«Mellomrom»" in d.problem.text() and not d.ok.isEnabled()
    d.reject()


def test_a_video_that_cannot_be_played_is_explained_in_norwegian(pc):
    pc.viewer._play_error(QMediaPlayer.Error.FormatError, "Could not open file")
    assert "Could" not in pc.viewer.canvas.message and "formatet" in pc.viewer.canvas.message


def test_one_picture_is_not_many(pc):
    pc.search_strip.tell(1, "x")
    assert pc.search_strip.text.text() == "Leter: 1 bilde"
    gone = ids(pc)[0]
    os.remove(pc.catalog.path(gone))
    pc.catalog.store([], [pc.catalog.path(gone)])
    with pytest.raises(ValueError, match="^Bildet er flyttet eller slettet"):
        pc.catalog.update_assets([gone], isFavorite=True)


@pytest.mark.parametrize("words", ["farge", "farge:rød"])
def test_a_colour_typed_among_the_people_shows_the_row(immich, words):
    w = immich
    source(w, "Personer")
    w.search.setText(words)
    w._search()
    quiet(w)
    assert w.middle.currentWidget() is w.library and not w.colours.isHidden() and w.b_colour.isChecked()


def test_files_stay_chosen_when_new_names_move_them_to_another_letter(pc):
    w = pc
    w.order.setCurrentIndex(w.order.findData("name"))
    quiet(w)
    some = ids(w)[:3]
    choose(w, *some)
    items = [(i, os.path.basename(w.catalog.path(i))) for i in some]
    w._give_names(w.client, set(some), lambda: w.catalog.rename([(i, os.path.join(os.path.dirname(w.catalog.path(i)), f"Sommer {n}.png")) for n, (i, _name) in enumerate(items)]), lambda: "x")
    quiet(w, .3)
    assert set(w.box.selected) == set(some) and len(w.tray()) == 3


def test_the_size_is_remembered_also_when_closed_from_full_screen(pc):
    w = pc
    w.resize(1111, 707)
    look_at(w, (0, 0))
    w.full_screen()
    w.close()
    w.showNormal()
    w.resize(900, 600)
    w._take_place()
    assert (w.width(), w.height()) == (1111, 707)
    w.hide()


def test_folders_are_asked_about_also_when_immich_was_chosen_meanwhile(win, slow, monkeypatch):  # noqa: F811
    w = win
    asked = answer(monkeypatch, folders.FolderDialog, lambda _d: None, yes=0)
    w.open_source("local")
    w.connect_to("http://immich.test", "k")
    w.choose_folders()
    slow.append(1)
    w.until(lambda: asked)


def test_only_what_failed_is_called_failed(win, monkeypatch):  # noqa: F811
    boxes = []
    monkeypatch.setattr(window_module.QMessageBox, "exec", lambda box: boxes.append((box.informativeText(), box.detailedText())))
    win._report("Rediger", "x", [], ["a.jpg: opptatt"])
    win._report("Rediger", "x", ["b.jpg: borte"], ["a.jpg: opptatt"])
    assert boxes == [("", "a.jpg: opptatt"), ("1 fil feilet.", "b.jpg: borte\na.jpg: opptatt")]
