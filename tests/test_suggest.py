"""Below the search field: what was searched for lately, and names in the library that begin the same way."""
import json

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core import settings
from tests.test_local_search import some  # noqa: F401
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, win  # noqa: F401
from ui.suggest import WHAT, Known, legal, ranked, without

CLEAR = "Fjern alle tidligere søk"                            # the last row, when something was searched for
DOWN, UP, ENTER, ESC, DELETE = Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Delete


def test_the_order_of_names():
    names = [Known("Sommer på hytta", "", "", ("a",), 5), Known("Hytte", "", "", ("b",), 1), Known("Hytta", "", "", ("c",), 9), Known("Skihytte", "", "", ("d",), 99), Known("Fjell", "", "", ("e",))]
    assert [k.name for k in ranked("HYTT", names, 9)] == ["Hytta", "Hytte", "Sommer på hytta", "Skihytte"]
    assert [k.name for k in ranked(" sommer  på ", names, 9)] == ["Sommer på hytta"] and len(ranked("hytt", names, 2)) == 2 and not ranked(" ", names, 9)


def test_a_damaged_list_does_no_harm():
    assert legal([["a", ""], ["b"], 3, ["", ""], ["c", 1], ["d", None], [4, 1], ["e", True]]) == [["a", ""], ["c", 1]] and legal("x") == []
    assert without([["Strand", ""], ["strand", "folder"]], "strand", "") == [["strand", "folder"]]


def leave(w):
    """As when the keyboard goes to the pictures. Windows only tells the window that is in front."""
    w.box.setFocus()
    QApplication.sendEvent(w.search, QFocusEvent(QFocusEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason))


def shown(win):  # noqa: F811
    box = win.suggestions
    return [] if box.isHidden() else [box.item(i).text() for i in range(box.count()) if box.item(i).text() != CLEAR]


def test_eight_are_remembered_and_each_can_be_removed(some):
    w, box = some, some.suggestions
    for n in range(10):
        w.search.setText(f"bilde {n}")
        QTest.keyClick(w.search, ENTER)
    w.search.setText("BILDE 5")
    QTest.keyClick(w.search, ENTER)                             # the same once more: first, and only once
    w.search.clear()
    QTest.mouseClick(w.search, Qt.MouseButton.LeftButton)
    assert shown(w) == ["BILDE 5", *(f"bilde {n}" for n in (9, 8, 7, 6, 4, 3, 2))]
    row = box.visualItemRect(box.item(1))
    QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, pos=box.cross(row).center())
    assert "bilde 9" not in shown(w) and len(shown(w)) == 7 and not w.search.text()
    QTest.keyClick(w.search, DELETE)                            # the row that took its place
    assert shown(w)[:2] == ["BILDE 5", "bilde 7"]
    assert [s[0] for s in settings.load()["searches"]] == shown(w)
    row = box.visualItemRect(box.item(1))
    QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, pos=row.topLeft() + QPoint(60, 10))
    assert w.search.text() == "bilde 7" and box.isHidden() and w._searches()[0] == ["bilde 7", ""]


def test_a_search_comes_back_in_the_same_place(some):
    w = some
    w.where.setCurrentIndex(w.where.findData("folder"))
    w.search.setText("strand")
    QTest.keyClick(w.search, ENTER)
    w.until(lambda: len(w.box.loaded_assets()) == 1)
    w._drop_search()
    w.where.setCurrentIndex(0)
    w._to_search()
    QTest.keyClick(w.search, DOWN)
    QTest.keyClick(w.search, ENTER)
    assert w.where.currentData() == "folder" and w.search.text() == "strand"
    w.until(lambda: w._on_hits() and len(w.box.loaded_assets()) == 1)


