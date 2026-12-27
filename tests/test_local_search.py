"""Searching the pictures on the PC in one kind of place, with * and ?, and between dates."""

import os
from datetime import datetime

import pytest

from core import wanted as w
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, picture, win  # noqa: F401
from ui import window as window_module
from ui.search_dialog import LocalSearch


def test_words_and_patterns():
    assert w.named("img_2024*", "IMG_20240513.jpg") and w.named("*.jpg", "a.JPG") and w.named("img_?", "IMG_1.png")
    assert not w.named("img_?", "IMG_12.png") and not w.named("2024*", "IMG_2024.jpg") and w.named("2024", "IMG_2024.jpg")
    assert w.named("a[1]*", "A[1]b.jpg") and not w.named("a[1]*", "A1b.jpg")
    assert w.foldered("fer*", "D:\\Bilder\\Ferie") and w.foldered("ilder\\fer", "D:\\Bilder\\Ferie") and not w.foldered("er*", "D:\\Bilder\\Ferie")
    assert w.fits("å?e", "Åse") and not w.fits("*", None)


@pytest.fixture
def some(win):  # noqa: F811
    open_local(win)
    for folder, name, changed in (("Strand", "IMG_20230105_120000.jpg", 2023), ("Fjell", "strand_20240710_120000.jpg", 2024), ("Fjell", "IMG_20240712_120000.jpg", 2025)):
        path = win.pictures / folder / name
        picture(path)
        at = datetime(changed, 8, 1, 12).timestamp()
        os.utime(path, (at, at))
    win.refresh()
    win.until(lambda: len(win.box.loaded_assets()) == 7 and not win.finder.running)
    return win


def found(win, text="", where="", **wanted):  # noqa: F811
    from core.library import search_view
    view = search_view(win.catalog, text, False, where=where, wanted=wanted)
    return sorted(os.path.basename(win.catalog.path(a.id)) for s in view.sections for a in (s.assets if s.assets is not None else view.load(s))
                  if "Strand" in str(win.catalog.path(a.id)) or "Fjell" in str(win.catalog.path(a.id)))


def test_only_in_names_folders_labels_captions_or_people(some):
    c = some.catalog
    in_folder, in_name = "IMG_20230105_120000.jpg", "strand_20240710_120000.jpg"
    assert found(some, "strand") == sorted([in_folder, in_name])
    assert found(some, "strand", w.NAME) == [in_name] and found(some, "strand", w.FOLDER) == [in_folder]
    other = next(r["id"] for r in c.db.execute("SELECT id, name FROM files") if r["name"].startswith("IMG_20240712"))
    c.update_assets([other], description="På stranden i juli")
    assert found(some, "strand", w.CAPTION) == found(some, "?å*juli", w.CAPTION) == ["IMG_20240712_120000.jpg"]
    assert found(some, "strand", w.CAPTION) == ["IMG_20240712_120000.jpg"]

    with c.write() as db:

        db.execute("INSERT INTO tags VALUES (?, 'Ferie/Strand')", (other,))
    assert found(some, "str*", w.LABEL) == ["IMG_20240712_120000.jpg"] and found(some, "erie", w.PERSON) == []
    assert found(some, "img_2024*") == ["IMG_20240712_120000.jpg"] and len(found(some, "str*")) == 3


def test_between_dates(some):
    assert found(some, **{"from": "2024-07-10", "to": "2024-07-10"}) == ["strand_20240710_120000.jpg"]
    assert found(some, to="2023-12-31") == ["IMG_20230105_120000.jpg"]
    assert found(some, changed_from="2025-08-01", changed_to="2025-08-01") == ["IMG_20240712_120000.jpg"]
    assert found(some, "strand", changed_to="2023-08-01") == ["IMG_20230105_120000.jpg"]
    assert found(some, changed_from="1960-01-01", changed_to="1961-01-01") == []


def test_the_window_for_it_and_the_way_back(some, monkeypatch):
    win, whole = some, len(some.box.loaded_assets())  # noqa: F811
    assert win.where.isVisible() and win.b_filters.isVisible() and not win.mode.isVisible()

    def answer(self):
        assert isinstance(self, LocalSearch)
        self.taken[0][0].setChecked(True)
        self.taken[1][0].setChecked(True)
        self.taken[0][1].setDate(window_module.QDate(2024, 7, 11) if hasattr(window_module, "QDate") else self.taken[0][1].date().fromString("2024-07-11", "yyyy-MM-dd"))
        self.taken[1][1].setDate(self.taken[0][1].date().addDays(-5))       # the wrong way round
        return 1
    monkeypatch.setattr(LocalSearch, "exec", answer)
    win.ask_wanted()
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    assert "(1)" in win.b_filters.text() and "11.07.2024" in win.view_title.text()
    win.search.setText("finnes ikke")
    win._look_up()
    win.until(lambda: not win.box.loaded_assets())
    win.search.clear()
    win._typed()                                                # the words are gone, the dates still hold
    win.until(lambda: len(win.box.loaded_assets()) == 1)
    win._drop_search()
    win.until(lambda: len(win.box.loaded_assets()) == whole)
    assert not win.wanted and "(" not in win.b_filters.text()


