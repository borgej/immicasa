"""Finding pictures by what is written in them."""

import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ui.reading as module
import ui.seeing as seeing
from core import parts
from core.wanted import ANY, WRITTEN, alike, nearly, plain
from test_look import choose, smart  # noqa: F401 (a fixture)
from test_ui import app  # noqa: F401 (a fixture)
from test_ui_local import win  # noqa: F401 (a fixture)
from ui.faces import DONE, OFF, PAUSED, WAITING, WORKING

MODELS = Path(__file__).parent.parent / "modell" / "text"


def test_letters_that_are_read_for_each_other():
    assert plain("Blåbær & RØMMEGRØT, 1000 kr") == plain("blabaer rømmegrφt looo kr")
    text = plain("Tromsφ Blåboer Kjere bestemor")
    assert nearly(plain("Tromsø"), text) and nearly(plain("blåbær"), text) and nearly(plain("kjære"), plain("Kjcere"))
    assert nearly("best", text) and not nearly(plain("bensin"), text) and not nearly("tran", text)      # short words must be right


def test_the_same_line_read_twice():
    assert alike("Velkommen til Tromsø", "Velkomnen til Tromsφ") and alike("SKI", "ski") and not alike("ski", "sko")
    assert not alike("Runde 12345", "Runde 12346") and not alike("Velkommen til Tromsø", "Velkommen til Bodø")


def test_the_parts_are_whole():
    for model in parts.READERS:
        assert [p.name for p in parts.reader(model)[:3]] == ["detection.onnx", "recognition.onnx", "letters.yml"]
        assert all(len(p.sha256) == 64 and p.url.startswith("https://") for p in parts.reader(model))


@pytest.mark.skipif(not (MODELS / "small" / "recognition.onnx").exists(), reason="the model is not here")
def test_it_reads_norwegian(app):  # noqa: F811
    pytest.importorskip("onnxruntime")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from core.engine import Engine
    from ui.faces import pixels_of
    image = QImage(900, 300, QImage.Format.Format_RGB888)
    image.fill(QColor("#f3ecd8"))
    p = QPainter(image)
    font = QFont("Segoe UI")
    font.setPixelSize(40)
    p.setFont(font)
    p.setPen(Qt.GlobalColor.black)
    p.drawText(60, 90, "Gratulerer med dagen")
    p.drawText(60, 200, "Rømmegrøt på hytta")
    p.end()
    engine = Engine(MODELS / "small", None, "read")         # the real one, in a process of its own
    try:
        engine.ask("ready")
        assert [r[0] for r in engine.ask("read", *pixels_of(image))] == ["Gratulerer med dagen", "Rømmegrøt på hytta"]
        image.fill(QColor("#808080"))
        assert engine.ask("read", *pixels_of(image)) == []
    finally:
        engine.close()


class Fake:
    """Reads the same everywhere, a little wrong."""

    def __init__(self):
        self.asked, self.gate = [], threading.Event()
        self.gate.set()

    def ask(self, name, *given):
        self.asked.append(name)
        if name == "read":
            self.gate.wait(5)
            assert len(given[0]) == given[1] * given[2] * 3
            return [("Hotell Tromsφ", .95, [0] * 8), ("utydelig", .4, [0] * 8), ("G", .9, [0] * 8)]
        return True

    def close(self): pass


@pytest.fixture
def library(smart, monkeypatch):  # noqa: F811
    fake = Fake()
    monkeypatch.setattr(module, "Engine", lambda *a: fake)
    smart.reader = fake
    return smart


def test_it_reads_and_is_searched(library, monkeypatch):
    win = library  # noqa: F811
    monkeypatch.setattr(module.TextDialog, "exec", lambda self: 0)
    choose(win, WRITTEN)
    win._look_where()
    assert not win.conf["text"] and win.where.currentData() == ANY          # no, thank you
    monkeypatch.setattr(module.TextDialog, "exec", lambda self: 1)
    choose(win, WRITTEN)
    win._look_where()
    win.until(lambda: win.reading.state == DONE)
    c, n = win.catalog, win.reader.asked.count("read")
    assert win.conf["text"] and n and c.written_facts("small") == {"left": 0, "seen": n}

    def hits(text, place):
        choose(win, place)
        win.search.setText(text)
        win._look_up()
        win.until(lambda: win._make.asked[:2] == (text, place) and win.box.view_data and win.box.view_data.title.endswith(text))
        return win.box.view_data.total
    assert hits("tromsø", WRITTEN) == n and hits("hotel tromso", WRITTEN) == n and hits("hotell", ANY) == n
    assert hits("utydelig", WRITTEN) == 0 and hits("*hotell", ANY) == 0        # with a star the whole name must fit
    c.sure_of_written(.3, .3)
    hits("tromsø", WRITTEN)                     # it is searched for anew
    assert hits("utydelig", WRITTEN) == n
    asset = c.db.execute("SELECT file FROM written").fetchone()[0]
    assert c.asset(asset)["written"] == [("Hotell Tromsφ", None), ("utydelig", None)]                      # a single sign is not writing
    assert c.written_facts("medium")["left"] == n                                          # another model reads it all once more