def test_names_are_suggested_and_opened(some):
    w, box = some, some.suggestions
    w.search.setFocus()
    QTest.keyClicks(w.search, "fje")
    assert shown(w) == ["Fjell"] and box.item(0).data(WHAT).glyph == "folder" and box.currentRow() == -1
    QTest.keyClick(w.search, DOWN)
    assert box.currentRow() == 0 and w.focusWidget() is w.search
    QTest.keyClick(w.search, UP)
    assert box.currentRow() == -1
    QTest.keyClick(w.search, DOWN)
    QTest.keyClick(w.search, ENTER)
    w.until(lambda: len(w.box.loaded_assets()) == 2 and w.view_title.text() == "Fjell")
    assert box.isHidden() and not w.search.text() and w._searches() == []       # it was opened, not searched for


def test_only_the_kind_that_is_searched_in(some):
    w = some
    w.search.setFocus()
    w.where.setCurrentIndex(w.where.findData("person"))
    QTest.keyClicks(w.search, "fje")
    assert shown(w) == []
    w.where.setCurrentIndex(w.where.findData("folder"))
    QTest.keyClicks(w.search, "l")
    assert shown(w) == ["Fjell"]


def test_enter_esc_and_down_past_the_last(some):
    w, box = some, some.suggestions
    w.search.setFocus()
    QTest.keyClicks(w.search, "fje")
    QTest.keyClick(w.search, ESC)
    assert box.isHidden() and w.search.text() == "fje"          # only the list. The next one empties the field
    QTest.keyClicks(w.search, "l")
    QTest.keyClick(w.search, ENTER)
    assert box.isHidden() and w._searches() == [["fjel", ""]] and w.focusWidget() is not w.search
    w.search.setFocus()
    QTest.keyClicks(w.search, "l")
    QTest.keyClick(w.search, DOWN)
    QTest.keyClick(w.search, DOWN)
    while not box.isHidden():
        QTest.keyClick(w.search, DOWN)
    assert w.focusWidget() is w.box
    w.until(lambda: w._searches()[0] == ["fjell", ""])          # when the hits have come


def test_hits_that_were_used_without_enter_are_remembered(some):
    w = some
    w.search.setFocus()
    QTest.keyClicks(w.search, "strand")
    w.until(lambda: w._on_hits() and len(w.box.loaded_assets()) == 2)
    assert w._searches() == []
    leave(w)
    assert w._searches() == [["strand", ""]] and w.suggestions.isHidden()
    w.search.setFocus()
    w.search.selectAll()
    QTest.keyClicks(w.search, "qqq")
    w.until(lambda: w._on_hits() and not w.box.loaded_assets())
    leave(w)
    assert w._searches() == [["strand", ""]]                    # nothing was found


def test_a_click_elsewhere_closes_it(some):
    w = some
    w.search.setFocus()
    QTest.keyClicks(w.search, "fje")
    assert shown(w)
    QTest.mouseClick(w.view_title, Qt.MouseButton.LeftButton)
    assert not shown(w)


def test_where_it_was_searched_is_said(some):
    w = some
    assert w._said_where("folder") == w.where.itemText(w.where.findData("folder")) and not w._said_where("") and not w._said_where("gone") and not w._said_where(2)


def test_ctrl_f_shows_all_of_them_and_nothing_over_a_picture(some):
    w = some
    for words in ("ferie", "strand"):
        w.search.setText(words)
        QTest.keyClick(w.search, ENTER)
    w._to_search()
    assert shown(w) == ["strand", "ferie"] and w.search.selectedText() == "strand"
    w.suggestions.hide()
    w.until(lambda: not w._on_way and w.box.loaded_assets())
    w.box.go_to((0, 0))
    w._open_viewer()
    w._to_search()
    assert not shown(w)


def test_not_without_the_keyboard_and_not_for_another_library(some):
    w = some
    w._keep_search("ferie")
    w.box.setFocus()
    w.search.textEdited.emit("")                                # its own button to empty it, while the pictures have the keyboard
    assert not shown(w)
    w._to_search()
    assert shown(w)
    w._use(w.client)
    assert not shown(w)


def test_a_search_that_found_nothing_is_not_remembered_before_it_has_come(some):
    w = some
    for words, kept in (("qqq", []), ("strand", [["strand", ""]])):
        w.search.setFocus()
        w.search.setText(words)
        w._look_up()
        leave(w)
        assert w._on_way and w._searches() == []
        w.until(lambda: not w._on_way)
        assert w._searches() == kept