def test_the_choice_beside_the_field_searches_at_once(some):
    win = some  # noqa: F811
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: len(win.box.loaded_assets()) == 2)
    win.where.setCurrentIndex(win.where.findData(w.FOLDER))
    win.where.activated.emit(win.where.currentIndex())
    win.until(lambda: len(win.box.loaded_assets()) == 1)


def test_names_that_are_hidden_among_all_the_others(some, monkeypatch):
    win, c = some, some.catalog  # noqa: F811
    assert w.patterns(" Skjermbilde *; ;Screenshot *;*") == ("skjermbilde *", "screenshot *") and w.like("100%_*") == "100\\%\\_%"
    assert not win.b_hidden.isVisible()
    win.conf["hide_names"] = "Strand_*; IMG_2023*"
    win.hide_names()
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert win.b_hidden.isVisible() and win.act_hide.isChecked() and win.box.view_data.total == 4
    assert found(win, "strand", w.NAME) == ["strand_20240710_120000.jpg"]                       # looked for, and shown
    assert sum(b["count"] for b in c.buckets(folder=str(win.pictures / "Fjell"))) == 2          # and in its folder
    star = next(r["id"] for r in c.db.execute("SELECT id, name FROM files") if r["name"].startswith("strand_"))
    c.update_assets([star], isFavorite=True)
    assert found(win, favorite=True) == ["strand_20240710_120000.jpg"]
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: len(win.box.loaded_assets()) == 2)
    win.hide_names()                                            # while something else is shown: the way back is not to the old pictures
    win._leave_hits()
    win.until(lambda: len(win.box.loaded_assets()) == 7)
    assert not win.b_hidden.isVisible()
    win.conf["hide_names"] = " ; "
    win.hide_names()
    assert not win.conf["hide"] and not win.act_hide.isChecked()


def test_the_same_in_immich():
    from types import SimpleNamespace

    from core.library import load_all, timeline_view
    names = {"a": "Screenshot 1.png", "b": "IMG_1.jpg", "c": "my Screenshot 2.png", "d": "Screenshot 3.png"}
    month = {"a": "2024-05", "b": "2024-05", "c": "2024-05", "d": "2024-04"}
    asked = []

    def bucket(day, **_f):
        ids = [i for i in names if month[i] == day[:7]]
        n = len(ids)
        return {"id": ids, "fileCreatedAt": [day] * n, "isImage": [True] * n, "isFavorite": [False] * n, "ratio": [1.0] * n, "duration": [None] * n,
                "thumbhash": [None] * n, "ownerId": ["me"] * n}

    def search(query, smart, page, size, **f):
        asked.append((query, smart, f))
        return {"items": [{"id": i, "ownerId": "me", "originalFileName": n, "localDateTime": month[i] + "-01"} for i, n in names.items() if query in n.casefold()],
                "nextPage": None}
    c = SimpleNamespace(is_local=False, hidden=(), me=lambda: {"id": "me"}, bucket=bucket, search=search,
                        buckets=lambda **_f: [{"timeBucket": "2024-05-01", "count": 3}, {"timeBucket": "2024-04-01", "count": 1}])
    assert timeline_view(c, "").total == 4 and not asked
    c.hidden = ("screenshot *",)
    view = timeline_view(c, "")
    assert [(s.bucket, s.count) for s in view.sections] == [("2024-05-01", 2)] and [a.id for some in load_all(view) for a in some] == ["b", "c"]
    assert asked == [("screenshot ", False, {"visibility": "timeline", "withStacked": True})]
    assert timeline_view(c, "", album_id="x").total == 4 and len(asked) == 1
    names["d"] = "Øy 1.png"
    c.hidden = ("øy*",)
    assert timeline_view(c, "").total == 3


def test_norwegian_letters_and_only_another_type(some, monkeypatch):
    win, c = some, some.catalog  # noqa: F811
    picture(win.pictures / "ØYA 1.jpg")
    win.refresh()
    win.until(lambda: len(win.box.loaded_assets()) == 8 and not win.finder.running)
    c.hidden = ("øya*",)
    from core.library import timeline_view
    assert timeline_view(c, "").total == 7
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: len(win.box.loaded_assets()) == 2)

    def answer(self):
        self.kinds.setCurrentIndex(self.kinds.findData("video"))
        return 1
    monkeypatch.setattr(LocalSearch, "exec", answer)
    win.ask_wanted()
    win.until(lambda: not win.box.loaded_assets() and not win._on_way)
