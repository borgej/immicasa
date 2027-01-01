"""Faces in the window, with pictures on this PC. The other process is played by a small one that sees colours."""

import math
import sys
import time
from array import array
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).parent))

import ui.faces as faces_module
import ui.viewer as viewer_module
import ui.window as window_module
from core.catalog import ALWAYS
from core.engine import Stopped
from test_faces import who
from test_ui import app, wait  # noqa: F401 (a fixture)
from test_ui_local import picture, win  # noqa: F401 (a fixture)
from ui import sidebar
from ui.faces import ASKING, DONE, OFF, PAUSED

RED, BLUE = "#cc2020", "#2020cc"


class Eyes:
    """A red picture has one person in it, a blue one another, and others nobody."""
    wait, broken = 0.0, 0

    def __init__(self, *_a):
        self.closed = False

    def ask(self, name, *given):
        time.sleep(self.wait)
        if self.closed or name != "ready" and type(self).broken:
            type(self).broken -= bool(type(self).broken)
            raise Stopped("gone")
        if name == "ready":
            return True
        rows = lambda b: [array("f", b[i:i + 2048]) for i in range(0, len(b), 2048)]
        like = lambda a, b: math.sumprod(a, b)
        if name in ("look", "read"):
            r, _g, b = given[0][:3]
            print_ = who(1) if r > 150 else who(2) if b > 180 else None
            return print_ if name == "read" else [((.2, .2, .5, .6), .9, print_)] if print_ else []
        if name == "nearest":
            some, known = map(rows, given)
            best = [max(((like(a, k), n) for n, k in enumerate(known)), default=(-1.0, -1)) for a in some]
            return [n for _m, n in best], [m for m, _n in best]
        prints, _fresh, same, least = rows(given[0]), *given[1:]
        out = []
        for i in range(len(prints)):
            group = [j for j in range(len(prints)) if like(prints[i], prints[j]) >= same]
            if len(group) >= least and group not in out:
                out.append(group)
        return out

    def close(self):
        self.closed = True