def test_the_first_row_stays_when_the_user_goes_down_in_a_short_list(win):  # noqa: F811
    open_local(win)
    win.conf["searches"] = [["tur en", ""], ["tur to", ""]]
    win.search.setFocus()
    win.search.setText("tur")
    win.suggestions.offer()
    for _ in range(2):
        QTest.keyClick(win.search, Qt.Key.Key_Down)
    s = win.suggestions
    assert s.currentRow() == 1 and s.verticalScrollBar().maximum() == 0 and s.visualItemRect(s.item(0)).top() == 0


def test_all_can_be_removed_at_once_and_brought_back(some):
    w, box = some, some.suggestions
    w.conf["searches_immich"] = [["båt", 0]]
    settings.save(w.conf)
    w.search.setFocus()
    w.search.clear()
    box.offer()
    assert box.isHidden()                                       # nothing to remove
    for words in ("strand", "fjell"):
        w.search.setText(words)
        QTest.keyClick(w.search, ENTER)
    w._to_search()
    last = box.item(box.count() - 1)
    assert last.text() == CLEAR and box.count() == 3
    w.search.setText("zzz")
    box.offer()
    assert box.isHidden()                                       # and not when none of them is shown
    w._to_search()
    QTest.mouseClick(box.viewport(), Qt.MouseButton.LeftButton, pos=box.visualItemRect(box.item(2)).center())
    kept = settings.load()
    assert box.isHidden() and w._searches() == kept["searches"] == kept["searches_immich"] == [] and w.search.text() == "zzz"
    w._regret()
    assert [s[0] for s in settings.load()["searches"]] == ["fjell", "strand"] and w.conf["searches_immich"] == [["båt", 0]]


def test_searches_need_not_be_remembered(some, monkeypatch):
    from ui.settings_dialog import SettingsDialog
    w = some
    w.search.setText("strand")
    QTest.keyClick(w.search, ENTER)
    assert w._searches()

    def off(dialog):
        dialog.keep_searches.setChecked(False)
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", off)
    w.open_settings()
    assert not settings.load()["searches"] and not settings.load()["keep_searches"]
    w.search.setText("fjell")
    QTest.keyClick(w.search, ENTER)
    w._to_search()
    assert w._searches() == [] and not settings.load()["searches"] and CLEAR not in [w.suggestions.item(i).text() for i in range(w.suggestions.count())]


def test_another_window_does_not_keep_what_is_removed(some):
    w, box = some, some.suggestions
    def elsewhere(**values):                                    # another window writes, and this one does not know
        path = settings.data_dir() / "settings.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | values), encoding="utf-8")
    w.search.setText("strand")
    QTest.keyClick(w.search, ENTER)
    elsewhere(searches_immich=[["båt", 0]])
    files = []
    w.toast("Rotert", lambda: files.append(1))
    w._forget_searches()
    assert settings.stored_list("searches") == settings.stored_list("searches_immich") == []
    w.search.setText("hund")
    QTest.keyClick(w.search, ENTER)
    w.regret()
    assert settings.stored_list("searches") == [["hund", ""], ["strand", ""]] and settings.stored_list("searches_immich") == [["båt", 0]] and not files
    w.regret()
    assert files == [1]                                         # and the change to the files before it
    w._forget_searches()
    elsewhere(keep_searches=False)
    w.regret()
    w.search.setText("katt")
    QTest.keyClick(w.search, ENTER)
    assert settings.stored_list("searches") == [] and w._searches() == []


def test_removing_the_last_one_does_not_point_at_removing_all(some):
    w, box = some, some.suggestions
    for words in ("a1", "b2"):
        w.search.setText(words)
        QTest.keyClick(w.search, ENTER)
    w.search.clear()
    w._to_search()
    box.setCurrentRow(1)
    QTest.keyClick(w.search, DELETE)
    assert shown(w) == ["b2"] and box.currentRow() == 0
    QTest.keyClick(w.search, DELETE)
    assert box.isHidden() and w._searches() == []
