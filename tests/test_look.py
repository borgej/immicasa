"""Smart search on the PC. The real model is only tried where it lies in the project folder."""

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from core import parts, wanted as w
from core.engine import Engine
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, picture, win  # noqa: F401
from ui import seeing as module
from ui.seeing import ContentDialog, Seeing, square

HERE = Path(__file__).parent.parent
MODEL, PICTURES = HERE / "modell" / "content", HERE / "testbilder"


@pytest.mark.skipif(not (MODEL / "visual.onnx").exists() or not (PICTURES / "015.jpg").exists(), reason="the model is not here")
def test_norwegian_words_find_the_right_pictures(app, tmp_path):  # noqa: F811
    from core.catalog import ALWAYS, Catalog
    c = Catalog(tmp_path / "library.db", lambda p, s: b"", None)
    folder = tmp_path / "b"
    folder.mkdir()
    c.set_modes({str(folder): ALWAYS})
    e = Engine(MODEL, None, "look")
    names = ("012", "015", "010", "042", "022", "000")
    try:
        for n in names:
            path = folder / f"{n}.jpg"
            path.write_bytes((PICTURES / f"{n}.jpg").read_bytes())
            s = path.stat()
            c.store([c.describe(str(path), s.st_size, s.st_mtime)])
        assert c.seen_facts() == {"left": 6, "seen": 0}
        c.set_sight([(i, size, at, e.ask("see", square(QImage(c.path(i))))) for i, size, at, _v in c.without_sight(9, set(), set())])
        assert c.seen_facts() == {"left": 0, "seen": 6}
        for words, best in (("strand", "012"), ("foss", "015"), ("skog", "010"), ("kaffe", "042"), ("en person som går", "022"), ("datamaskin", "000"), ("waterfall!", "015")):
            ids = e.ask("search", str(c.database), words, 100)
            assert Path(c.path(ids[0])).stem == best, words
        assert len(e.ask("search", str(c.database), "foss", 100)) < 4
        forest = c.at(str(folder / "010.jpg"))
        cut = folder / "cut.jpg"                 # a part of the forest, mirrored
        image = QImage(str(folder / "010.jpg"))
        image.copy(image.width() // 8, 0, image.width() * 3 // 4, image.height() * 7 // 8).flipped(Qt.Orientation.Horizontal).save(str(cut), "JPG", 80)
        c.store([c.describe(str(cut), cut.stat().st_size, cut.stat().st_mtime)])
        assert e.ask("like", str(c.database), c.at(str(cut)), 100) == []      # nobody has looked at it yet
        c.set_sight([(i, size, at, e.ask("see", square(QImage(c.path(i))))) for i, size, at, _v in c.without_sight(9, set(), set())])
        for one, other in ((forest, c.at(str(cut))), (c.at(str(cut)), forest)):
            like = e.ask("like", str(c.database), one, 100)
            assert like[0] == other and len(like) < 4 and one not in like
        c.set_sight([(c.at(str(cut)), 1, 1.0, b"")])
        assert e.ask("search", str(c.database), "skog", 100, [forest]) == [forest] and e.ask("search", str(c.database), "skog", 100, []) == []
        other = Catalog(tmp_path / "other.db", None, None)      # another library asks the same process
        other.close()
        assert e.ask("search", str(tmp_path / "other.db"), "skog", 100) == [] and e.ask("search", str(c.database), "skog", 100)[0] == forest
        c.set_sight([(c.at(str(folder / "015.jpg")), 1, 1.0, b"")])                 # new in the library: it is read again
        assert Path(c.path(e.ask("search", str(c.database), "foss", 100)[0])).stem != "015"
    finally:
        e.close()
        c.close()


class Fake:
    """Sees nothing, and finds the pictures with the word in the name."""
    broken = False

    def __init__(self, *_a):
        self.asked, self.gate = [], threading.Event()
        self.gate.set()

    def ask(self, name, *given):
        self.asked.append((name, *given[1:]))
        if name == "see":
            self.gate.wait(5)
            assert len(given[0]) == 224 * 224 * 3
            return b"\0" * 1536
        if name == "like":
            if self.broken:
                raise ValueError("no")
            import sqlite3
            with sqlite3.connect(given[0]) as db:
                return [r[0] for r in db.execute("SELECT id FROM files WHERE id != ? ORDER BY name DESC LIMIT 2", (given[1],))]
        if name == "search":
            import sqlite3
            fine = given[3]
            with sqlite3.connect(given[0]) as db:
                rows = db.execute("SELECT id FROM files WHERE name LIKE ? ORDER BY name DESC", (f"%{given[1]}%",))
                return [r[0] for r in rows if fine is None or r[0] in fine]

    def close(self): pass


@pytest.fixture
def smart(win, monkeypatch):  # noqa: F811
    fake = Fake()
    monkeypatch.setattr(module, "Engine", lambda *a: fake)
    monkeypatch.setattr(module.parts, "ready", lambda *a: True)
    monkeypatch.setattr(module.parts, "usable", lambda: True)
    win.engine = fake
    open_local(win)
    return win


def choose(win, place):  # noqa: F811
    win.where.setCurrentIndex(win.where.findData(place))
    win.where.activated.emit(win.where.currentIndex())


def test_it_asks_first_and_then_searches_with_enter(smart, monkeypatch):
    win, answers = smart, [0, 1]  # noqa: F811
    monkeypatch.setattr(ContentDialog, "exec", lambda self: answers.pop(0))
    choose(win, w.CONTENT)
    assert not win.conf["content"] and win.where.currentData() == w.ANY                    # no, thank you
    choose(win, w.CONTENT)
    assert win.conf["content"] and "motiv" in win.search.placeholderText()
    win.until(lambda: win.seeing.state == module.DONE)
    assert win.catalog.seen_facts() == {"left": 0, "seen": 4} and sum(a[0] == "see" for a in win.engine.asked) == 4
    win.search.setText("2024")
    win._typed()
    assert not win._pause.isActive()                                                    # not at each letter
    win._search()
    win.until(lambda: len(win.box.loaded_assets()) == 3 and not win._on_way)
    assert win.box.view_data.ranked
    ids = [a.id for a in win.box.loaded_assets()]
    assert [Path(win.catalog.path(i)).name for i in ids] == [f"IMG_2024051{n}_120000.jpg" for n in (2, 1, 0)]       # the best first
    win._want({"to": "2024-05-11"})
    win._look_up()
    win.until(lambda: len(win.box.loaded_assets()) == 2 and not win._on_way)
    win._leave_hits()
    win.until(lambda: len(win.box.loaded_assets()) == 4)


def test_pictures_with_something_like_it_in_them(smart, monkeypatch):
    win = smart
    from test_alike import scene
    for n, p in enumerate(win.paths):           # nothing that looks the same
        scene(n).save(p)
    win.refresh()
    said = []
    win.toast = lambda text, *_a, **_k: said.append(text)
    one = win.box.loaded_assets()[0]
    win.find_alike(one)
    win.until(lambda: said)
    assert "Slå på smart søk" in said[0] and not any(a[0] == "like" for a in win.engine.asked)
    monkeypatch.setattr(ContentDialog, "exec", lambda self: 1)
    assert win.start_content()
    win.until(lambda: win.seeing.state == module.DONE)
    win.find_alike(one)
    win.until(lambda: win.box.view_data and len(win.box.view_data.sections) == 2)
    here, more = win.box.view_data.sections
    assert here.assets[0].id == one.id and more.title == "Lignende innhold" and len(more.assets) == 2 and len(said) == 1
    win.engine.broken = True                    # the rest is found all the same
    win.find_alike(one)
    win.until(lambda: len(said) == 2)
    assert said[1] == "Fant ingen andre som ligner."


def test_turning_it_off_leaves_the_search_and_starts_nothing(smart, monkeypatch):
    win, s = smart, smart.seeing  # noqa: F811
    monkeypatch.setattr(ContentDialog, "exec", lambda self: 1)
    monkeypatch.setattr(module.parts, "remove", lambda folder: None)
    choose(win, w.CONTENT)
    win.until(lambda: s.state == module.DONE)
    win.search.setText("2024")
    win._search()
    win.until(lambda: len(win.box.loaded_assets()) == 3 and not win._on_way)
    win._use_content(False)
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert win.where.currentData() == w.ANY and s.engine is None and s.state == module.OFF
    assert not s.view(win.catalog, "2024", {}).sections and s.engine is None


def test_new_pictures_are_seen_and_a_pause_holds(smart):
    win, s = smart, smart.seeing  # noqa: F811
    s._catalog, s._thumbs = win.catalog, win.thumbs
    s.turn_on()
    win.until(lambda: s.state == module.DONE)
    s.pause()
    picture(win.pictures / "ny.jpg", "#aa2211")
    win.refresh()
    win.until(lambda: len(win.box.loaded_assets()) == 5 and not win.finder.running)
    assert win.catalog.seen_facts()["left"] == 1
    win._look_for_content()
    assert s.state == module.PAUSED and win.content_strip.isVisible()
    s.go_on()
    win.until(lambda: s.state == module.DONE)
    assert win.catalog.seen_facts()["left"] == 0 and not win.content_strip.isVisible()


def test_it_waits_while_faces_are_found(smart, monkeypatch):
    win, s = smart, smart.seeing  # noqa: F811
    win.conf["content"] = True
    win.engine.gate.clear()
    win._look_for_content()
    win.until(lambda: any(a[0] == "see" for a in win.engine.asked))
    win.recognition.state = module.WORKING
    win._look_for_content()
    assert s.state == module.WAITING
    win.engine.gate.set()
    win.until(lambda: not s._thread.is_alive() and s.facts == win.catalog.seen_facts())
    left, every = s.facts["left"], sum(s.facts.values())
    strip = win.content_strip
    assert win.catalog.seen_facts()["left"] == left and strip.isVisible() and strip.line.isVisible() and strip.line.part == (every - left) / every
    assert strip.text.text() == "Innholdssøk venter" and strip.go.isVisible() and not strip.pause.isVisible()
    paused = []
    s.first.connect(lambda: paused.append(1))
    strip.go.click()                            # this one first
    assert paused and win.recognition.state == module.PAUSED and win.conf["faces_after"]
    assert win.face_strip.text.text() == "Ansiktssøk venter"
    went = []
    monkeypatch.setattr(win.recognition, "go_on", lambda: went.append(s.state) or win.conf.update(faces_after=False))
    win.until(lambda: went)                     # the faces go on by themselves, when this is done
    assert went == [module.DONE] and win.catalog.seen_facts()["left"] == 0


def test_it_starts_even_if_the_faces_stop_at_once(smart):
    win, s = smart, smart.seeing  # noqa: F811
    win.conf["content"] = True
    win.engine.gate.clear()
    win._look_for_content()
    win.until(lambda: any(a[0] == "see" for a in win.engine.asked))
    win.recognition.state = module.WORKING
    win._look_for_content()
    assert s.state == module.WAITING and s._thread.is_alive()   # the one before is still at a picture
    win.recognition.state = module.OFF
    win._look_for_content()
    assert s.state == module.WORKING
    win.engine.gate.set()
    win.until(lambda: s.state == module.DONE and win.catalog.seen_facts()["left"] == 0)


def test_a_pause_from_last_time_tells_how_much_is_left(smart):
    win, s = smart, smart.seeing  # noqa: F811
    win.conf.update(content=True, content_paused=True)
    win.recognition.state = module.WORKING
    win._look_for_content()
    win.until(lambda: s.facts["left"] == 4)
    assert s.state == module.PAUSED and win.content_strip.isVisible() and win.content_strip.line.part == 0
    assert "0 av 4 bilder" in win._seen_so_far()


def test_only_the_model_is_fetched_when_another_one_is_chosen(tmp_path):
    small, large = parts.of("buffalo_s"), parts.of("antelopev2")
    assert parts.missing(tmp_path, small) == small and parts.size(small) < 50_000_000 < 300_000_000 < parts.size(large)
    (tmp_path / parts.LIBRARIES).mkdir()
    (tmp_path / "ready").write_text(parts.stamp(parts.USUAL))
    assert parts.ready(tmp_path) and not parts.ready(tmp_path, parts.stamp("buffalo_s"))
    assert [p.name for p in parts.missing(tmp_path, small)] == ["detection.onnx", "recognition.onnx"]
    (tmp_path / "ready").write_text("0")
    assert parts.missing(tmp_path, small) == small


def test_the_switch_in_the_settings_says_how_it_goes(smart, monkeypatch):
    from ui.settings_dialog import SettingsDialog
    win, answers, said = smart, [0, 1], []  # noqa: F811
    monkeypatch.setattr(ContentDialog, "exec", lambda self: answers.pop(0))

    def turn(dialog):
        said.append(dialog.content_state.text())
        dialog.content.click()
        said.append(dialog.content_state.text())
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", turn)
    win.open_settings()
    assert not win.conf["content"]                  # no, thank you
    win.open_settings()
    win.until(lambda: win.seeing.state == module.DONE)
    monkeypatch.setattr("ui.window.ask", lambda *a: False)
    win.open_settings()
    assert not win.conf["content"] and said == ["Av.", "Starter når du lagrer."] * 2 + ["På. Alle bildene er sett gjennom.", "Stopper når du lagrer."]


def test_everything_is_also_what_is_in_the_pictures(smart, monkeypatch):
    """The words found by name come at once, and those with it in them below, a moment after."""
    win = smart
    monkeypatch.setattr(ContentDialog, "exec", lambda self: 1)
    assert win.start_content()
    win.until(lambda: win.seeing.state == module.DONE)
    usual, ids = win.engine.ask, [a.id for a in win.box.loaded_assets()]
    first = next(i for i in ids if win.catalog.path(i).endswith("20240510_120000.jpg"))

    def ask(name, *given):
        if name == "search":
            win.engine.asked.append((name, *given[1:]))
            return [i for i in reversed(ids) if given[3] is None or i in given[3]]
        return usual(name, *given)
    monkeypatch.setattr(win.engine, "ask", ask)
    win.search.setText("fjell")                         # in no name
    win._typed()
    win.until(lambda: win._on_hits() and win._make.whole and not win._on_way)
    assert [a.id for a in win.box.loaded_assets()] == ids[::-1] and win.box.view_data.ranked
    win.catalog.change_labels([first], ["Fjell"], [])
    win.search.setText("fjel")
    win._typed()
    win.until(lambda: win._make.words == "fjel" and win._make.whole and not win._on_way)
    named, inside = win.box.view_data.sections
    assert named.count == 1 and inside.count == 3 and first not in [a.id for a in inside.assets] and not win.box.view_data.ranked
    assert "href=\"inside\"" in win.view_count.text()
    win.until(lambda: len(win.box.loaded_assets()) == 4)        # the month is still fetched as before
    before = len(win.engine.asked)
    win.search.setText("IMG_2024")                      # the name of a file says nothing about what is in it
    win._typed()
    win.until(lambda: win._make.words == "IMG_2024" and not win._on_way)
    assert win._make.inside is None and len(win.engine.asked) == before


def test_which_words_may_say_what_is_in_a_picture():
    from core.wanted import describes
    assert all(map(describes, ("fjell", "barn på 17. mai", "hund/katt", "Kari", "snø")))
    assert not any(map(describes, ("2024", "IMG_1234", "bilde.jpg", "fje*", "DSC0012", "a", "")))


def test_hits_by_name_stay_when_the_other_search_fails_or_the_user_goes_on(smart, monkeypatch):
    win, said = smart, []
    monkeypatch.setattr(ContentDialog, "exec", lambda self: 1)
    assert win.start_content()
    win.until(lambda: win.seeing.state == module.DONE)
    win.catalog.change_labels([win.box.loaded_assets()[0].id], ["Fjell"], [])
    usual = win.engine.ask

    def ask(name, *given):
        if name == "search":
            raise ValueError("no")
        return usual(name, *given)
    monkeypatch.setattr(win.engine, "ask", ask)
    monkeypatch.setattr(win, "toast", lambda text, *_a, **_k: said.append(text))
    win.search.setText("fjell")
    win._typed()
    win.until(lambda: said)
    assert win.box.view_data.total == 1 and len(said) == 1 and win._make.inside is None        # and it is not tried again
    monkeypatch.setattr(win.engine, "ask", usual)
    win.search.setText("fjel")
    win._typed()
    win.until(lambda: win._make.words == "fjel" and win._inside.isActive())
    win._show_people()
    win._inside.stop()
    win._look_inside()
    assert win.middle.currentWidget() is win.people and not win._make.whole                    # nobody is taken away from there