def test_it_is_the_last_in_the_line(library, monkeypatch):
    win = library  # noqa: F811
    r, s = win.reading, win.seeing
    win.conf.update(content=True, text=True)
    win.engine.gate.clear()
    win.reader.gate.clear()
    win._look_for_content()
    assert s.state == WORKING and r.state == WAITING and win.text_strip.text.text() == "Tekstlesing venter"
    win.text_strip.go.click()                   # this first
    assert s.state == PAUSED and win.conf["content_after"] and r.state == WORKING
    assert seeing.words(s)[0] == "Innholdssøk venter"
    win.engine.gate.set()
    win.reader.gate.set()
    win.until(lambda: s.state == DONE and win.catalog.seen_facts()["left"] == 0)       # it went on by itself
    assert not win.conf["content_after"] and not win.conf["content_paused"]
    win.until(lambda: r.state == DONE and win.catalog.written_facts("small")["left"] == 0)


def test_text_starts_when_the_faces_and_the_content_are_done(library):
    win = library  # noqa: F811
    r, s = win.reading, win.seeing
    win.conf.update(content=True, text=True)
    win.recognition.state = WORKING
    win._look_for_content()
    assert s.state == WAITING and r.state == WAITING
    win.recognition.state = OFF
    win._look_for_content()
    win.until(lambda: s.state == DONE and r.state == DONE)
    asked = win.reader.asked.count("read")
    win.until(lambda: not r.running and not s.running)
    assert win.reader.asked.count("read") == asked == win.catalog.written_facts("small")["seen"]


def test_a_pause_by_the_user_holds(library):
    win = library  # noqa: F811
    win.conf.update(content=True, content_paused=True, text=True)
    win._look_for_content()
    win.until(lambda: win.reading.state == DONE)
    assert win.seeing.state == PAUSED and win.conf["content_paused"]


def test_play_on_a_paused_one_puts_it_first(library):
    win = library  # noqa: F811
    r, s = win.reading, win.seeing
    win.conf.update(content=True, text=True)
    win.engine.gate.clear()
    win.reader.gate.clear()
    win._look_for_content()
    win.text_strip.go.click()
    assert s.state == PAUSED and r.state == WORKING
    win.content_strip.go.click()                # no, this one all the same
    assert s.state == WORKING and r.state == WAITING and not win.conf["content_after"]
    win.engine.gate.set()
    win.reader.gate.set()
    win.until(lambda: s.state == DONE and r.state == DONE)


def test_waiting_since_the_version_before(app, tmp_path, monkeypatch):  # noqa: F811
    from core import settings
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    (tmp_path / "settings.json").write_text('{"faces": "on", "faces_paused": true, "faces_after": true}')
    assert settings.load()["faces_after"] == "content"


def test_the_page_in_the_settings(library, monkeypatch):
    win = library  # noqa: F811
    monkeypatch.setattr(module.TextDialog, "exec", lambda self: 1)
    import ui.window as w

    def exec_(self):
        self.text.setChecked(True)
        self.reader.setCurrentIndex(self.reader.findData("tiny"))
        self.text_sure.slider.setValue(35)
        return 1
    monkeypatch.setattr(w.SettingsDialog, "exec", exec_)
    win.open_settings()
    win.until(lambda: win.reading.state == DONE)
    assert win.conf["text"] and win.conf["text_model"] == "tiny" and win.conf["text_sure"] == .35
    lines, words = win.catalog.db.execute("SELECT lines, words FROM written").fetchone()
    assert len(json.loads(lines)) == 3 and plain("utydelig") in words


def video(win, image=None):
    from test_film import avi
    from test_local import write
    write(win.pictures / "Film" / "fest.avi", avi(frames=300, image=image))            # twenty seconds, the same all the way
    win.find_pictures()
    find = lambda: next((r["id"] for r in win.catalog.db.execute("SELECT id, path FROM files WHERE whole") if r["path"].endswith("fest.avi")), None)
    win.until(lambda: not win.finder.running and find())
    return find()