@pytest.fixture
def lib(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(faces_module, "Engine", Eyes)
    monkeypatch.setattr(faces_module.parts, "ready", lambda *_a: True)
    monkeypatch.setattr(Eyes, "wait", 0.0)
    monkeypatch.setattr(Eyes, "broken", 0)
    for n in range(4):
        picture(win.pictures / "Folk" / f"r{n}.png", RED)
    for n in range(3):
        picture(win.pictures / "Folk" / f"b{n}.png", BLUE)
    win._library().set_modes({str(win.pictures): ALWAYS})
    win.open_source("local")
    win.until(lambda: not win.finder.running and len(win.box.loaded_assets()) == 11)
    return win


def turn_on(w, state=DONE):
    w.recognition.turn_on()
    w._look_for_faces()
    w.until(lambda: w.recognition.state == state and len(w.people.people) == 2)


def names(w):
    return [w.people.list.item(i).text() for i in range(w.people.list.count())]


def answer(monkeypatch, module, *choice):
    class Answer(module.PersonDialog):
        def exec(self):
            self.choice = choice
            return 1
    monkeypatch.setattr(module, "PersonDialog", Answer)


def test_nothing_happens_until_it_is_turned_on(lib):
    assert lib.recognition.state == OFF and lib.recognition.engine is None
    lib._show_people()
    assert not lib.people.invite.isHidden() and lib.people.invite.act.text() == "Slå på …" and lib.face_strip.isHidden()


def test_a_name_goes_to_all_that_are_alike(lib, monkeypatch):
    turn_on(lib)
    assert lib.conf["faces"] == "on" and names(lib) == ["", ""] and lib.people.invite.isHidden()
    first = lib.people.people[0]
    assert first["count"] == 4
    answer(monkeypatch, window_module, None, "Ane")
    lib._name_person(first["id"], "")
    lib.until(lambda: names(lib) == ["Ane", ""])
    node = lib._item_for(lib.tree.invisibleRootItem(), ("person", first["id"]))
    lib.tree.setCurrentItem(node)
    lib.until(lambda: len(lib.box.loaded_assets()) == 4)
    # A new picture of her is found without help
    picture(lib.pictures / "Folk" / "r9.png", RED, w=500)
    lib.find_pictures()
    lib.until(lambda: lib.catalog.person_count(first["id"]) == 5)


def test_the_same_name_makes_them_one(lib, monkeypatch):
    turn_on(lib)
    a, b = (p["id"] for p in lib.people.people)
    answer(monkeypatch, window_module, None, "Ane")
    lib._name_person(a, "")
    lib.until(lambda: "Ane" in names(lib))
    answer(monkeypatch, window_module, a, "Ane")
    lib._name_person(b, "")
    lib.until(lambda: names(lib) == ["Ane"] and lib.people.people[0]["count"] == 7)


def test_hidden_and_shown_again(lib):
    turn_on(lib)
    a = lib.people.people[0]["id"]
    lib._hide_persons([a], True)
    lib.until(lambda: lib.people.list.count() == 1)
    assert not lib.people.hidden.isHidden()
    lib.people.hidden.setChecked(True)
    assert lib.people.list.count() == 2
    lib._hide_persons([a], False)
    lib.until(lambda: lib.people.hidden.isHidden() and lib.people.list.count() == 2)


def test_the_narrow_head_gives_the_search_a_row_of_its_own(lib):
    turn_on(lib)
    lib._show_people()
    page = lib.people
    lib._hide_persons([page.people[0]["id"]], True)       # now «Vis skjulte» is there too
    lib.until(lambda: not page.hidden.isHidden())
    ty, th = page.title.mapTo(page.bar, QPoint(0, 0)).y(), page.title.height()
    lib.resize(1600, 900)
    lib.until(lambda: not page._head2_on)
    assert ty <= page.filter.mapTo(page.bar, QPoint(0, 0)).y() <= ty + th        # one row with the title
    lib.resize(960, 700)
    lib.until(lambda: page._head2_on and page.filter.mapTo(page.bar, QPoint(0, 0)).y() > ty + th)   # a row of its own below
    for w in (page.hidden, page.order, page.filter):
        assert w.isVisible()
        assert w.mapTo(page.bar, QPoint(w.width(), 0)).x() <= page.bar.width()   # and nothing is cut off


def test_some_are_tried_first(lib, monkeypatch):
    monkeypatch.setattr(faces_module, "FACE_TRY", 8)
    monkeypatch.setattr(faces_module, "FACE_AHEAD", 2)
    lib.recognition.turn_on()
    lib._look_for_faces()
    lib.until(lambda: lib.recognition.state == ASKING)
    assert lib.catalog.face_facts()["seen"] == 8 and not lib.face_strip.isHidden() and lib.conf["faces"] == "try"
    lib.recognition.go_on()
    lib.until(lambda: lib.recognition.state == DONE and lib.catalog.face_facts()["left"] == 0)
    assert lib.conf["faces"] == "on" and lib.face_strip.isHidden()


def test_pause_and_on(lib, monkeypatch):
    monkeypatch.setattr(Eyes, "wait", .05)
    lib.recognition.turn_on()
    lib._look_for_faces()
    lib.until(lambda: lib.catalog.face_facts()["seen"] > 0)
    lib.recognition.pause()
    assert lib.recognition.state == PAUSED and lib.conf["faces_paused"]
    lib.find_pictures()
    lib.until(lambda: not lib.finder.running)
    assert lib.recognition.state == PAUSED and not lib.recognition.running
    lib.recognition.go_on()
    lib.until(lambda: lib.recognition.state == DONE and len(lib.people.people) == 2)


def test_a_process_that_dies_a_few_times_and_for_good(lib, monkeypatch):
    monkeypatch.setattr(Eyes, "broken", 2)
    turn_on(lib)
    assert lib.catalog.face_facts()["left"] == 0
    monkeypatch.setattr(Eyes, "broken", 99)
    told = []
    monkeypatch.setattr(lib, "toast", lambda text, *a: told.append(text))
    lib.catalog.forget_faces()
    lib._look_for_faces()
    lib.until(lambda: lib.recognition.state == PAUSED)
    assert told and lib.conf["faces_paused"]


def test_naming_in_the_viewer(lib, monkeypatch):
    import ui.viewer as viewer_module
    turn_on(lib)
    asset = next(a for a in lib.box.loaded_assets() if lib.catalog.path(a.id).endswith("r0.png"))
    lib.box.go_to(lib.box.find(asset.id))
    lib._open_viewer()
    lib.until(lambda: lib.viewer.asset and lib.viewer.asset.id == asset.id and lib.viewer.faces.faces and lib.viewer._plain is not None)
    assert not lib.viewer.b_person.isHidden()
    answer(monkeypatch, viewer_module, None, "Ane")
    lib.viewer._name_face(lib.viewer.faces.faces[0])
    lib.until(lambda: [p["count"] for p in lib.people.people if p["name"] == "Ane"] == [4])
    # This is someone else: the dialog is told while it is open, and not that it is Ane
    blue = next(p["id"] for p in lib.people.people if not p["name"])
    lib.catalog.name_person(blue, "Bo")
    lib._persons_changed()
    lib.until(lambda: {p["name"] for p in lib.viewer.people} == {"Ane", "Bo"})
    said = []

    class Look(viewer_module.PersonDialog):
        def suggest(self, near):
            super().suggest(near)
            said.append((near, [self.list.item(n).text() for n in range(2)]))

        def exec(self):
            lib.until(lambda: said)
            return 0
    monkeypatch.setattr(viewer_module, "PersonDialog", Look)
    lib.viewer._name_face(lib.viewer.faces.faces[0])
    assert said == [([("Bo", False)], ["Bo", "Ane"])]
    said.clear()
    lib.viewer._ask_person(QRectF(.2, .2, .3, .4))          # a frame around a face nobody has said anything about
    assert said == [([("Ane", True), ("Bo", False)], ["Ane", "Bo"])]


def test_someone_without_a_name_is_compared_with_everyone(lib, monkeypatch):
    turn_on(lib)
    a, b = (p["id"] for p in lib.people.people)
    c, r = lib.catalog, lib.recognition
    c.name_person(a, "Ane")
    with c.write() as db:                                   # Bo is a little like the one without a name
        near = array("f", [.6 * x + .8 * y for x, y in zip(array("f", who(2)), array("f", who(5)))])
        db.execute("INSERT INTO persons (id, name, print) VALUES ('bo', 'Bo', ?)", (near.tobytes(),))
    assert r.hint_person(c, b) == [("Bo", True), ("Ane", False)]
    from ui.shell import packed
    from PySide6.QtGui import QImage

    class Server:
        def person_thumbnail(self, _ident):
            i = QImage(250, 250, QImage.Format.Format_RGB32)
            i.fill(BLUE)
            return packed(i, "JPG", 95)
    real = Eyes.ask
    monkeypatch.setattr(Eyes, "ask", lambda self, name, *g: real(self, name, *((g[0][(g[2] // 2 * g[1] + g[1] // 2) * 3:], *g[1:]) if name == "look" else g)))
    assert r.hint_person(c, "there", Server()) == [("Bo", True), ("Ane", False)]
    c.hide_persons(["bo"])
    assert r.hint_person(c, b) == [("Ane", False)]
    # And the window asks, but not when a name is only to be changed
    asked = []
    monkeypatch.setattr(r, "hint_person", lambda *g: asked.append(g[1]) or [])
    monkeypatch.setattr(window_module.PersonDialog, "exec", lambda self: wait(150) or 0)
    lib._name_person(a, "Ane")
    lib._name_person(b, "")
    lib.until(lambda: asked)
    assert asked == [b]


def test_the_list_of_names_is_sorted_by_likeness(lib):
    from PySide6.QtCore import Qt
    from ui.dialogs import LIKE, PersonDialog
    make = lambda: PersonDialog(lib, [{"id": n, "name": n} for n in ("Ane", "Bo", "Kari", "Ola")], lib.thumbs)
    texts = lambda d: [d.list.item(n).text() for n in range(d.list.count() - 1)]
    d = make()
    d.suggest([("Ola", True), ("Ny", True), ("Kari", False), ("Fremmed", False), ("Ane", False)])
    assert texts(d) == ["Ola", "Ny", "Kari", "Ane", "Bo"]           # Bo has no known face, and Fremmed is not one to choose
    assert [bool(d.list.item(n).data(LIKE)) for n in range(5)] == [True, True, False, False, False]
    assert d.list.item(5) is d.new and d._picked() is None
    d.name.setText("a")
    assert d._picked() == ("Ane", "Ane")                            # what is typed still counts most
    d.deleteLater()
    d = make()
    d.list.setCurrentRow(1)
    d.suggest([("Ola", True), ("Kari", False)])
    assert texts(d) == ["Ane", "Bo", "Kari", "Ola"] and d._picked() == ("Bo", "Bo") and d.list.item(3).data(LIKE)
    d.deleteLater()
    d = PersonDialog(lib, [{"id": i, "name": n} for i, n in (("1", "Kari Lie"), ("2", "Kari"), ("3", "kari"), ("4", "Kari Moe"))], lib.thumbs)
    d.name.setText("kari")
    d.list.setCurrentRow(3)                                         # with the arrow keys
    d.suggest([("Kari", True), ("KARI", False), ("Kari Lie", False)])
    assert d._picked() == ("4", "Kari Moe")
    assert [d.list.item(n).data(Qt.ItemDataRole.UserRole) for n in range(4)] == ["2", "1", "3", "4"]
    assert d.list.item(0).data(LIKE)
    d.deleteLater()
    many = [f"Navn {n:02}" for n in range(30)]
    d = PersonDialog(lib, [{"id": n, "name": n} for n in many], lib.thumbs)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    lib.until(lambda: d.list.verticalScrollBar().maximum() > 0)
    d.list.verticalScrollBar().setValue(d.list.verticalScrollBar().maximum() // 2)
    d.suggest([(many[-1], True)])
    assert texts(d) == many and d.list.item(29).data(LIKE)          # looking through it: nothing moves
    d.close()
    d.deleteLater()


def test_turned_off_the_names_stay(lib, monkeypatch):
    turn_on(lib)
    a = lib.people.people[0]["id"]
    lib.catalog.name_person(a, "Ane")
    removed = []
    monkeypatch.setattr(faces_module.parts, "remove", removed.append)
    lib._use_faces(False)
    lib.until(lambda: removed)
    assert lib.recognition.state == OFF and lib.conf["faces"] == "" and lib.catalog.people()[0]["name"] == "Ane"


def test_one_bad_picture_does_not_stop_the_rest(lib, monkeypatch):
    real, bad = Eyes.ask, []

    def ask(self, name, *given):
        if name == "look" and not bad:
            bad.append(1)
            raise ValueError("MemoryError")
        return real(self, name, *given)
    monkeypatch.setattr(Eyes, "ask", ask)
    lib.recognition.turn_on()                   # two of three is too few for a person, so the number of them depends on which it was
    lib.until(lambda: lib.recognition.state == DONE)
    assert lib.catalog.face_facts()["left"] == 1


def test_a_name_somebody_hidden_has_is_asked_about(lib, monkeypatch):
    turn_on(lib)
    a, b = (p["id"] for p in lib.people.people)
    lib.catalog.name_person(a, "Ane")
    lib.catalog.name_person(b, "Kari")
    lib.catalog.hide_persons([a])
    asked = []
    monkeypatch.setattr(window_module, "ask", lambda *a, **_: asked.append(a) or False)
    answer(monkeypatch, window_module, None, "ane")
    lib._name_person(b, "Kari")
    assert asked and {p["name"] for p in lib.catalog.everyone()} == {"Ane", "Kari"}


def test_several_are_chosen_and_hidden_together(lib):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    turn_on(lib)
    page = lib.people
    lib._show_people()
    lib.until(lambda: page.list.count() == 2 and page.list.visualItemRect(page.list.item(1)).isValid())
    at = lambda n: page.list.visualItemRect(page.list.item(n)).center()
    click = lambda n, keys=Qt.KeyboardModifier.NoModifier: QTest.mouseClick(page.list.viewport(), Qt.MouseButton.LeftButton, keys, at(n))
    click(0, Qt.KeyboardModifier.ControlModifier)
    assert len(page.chosen_ones) == 1 and not page.b_hide.isHidden() and page.order.isHidden()
    click(1)                                            # a plain click chooses while someone is chosen
    assert len(page.chosen_ones) == 2 and lib.middle.currentWidget() is page
    QTest.keyClick(page.list, Qt.Key.Key_Escape)
    assert not page.chosen_ones and page.b_hide.isHidden()
    click(0, Qt.KeyboardModifier.ControlModifier)
    click(1, Qt.KeyboardModifier.ShiftModifier)
    assert len(page.chosen_ones) == 2
    lib._persons_changed()
    wait(100)
    assert len(page.chosen_ones) == 2                   # more faces were found meanwhile
    page.b_hide.click()
    lib.until(lambda: page.list.count() == 0)
    lib.regret()
    lib.until(lambda: page.list.count() == 2)


def test_pictures_with_all_of_them(lib):
    turn_on(lib)
    a, b = (p["id"] for p in lib.people.people)
    c = lib.catalog
    of = lambda who: {r[0] for r in c.db.execute("SELECT file FROM faces WHERE person = ? AND NOT gone", (who,))}
    both = of(a) & of(b)
    if not both:
        one = next(iter(of(a)))
        c.add_face(one, b, (1, 1, 20, 20), (100, 100))
        both = {one}
    lib.people.chosen_ones = {a: "", b: "Bo"}
    lib.people._show_chosen()
    lib.until(lambda: lib.box.view_data and lib.box.view_data.title.endswith("og Bo") and not lib._on_way)
    assert lib.box.view_data.total == len(both)
    lib.go_back() if hasattr(lib, "go_back") else lib.b_back.click()
    assert lib.middle.currentWidget() is lib.people and len(lib.people.chosen_ones) == 2


def test_the_search_goes_on_before_the_folders_are_done(lib, monkeypatch):
    began = []
    monkeypatch.setattr(lib.recognition, "start", lambda *a: began.append(a))
    monkeypatch.setattr(lib.finder, "start", lambda *a: None)       # never says that it is done
    lib.conf["faces"] = "on"
    lib._faces_soon.setInterval(20)
    lib.find_pictures()
    lib.until(lambda: began)


def test_faces_in_a_video(lib):
    from test_film import avi
    from test_local import write
    write(lib.pictures / "Folk" / "fest.avi", avi(frames=150))         # ten seconds, red all the way
    lib.find_pictures()
    lib.until(lambda: not lib.finder.running and len(lib.box.loaded_assets()) >= 11 and
              any(r[0].endswith("fest.avi") for r in lib.catalog.db.execute("SELECT path FROM files")))
    turn_on(lib)
    c = lib.catalog
    lib.until(lambda: c.face_facts()["left"] == 0 and lib.recognition.state == DONE)
    film = next(r["id"] for r in c.db.execute("SELECT id, path FROM files") if r["path"].endswith("fest.avi"))
    rows = [dict(r) for r in c.db.execute("SELECT * FROM faces WHERE file = ?", (film,))]
    assert len(rows) == 1 and rows[0]["at"] >= 1000                       # once, though seen in several places
    red = next(p for p in lib.people.people if p["id"] == rows[0]["person"])
    assert red["count"] == 5 and c.faces(film)[0]["person"]["id"] == red["id"]
    with c.write() as db:
        db.execute("DELETE FROM faces WHERE file != ?", (film,))
    got = []
    import threading
    t = threading.Thread(target=lambda: got.append(c.person_thumbnail(red["id"])))
    t.start()
    lib.until(lambda: got)
    assert got[0][:2] == b"\xff\xd8"                                    # a face from the video


def test_a_person_is_in_a_video_once_and_can_be_added_by_hand(lib, monkeypatch):
    from test_film import avi
    from test_local import write
    write(lib.pictures / "Folk" / "fest.avi", avi(frames=150))
    lib.find_pictures()
    c = lib.catalog
    ident = lambda: next((r["id"] for r in c.db.execute("SELECT id, path FROM files") if r["path"].endswith("fest.avi")), None)
    lib.until(lambda: not lib.finder.running and ident())
    film, kari = ident(), c.create_person("Kari")
    with c.write() as db:
        for at, side in ((1000, .1), (2000, .4), (3000, .2)):
            db.execute("INSERT INTO faces (file, x0, y0, x1, y1, sure, person, at, sorted) VALUES (?, 0, 0, ?, ?, .9, ?, ?, 1)", (film, side, side, kari, at))
    anne = c.create_person("Anne")
    c.move_face(c.faces(film)[0]["id"], anne)   # somebody else: all of them
    assert [f["person"]["name"] for f in c.faces(film)] == ["Anne"]
    c.move_face(c.faces(film)[0]["id"], kari)
    (shown,) = c.faces(film)                    # the largest of the three
    assert shown["boundingBoxX2"] > shown["imageWidth"] * .39

    from ui.settings_dialog import SettingsDialog
    dialog = SettingsDialog(lib, lib.conf)      # the page nobody sees until it is asked for
    pages = dialog.index.count()
    dialog.show_debug(lib)
    dialog.show_debug(lib)
    page = dialog.debug
    assert dialog.index.count() == pages + 1 and dialog.pages.currentWidget() is page
    lib.until(lambda: page.b_tidy.isEnabled())
    assert page.repeated.text() == "1 video har samme person flere ganger." and lib.conf["server"] not in page.state.text().split()
    page.b_tidy.click()
    lib.until(lambda: page.repeated.text().startswith("Ingen"))
    assert c.repeated() == (0, 0) and c.faces(film) == [shown] and not page.b_tidy.isEnabled()
    dialog.done(0)
    dialog.deleteLater()
    c.remove_face(shown["id"])
    assert c.faces(film) == []

    lib.reload()
    lib.until(lambda: lib.box.find(film))
    lib.box.go_to(lib.box.find(film))
    lib._open_viewer()
    v = lib.viewer
    lib.until(lambda: v.info and v.player and v.player.position() > 0 and v.b_person.isEnabled())
    v.b_person.click()
    assert v.canvas.marking and v.stack.currentWidget() is v.canvas and v._held[0].width() > 0
    v.go_back()                                 # no, after all
    assert not v.canvas.marking and v.stack.currentWidget() is v.video and v._held is None
    v.b_person.click()
    v.b_play.click()                            # the video is wanted after all
    assert not v.canvas.marking and v.stack.currentWidget() is v.video
    playing, stars = lambda: v.player.playbackState() == v.player.PlaybackState.PlayingState, []
    v.star_wanted.disconnect()
    v.star_wanted.connect(stars.append)
    was = playing()
    QTest.keyClick(v, Qt.Key.Key_Space)
    lib.until(lambda: playing() != was)
    QTest.keyClick(v, Qt.Key.Key_Space)
    lib.until(lambda: playing() == was)
    assert not stars and "Shift" in v.b_star.toolTip()
    QTest.keyClick(v, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)      # the star has a key here too
    assert stars == [v.asset] and playing() == was
    v.b_person.click()
    where = v._held[1]
    answer(monkeypatch, viewer_module, None, "Ola")
    v.canvas.marked.emit(QRectF(.2, .2, .3, .3))
    lib.until(lambda: c.faces(film))
    assert [f["person"]["name"] for f in c.faces(film)] == ["Ola"] and v.stack.currentWidget() is v.video
    assert c.db.execute("SELECT at FROM faces WHERE file = ? AND NOT gone", (film,)).fetchone()[0] == where
    v.stop()


def test_nothing_is_waited_for_when_the_smart_search_is_off(lib):
    lib.conf.update(faces="on", faces_paused=True, faces_after=True, content=False)
    lib._look_for_faces()
    assert not lib.conf["faces_paused"] and not lib.conf["faces_after"]
    lib.until(lambda: lib.recognition.state == DONE)


def test_where_to_look_in_a_video():
    from ui.faces import moments
    assert moments(0) == [0] and moments(2000) == [1000] and moments(9500) == [1500, 4500, 7500]
    assert len(moments(3_600_000)) == 40


def test_those_from_immich_have_a_face_and_give_strangers_a_name(lib, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    from ui.dialogs import PersonDialog
    from ui.shell import packed

    def cut(colour):
        i = QImage(250, 250, QImage.Format.Format_RGB32)
        i.fill(QColor(colour))
        return packed(i, "JPG", 95)

    class Friends:
        def people(self):
            return [{"id": "i1", "name": "Rød"}, {"id": "i2", "name": "Grønn"}]

        def person_thumbnail(self, ident):
            return cut(RED if ident == "i1" else "#20cc20")

        def close(self):
            pass
    turn_on(lib)                                    # nobody has a name yet
    real = Eyes.ask                                 # the colour is in the middle now, with something else around it
    monkeypatch.setattr(Eyes, "ask", lambda self, name, *g: real(self, name, *((g[0][(g[2] // 2 * g[1] + g[1] // 2) * 3:], *g[1:]) if name == "look" else g)))
    monkeypatch.setattr(lib, "_friends", Friends)
    lib._look_for_faces()
    lib.until(lambda: "Rød" in names(lib))
    red = next(p for p in lib.people.people if p["name"] == "Rød")
    assert red["count"] == 4 and len(lib.people.people) == 2
    lib.until(lambda: any(p["name"] == "Grønn" for p in lib.viewer.people))
    d = PersonDialog(lib, lib.viewer.people, lib.thumbs)
    green = next(k for k, i in d._items.items() if i.text() == "Grønn")
    from ui.dialogs import AWAY
    told = {i.text(): (i.font().bold(), i.data(AWAY)) for i in d._items.values()}
    assert told == {"Rød": (True, None), "Grønn": (False, "Immich")}
    from PySide6.QtWidgets import QStyleOptionViewItem
    option = QStyleOptionViewItem()
    d.list.itemDelegate().initStyleOption(option, d.list.model().index(0, 0))
    assert option.text
    lib.until(lambda: lib.thumbs.get(green))        # though they are in no picture here
    assert lib.thumbs.get(green).toImage().pixelColor(50, 50).green() > 150
    d.deleteLater()


def test_the_numbers_follow_pictures_or_videos(lib):
    turn_on(lib)
    first = lib.people.people[0]
    ident = first["id"]
    lib.catalog.name_person(ident, "Ane")
    lib.reload()
    number = lambda: next((i.data(0, window_module.COUNT) for i in [lib._item_for(lib.tree.invisibleRootItem(), ("person", ident))] if i), None)
    lib.until(lambda: number() == first["count"])
    one = lib.catalog.db.execute("SELECT file FROM faces WHERE person = ? AND NOT gone", (ident,)).fetchone()[0]
    with lib.catalog.write() as db:
        db.execute("UPDATE files SET image = 0 WHERE id = ?", (one,))
    choose = lambda n: (lib.kind.setCurrentIndex(n), lib._arrange())
    choose(lib.kind.findData("video"))
    lib.until(lambda: number() == 1)
    choose(lib.kind.findData("image"))
    lib.until(lambda: number() == first["count"] - 1)
    choose(0)
    lib.until(lambda: number() == first["count"])


def test_immich_is_asked_for_one_kind():
    import json
    import httpx
    from core.api import ImmichClient
    asked = []

    def answer(request):
        asked.append(json.loads(request.content))
        return httpx.Response(200, json={"total": 3})
    c = ImmichClient("http://immich.test", "k", transport=httpx.MockTransport(answer))      # read-only: it is only a question
    assert c.kind_counts(["a"], "video") == {"a": 3}
    assert asked == [{"personIds": ["a"], "type": "VIDEO", "visibility": "timeline"}]


def test_a_person_is_shown_with_the_face_that_is_chosen(lib, monkeypatch):
    from ui import info
    turn_on(lib)
    ident = lib.people.people[0]["id"]
    answer(monkeypatch, window_module, None, "Ane")
    lib._name_person(ident, "")
    lib.until(lambda: "Ane" in names(lib))
    lib.tree.setCurrentItem(lib._item_for(lib.tree.invisibleRootItem(), ("person", ident)))
    lib.until(lambda: len(lib.box.loaded_assets()) == 4)
    lib.box.go_to((0, 0))
    lib._open_viewer()
    lib.until(lambda: lib.viewer.faces.findChildren(info._FaceRow))
    row, chosen = lib.viewer.faces.findChildren(info._FaceRow)[0], []

    class Menu(info.Menu):
        def exec(self, _p):
            chosen.extend(a for a in self.actions() if "hovedbilde" in a.text())
            chosen[0].trigger()
    monkeypatch.setattr(info, "Menu", Menu)
    forgotten, real = [], lib.thumbs.forget_faces
    monkeypatch.setattr(lib.thumbs, "forget_faces", lambda: (forgotten.append(1), real()))
    row._menu(row)
    lib.until(lambda: lib.catalog.db.execute("SELECT id FROM faces WHERE person = ? AND cover", (ident,)).fetchone())
    assert lib.catalog.db.execute("SELECT id FROM faces WHERE cover").fetchone()[0] == row.face["id"]
    lib.until(lambda: forgotten)


def test_a_name_that_nobody_has(lib):
    page = lib.people
    lib._show_people()
    page.filter.setText("x")
    assert page.nobody.isHidden()               # there is nobody at all, and that is said already
    page.filter.clear()
    one = lambda n, name, away=False: {"id": str(n), "name": name, "isHidden": away, "count": 5 - n}
    page.fill([one(0, "Ane"), one(1, "Bo"), one(2, "Carl", True), one(3, "Carla", True), one(4, "", True)], True)
    shown, says = lambda: [i.text() for i in page._shown()], lambda: (page.nobody.title.text(), page.nobody.text.text(), page.nobody.act.text())
    page.filter.setText("an")
    assert shown() == ["Ane"] and page.nobody.isHidden()
    page.filter.setText(" <b>jan-he ")
    assert not page.nobody.isHidden() and says()[0] == "Fant ingen med navnet «<b>jan-he»" and says()[2] == "Vis &alle"
    page.fill(page.people, True)                # the list came again
    assert not page.nobody.isHidden()
    page.nobody.act.click()
    assert page.nobody.isHidden() and shown() == ["Ane", "Bo"] and not page.filter.text()
    page.filter.setText("carl")
    assert says()[1:] == ("2 skjulte personer har dette navnet.", "Vis &dem")
    page.nobody.act.click()
    assert shown() == ["Carl", "Carla"] and page.hidden.isChecked() and page.nobody.isHidden()
    page.hidden.setChecked(False)
    page.filter.setText("carla")
    assert says()[1:] == ("1 skjult person har dette navnet.", "Vis &personen")
    page.filter.setText("y" * 300)
    assert len(says()[0]) < 70
    page.filter.clear()
    assert page.nobody.isHidden()


def test_a_picture_leaves_the_person_it_was_taken_from(lib, monkeypatch):
    from ui import viewer as viewer_module
    turn_on(lib)
    monkeypatch.setattr(viewer_module, "ask", lambda *_a, **_k: True)
    red, blue = (p["id"] for p in sorted(lib.people.people, key=lambda p: -p["count"]))

    def take_away():
        v = lib.viewer
        lib.until(lambda: v.faces.faces)
        gone = v.asset.id
        v._remove_face(v.faces.faces[0])
        lib.until(lambda: not v.faces.faces)
        return gone
    lib._open_person(red, "")
    lib.until(lambda: len(lib.box.loaded_assets()) == 4)
    lib.box.go_to((0, 1))
    lib._open_viewer()
    gone = take_away()
    assert len(lib.box.loaded_assets()) == 4 and lib.viewer.asset.id == gone    # nothing moves while it is looked at
    lib._close_viewer()
    lib.until(lambda: len(lib.box.loaded_assets()) == 3)
    assert gone not in {a.id for a in lib.box.loaded_assets()} and lib._person_shown() == red and not lib.b_back.isHidden()

    lib._open_person(blue, "")                  # and when it is the only one left, and the user is quicker than the library
    lib.until(lambda: len(lib.box.loaded_assets()) == 3)
    for left in (2, 1, 0):
        lib.box.go_to((0, 0))
        lib._open_viewer()
        lib.until(lambda: lib.viewer.faces.faces)
        lib.viewer._remove_face(lib.viewer.faces.faces[0])
        lib._close_viewer()
        lib.until(lambda left=left: len(lib.box.loaded_assets()) == left and not lib._on_way)

    lib.open_source("local")                    # other pictures are not fetched again because of it
    lib.until(lambda: len(lib.box.loaded_assets()) == 11 and not lib._on_way)
    lib.box.go_to(next((si, k) for si, s in enumerate(lib.box.view_data.sections) for k, a in enumerate(s.assets) if lib.client.faces(a.id)))
    lib._open_viewer()
    take_away()
    assert not lib._due


def test_a_new_look_takes_everything_and_forgets_nothing(lib):
    assert len(faces_module.moments(60_000)) == 20 and len(faces_module.moments(60_000, 1, 600)) == 60
    assert len(faces_module.moments(7_200_000)) == 40 and len(faces_module.moments(7_200_000, 1, 600)) == 600
    turn_on(lib)
    c = lib.catalog
    one = c.db.execute("SELECT id FROM files").fetchone()[0]
    seen, faces = c.face_facts()["seen"], c.db.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
    with c.write() as db:
        db.execute("UPDATE files SET image = 0 WHERE id = ?", (one,))
    c.renew_faces()
    assert seen and c.face_facts()["seen"] == 0 and c.db.execute("SELECT COUNT(*) FROM faces").fetchone()[0] == faces


def test_the_others_keep_their_faces_when_somebody_is_hidden(lib):
    turn_on(lib)
    lib._show_people()
    page = lib.people
    keys = [page.list.item(i).data(sidebar.SPEC) for i in range(page.list.count())]
    lib.until(lambda: all(lib.thumbs.get(k) for k, _i in keys))
    (gone, ident), (stays, _i) = keys
    asked, real = [], lib.thumbs.want
    lib.thumbs.want = lambda items, replace=True: (asked.extend(k for k, *_ in items if k not in lib.thumbs._memory or k in lib.thumbs._old), real(items, replace))
    before = lib.thumbs.get(stays)
    lib._hide_persons([ident], True)
    lib.until(lambda: page.list.count() == 1)
    wait(300)
    assert lib.thumbs.get(stays) is before and not [k for k in asked if k.startswith("person-")]
    lib._persons_changed()                      # and when they are to be drawn again, the old one stays until then
    assert lib.thumbs.get(stays) is before
    lib.until(lambda: lib.thumbs.get(stays) is not before)


def test_a_picture_of_a_person_becomes_the_one_they_are_shown_with(lib, monkeypatch):
    from PySide6.QtCore import QPoint
    turn_on(lib)
    ident = lib.people.people[0]["id"]
    answer(monkeypatch, window_module, None, "Ane & Co")
    lib._name_person(ident, "")
    lib.until(lambda: "Ane & Co" in names(lib))
    lib.tree.setCurrentItem(lib._item_for(lib.tree.invisibleRootItem(), ("person", ident)))
    lib.until(lambda: len(lib.box.loaded_assets()) == 4)
    seen = []
    monkeypatch.setattr(window_module.Menu, "exec", lambda self, _pos: seen.extend(a for a in self.actions() if "hovedbilde" in a.text()) or [a.trigger() for a in seen])
    lib.box.go_to((0, 2))
    chosen = next(iter(lib.box.selected))
    lib.thumbs.want([("person-" + ident, "person", ident)], replace=False)
    lib.until(lambda: lib.thumbs.get("person-" + ident))
    before = lib.thumbs.get("person-" + ident)
    lib._context_menu(QPoint())
    assert [a.text() for a in seen] == ["&Bruk som hovedbilde for Ane && Co"]
    lib.until(lambda: [r[0] for r in lib.catalog.db.execute("SELECT file FROM faces WHERE cover")] == [chosen])
    lib.until(lambda: lib.thumbs.get("person-" + ident) is not before)
    lib.tree.setCurrentItem(lib.tree.topLevelItem(0))
    lib.until(lambda: len(lib.box.loaded_assets()) == 11)
    seen.clear()
    lib._context_menu(QPoint())
    assert not seen                             # these are not the pictures of one person


def test_the_face_search_can_be_tuned(lib, monkeypatch):
    from core import config, settings
    from ui import window as window_module
    from ui.settings_dialog import SettingsDialog, TUNED
    turn_on(lib)
    dialog = SettingsDialog(lib, lib.conf)
    assert not dialog.retuned and dialog.index.count() == dialog.pages.count() == 10
    assert {n: dialog.values()[n] for n in TUNED} == {n: settings.DEFAULTS[n] for n in TUNED}
    dialog.tuned["faces_sure"].slider.setValue(45)
    dialog.tuned["faces_film_every"].slider.setValue(1)
    assert dialog.retuned == {"faces_sure", "faces_film_every"} and dialog.values()["faces_sure"] == .45
    dialog.tuned["faces_same"].reset()
    assert dialog.values()["faces_same"] == config.FACE_SAME
    dialog.faces.setChecked(False)
    assert not dialog.again.isEnabled() and not dialog.tuned["faces_same"].isEnabled()
    dialog.deleteLater()

    asked, real = [], Eyes.ask
    monkeypatch.setattr(Eyes, "ask", lambda self, name, *g: (name == "look" and asked.append(g[-2:]), real(self, name, *g))[1])

    def saved(self):
        self.tuned["faces_sure"].slider.setValue(45)
        self.tuned["faces_small"].slider.setValue(30)
        self.again.setChecked(True)
        return 1
    monkeypatch.setattr(window_module.SettingsDialog, "exec", saved)
    people = len(lib.people.people)
    lib.open_settings()
    lib.until(lambda: (.45, 30) in asked and not lib.recognition.running and not lib.catalog.face_facts()["left"])
    assert len(lib.people.people) == people and settings.load()["faces_small"] == 30


def test_the_closer_look_from_before_becomes_the_new_choices(tmp_path, monkeypatch):
    import json

    from core import settings
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"faces_closely": True}), "utf-8")
    assert (settings.load()["faces_film_every"], settings.load()["faces_film_most"]) == (1, 600)


def test_what_was_looked_at_with_the_old_choices_is_looked_at_again(lib, monkeypatch):
    real, renewed, looks = Eyes.ask, [], []

    def ask(self, name, *g):
        if name == "look":
            looks.append(1)
            if not renewed:                                     # saved just while the first one is being looked at
                renewed.append(1)
                lib.recognition.renew(lib.catalog)
        return real(self, name, *g)
    monkeypatch.setattr(Eyes, "ask", ask)
    turn_on(lib)
    facts = lib.catalog.face_facts()
    assert facts["left"] == 0 and len(looks) == facts["seen"] + 1


def test_another_model_looks_at_everything_and_keeps_the_names(lib, monkeypatch):
    turn_on = lib.recognition
    lib.conf["faces"] = "on"
    turn_on.start(lib.catalog, None)
    lib.until(lambda: turn_on.state == DONE)
    person = lib.catalog.known_faces()[0][0]
    lib.catalog.name_person(person, "Anna")
    before = sorted(r[0] for r in lib.catalog.db.execute("SELECT file FROM faces WHERE person = ?", (person,)))
    from ui.settings_dialog import SettingsDialog

    def answer(self):
        self.model.setCurrentIndex(self.model.findData("buffalo_s"))
        assert self.other_model
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", answer)
    lib.open_settings()
    assert lib.conf["faces_model"] == "buffalo_s" and turn_on.same == pytest.approx(lib.conf["faces_same"] - .1)
    lib.until(lambda: turn_on.state == DONE and lib.catalog.db.execute("SELECT model, done FROM printed").fetchone()["done"] == 1)
    assert sorted(r[0] for r in lib.catalog.db.execute("SELECT file FROM faces WHERE person = ? AND print IS NOT NULL", (person,))) == before


def test_the_wait_for_another_model_is_told():
    from types import SimpleNamespace

    from ui.faces import WORKING, words
    facts = {"left": 42321, "seen": 0, "faces": 0, "loose": 0}
    assert words(SimpleNamespace(state=WORKING, facts=facts | {"again": (3, 40)})) == ("Gjør klar den nye modellen", "3 av 40 ansikter")
    assert words(SimpleNamespace(state=WORKING, facts=facts))[0] == "Finner ansikter"


def test_what_is_said_about_the_faces_is_whole_in_the_smallest_window(win, app):  # noqa: F811
    page = win.people
    win.resize(960, 640)
    win._show_people()
    page.fill([{"id": "1", "name": "Ane", "isHidden": False, "count": 3}], True)
    page.tell("ImmiCasa kan finne ansiktene i bildene dine og samle dem person for person. Alt skjer på denne PC-en.", "Slå på …")
    win.until(lambda: page.note.isVisible() and page.note.width() > 100 and page.note.height() >= page.note.heightForWidth(page.note.width()))
    assert page.bar.height() >= page.bar.sizeHint().height() and page.note.height() > page.note.fontMetrics().height()