def test_text_in_a_video(library):
    win = library  # noqa: F811
    film, c = video(win), win.catalog
    win.conf["text"] = True
    win._look_for_text()
    win.until(lambda: win.reading.state == DONE)
    images = win.reader.asked.count("read")
    assert win.reading.facts == {"left": 0, "seen": images} and c.written_in(film) == []        # not unless asked for
    win.conf.update(text_film=True, text_film_every=2, text_film_most=10)
    win._look_for_text()
    win.until(lambda: win.reading.state == DONE and win.reading.facts["seen"] == images + 1)
    assert win.reader.asked.count("read") == images + 10                                         # every other second
    assert c.written_in(film) == [("Hotell Tromsφ", 1000)]                                      # once, and where
    from ui.info import Link
    win.viewer.facts.show_facts([("text", "Tekst i videoen", "", ("times", c.asset(film)["written"], ""))])
    went = []
    win.viewer.facts.linked.connect(went.append)
    win.viewer.facts.findChildren(Link)[-1].click()
    assert went == [("time", 1000, "")]
    c.read_films_again()
    assert c.written_facts("small", True)["left"] == 1 and c.written_facts("small")["left"] == 0 and c.written_in(film)


def test_the_videos_in_the_settings(library, monkeypatch):
    win = library  # noqa: F811
    film = video(win)
    win.conf["text"] = True
    win._look_for_text()
    win.until(lambda: win.reading.state == DONE)
    import ui.window as w
    todo = [lambda d: d.text_film.setChecked(True), lambda d: (d.read_tuned["text_film_every"].slider.setValue(4), d.films_again.setChecked(True)),
            lambda d: d.read_tuned["text_film_sure"].slider.setValue(35)]

    def exec_(self):
        todo.pop(0)(self)
        return 1
    monkeypatch.setattr(w.SettingsDialog, "exec", exec_)
    times = lambda: win.reader.asked.count("read")
    before = times()
    win.open_settings()
    win.until(lambda: win.reading.state == DONE and win.catalog.written_in(film))
    assert times() == before + 4                # every fifth second
    win.open_settings()
    win.until(lambda: win.reading.state == DONE and times() == before + 9)
    win.open_settings()
    win.until(lambda: len(win.catalog.written_in(film)) == 2)
    assert times() == before + 9                # nothing had to be read again


@pytest.mark.skipif(not (MODELS / "small" / "recognition.onnx").exists(), reason="the model is not here")
def test_a_real_video_is_read(app, tmp_path):  # noqa: F811
    pytest.importorskip("onnxruntime")
    from PySide6.QtGui import QColor, QImage, QPainter
    from core.engine import Engine
    from test_film import avi
    from ui.theme import font
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(QColor("#305030"))
    p = QPainter(image)
    p.setFont(font(36))
    p.setPen(QColor("white"))
    p.drawText(60, 180, "Velkommen til bryllup")
    p.end()
    (tmp_path / "a.avi").write_bytes(avi(frames=150, image=image))
    engine = Engine(MODELS / "small", None, "read")
    reading = type("R", (), {"conf": {"text_film_every": 3, "text_film_most": 60}})()
    try:
        ((said, sure, at),) = module.Reading._in_video(reading, threading.Event(), engine, str(tmp_path / "a.avi"))
    finally:
        engine.close()
    assert said == "Velkommen til bryllup" and sure > .9 and 0 < at < 10000


def test_only_the_work_that_goes_on_moves(library):
    win = library  # noqa: F811
    win.conf.update(content=True, text=True)
    win.engine.gate.clear()
    assert win._part_done() is None
    win._look_for_content()
    assert win.content_strip.icon.moving and not win.text_strip.icon.moving and not win.face_strip.icon.moving
    win.until(lambda: win.seeing.facts["left"])
    assert 0 <= win._part_done() < 1
    win.engine.gate.set()
    win.until(lambda: win.seeing.state == DONE and win.reading.state == DONE)
    assert win._part_done() is None and not win.text_strip.icon.moving


def test_windows_takes_the_progress(app):  # noqa: F811
    import ctypes
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget
    from ui import taskbar
    if not ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None):
        pytest.skip("no taskbar on the desktop of the tests: run it with CI=1")
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    there = taskbar._taskbar()
    assert there and taskbar._call(there, taskbar._STATE, ctypes.c_void_p(int(window.winId())), ctypes.c_int(taskbar.NORMAL)) >= 0
    parts_done = [.5, None]
    progress = taskbar.TaskbarProgress(window, lambda: parts_done.pop(0))
    progress.tell()
    assert progress._shown
    progress.tell()
    assert not progress._shown
    window.close()
