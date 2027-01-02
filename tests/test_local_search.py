"""Searching the pictures on the PC in one kind of place, with * and ?, and between dates."""

import os
from datetime import datetime

import pytest

from core import wanted as w
from tests.test_ui import app  # noqa: F401
from tests.test_ui_local import open_local, picture, win  # noqa: F401
from ui import window as window_module
from PySide6.QtWidgets import QLabel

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


def hide(win, on: bool) -> None:  # noqa: F811
    """As the settings do it."""
    before = win._hides()
    win.conf |= {"hide": on, "shots": win.conf["shots"] or on}
    win._use_shots(before)


def test_screenshots_are_hidden_among_all_the_others(some, monkeypatch):
    from core.library import timeline_view
    win, c = some, some.catalog  # noqa: F811
    ids = lambda view: [a.id for s in view.sections for a in (s.assets if s.assets is not None else view.load(s))]
    assert LocalSearch(win, c, win.tasks, {"shots": True}, []).wanted == {}                      # nothing is hidden, and nothing to choose
    assert w.patterns(" Skjermbilde *; ;Screenshot *;*") == ("skjermbilde *", "screenshot *")
    win.conf["hide_names"] = "Strand_*; IMG_2023*"
    hide(win, True)
    win.until(lambda: len(win.box.loaded_assets()) == 4)
    assert win.box.view_data.total == 4
    assert found(win, "strand", w.NAME) == [] and found(win, "strand") == []                      # nor in a search
    assert found(win, "strand", w.NAME, shots=True) == ["strand_20240710_120000.jpg"]           # unless they are asked for
    assert sum(b["count"] for b in c.buckets(folder=str(win.pictures / "Fjell"))) == 2          # and in its folder
    star = next(r["id"] for r in c.db.execute("SELECT id, name FROM files") if r["name"].startswith("strand_"))
    c.update_assets([star], isFavorite=True)
    assert found(win, favorite=True) == [] and found(win, favorite=True, shots=True) == ["strand_20240710_120000.jpg"]
    assert ids(timeline_view(c, "x", isFavorite=True)) == [star]                                # among the favorites
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: win.box.view_data and win.box.view_data.total == 0 and "Filtre" in win.box.message)

    def include(dialog):
        dialog.shots.setChecked(True)
        return 1
    monkeypatch.setattr(LocalSearch, "exec", include)
    win.ask_wanted()
    assert win.wanted == {"shots": True} and win.b_filters.text().endswith("(1)")
    win.until(lambda: len(win.box.loaded_assets()) == 2 and "også skjermbilder" in win.box.view_data.title)
    win.search.clear()
    win._typed()                                                # the tick holds without words too: everything, with the screenshots
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 7)
    assert win.wanted == {"shots": True} and win.view_title.text() == "Alle bilder, også skjermbilder"
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: win._on_hits() and len(win.box.loaded_assets()) == 2)
    hide(win, False)                                            # while something else is shown: the way back is not to the old pictures
    assert not win.wanted                                       # and nothing to include
    win._leave_hits()
    win.until(lambda: len(win.box.loaded_assets()) == 7)


def test_the_label_on_screenshots(some, monkeypatch):
    win, c = some, some.catalog  # noqa: F811
    name = {r["name"]: r["id"] for r in c.db.execute("SELECT id, name FROM files")}
    mine, theirs = (next(i for n, i in name.items() if n.lower().startswith(p)) for p in ("strand_", "img_2023"))
    c.in_files = True
    c.change_labels([mine], ["Skjermbilde"], [])            # by hand, from before
    c.db.execute("SELECT 1")
    assert c.label_shots(("strand_*", "img_2023*"), "Skjermbilde") and c.labelled("Skjermbilde") == 3
    assert c.unwritten() == [mine] == c.only_here()         # the files are not written to because of this
    c.change_labels([theirs], [], ["Skjermbilde"])          # that is no screenshot
    assert c.label_shots(("strand_*", "img_2023*"), "Skjermbilde") == 0 and c.labelled("Skjermbilde") == 2
    assert c.label_shots(("strand_*", "img_2023*"), "Skjerm") and c.labelled("Skjerm") == 3 and c.labels_of([mine]) == {"Skjermbilde": 1, "Skjerm": 1}
    assert c.label_shots(("fjell",), "Skjerm") and c.labelled("Skjerm") == 2       # the folder
    assert c.label_shots((), "") == 2 and c.labelled("Skjerm") == 0 and c.labelled("Skjermbilde") == 1


def test_what_is_said_by_hand_about_a_screenshot_stays(some):
    import os
    c = some.catalog
    a, b, other = [tuple(r) for r in c.db.execute("SELECT id, path FROM files WHERE name LIKE '%.jpg' ORDER BY path LIMIT 3")]
    names, label = ("*.jpg",), "Skjermbilde"
    c.label_shots(names, label)
    assert c.sidecar(a[0]) is None
    c.change_labels([a[0]], [label], [])                    # now it is the user's own
    c.change_labels([b[0]], [], [label])
    new = b[1][:-4] + " ny.jpg"
    os.rename(b[1], new)
    some.refresh()
    some.until(lambda: c.at(new) and not some.finder.running)
    assert label not in c.labels_of([c.at(new)])
    c.change_labels([other[0]], ["Tur"], [])
    assert c.sidecar(other[0])[0] == ["Tur"] and set(c.labels_of([other[0]])) == {label, "Tur"}
    c.label_shots((), "")
    assert label in c.labels_of([a[0]]) and c.labels_of([other[0]]) == {"Tur": 1}


def test_whole_folders_of_screenshots_and_their_place_in_the_list(some, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    from ui.settings_dialog import SettingsDialog
    win, c = some, some.catalog  # noqa: F811
    folder = win.pictures / "Fra telefonen" / "Diverse"
    picture(folder / "abc.png", "#123456")
    picture(win.pictures / "Fra telefonen 2" / "def.png", "#654321")
    win.refresh()
    win.until(lambda: c.at(str(folder / "abc.png")) and c.total() == 9 and not win.finder.running)
    spots = lambda: [i.text(0) for i in map(win.tree.topLevelItem, range(win.tree.topLevelItemCount()))]
    assert "Skjermbilder" not in spots()

    def use(dialog):
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda _p, _t, first: started.append(first) or str(folder.parent).replace("\\", "/"))
        for _ in range(2):                      # the same one twice is there once
            dialog._choose_folder()
        assert dialog.shots.isChecked() and dialog.values()["shots_folders"] == [str(folder.parent)]
        return 1
    started = []
    monkeypatch.setattr(SettingsDialog, "exec", use)
    win.open_settings()
    win.until(lambda: "Skjermbilder" in spots())
    assert started[0] == str(win.pictures) and c.labelled("Skjermbilde") == 1 and "Skjermbilde" in c.labels_of([c.at(str(folder / "abc.png"))])
    win.tree.setCurrentItem(win.tree.topLevelItem(spots().index("Skjermbilder")))
    win._open_item(win.tree.currentItem())
    win.until(lambda: win.box.view_data and win.box.view_data.total == 1)

    def drop(dialog):
        dialog.shots_folders.setCurrentRow(0)
        dialog._drop_folder()
        dialog.shots.setChecked(False)
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", drop)
    win.open_settings()
    win.until(lambda: "Skjermbilder" not in spots() and c.labelled("Skjermbilde") == 0)


def test_folders_of_screenshots_are_found_whatever_the_capitals():
    from core.wanted import below
    assert below("D:\\Bilder\\SKJERM Å", "d:\\bilder\\skjerm å") and below("D:\\", "D:\\Bilder") and below("D:\\", "D:\\") and below("D:\\a", "D:\\A\\b")
    assert not below("D:\\Bilder", "D:\\Bilder 2") and not below("D:\\Bilder\\a", "D:\\Bilder")


def test_the_pictures_follow_the_folders_and_the_name_of_the_label(some, monkeypatch):
    from ui.settings_dialog import SettingsDialog
    win, c = some, some.catalog  # noqa: F811
    folder = win.pictures / "Diverse"
    picture(folder / "abc.png", "#123456")
    win.refresh()
    win.until(lambda: c.at(str(folder / "abc.png")) and not win.finder.running)

    def choose(**new):
        def use(dialog):
            values = dialog.values() | new
            dialog.values = lambda: values
            return 1
        monkeypatch.setattr(SettingsDialog, "exec", use)
        win.open_settings()
    choose(shots=True, hide=True, hide_names="Finnes ikke*")
    win.until(lambda: win.catalog.hidden and win.box.view_data)
    win.tree.setCurrentItem(win._item_for(win.tree.invisibleRootItem(), ("timeline", "Alle bilder", {})))
    win._open_item(win.tree.currentItem())
    win.until(lambda: win.box.view_data)
    every = win.box.view_data.total
    choose(shots_folders=[str(folder).upper()])
    win.until(lambda: win.box.view_data and win.box.view_data.total == every - 1)       # out of sight without F5
    win.until(lambda: win._item_for(win.tree.invisibleRootItem(), ("shots",)))
    win.tree.setCurrentItem(win._item_for(win.tree.invisibleRootItem(), ("shots",)))
    win._open_item(win.tree.currentItem())
    win.until(lambda: win.box.view_data and win.box.view_data.total == 1)
    choose(shots_label="Skjerm")
    win.until(lambda: c.labelled("Skjerm") == 1)
    win.until(lambda: win.box.view_data and win.box.view_data.total == 1 and win.tree.currentItem() and win.tree.currentItem().text(0) == "Skjermbilder")
    choose(shots=False, hide=False)
    win.until(lambda: win.box.view_data and win.box.view_data.total == every and win.tree.currentItem() and win.tree.currentItem().text(0) == "Alle bilder")


def test_screenshots_are_hidden_on_this_day_too(some):
    from core.library import day_view, filter_view, yearly_view
    c = some.catalog
    shot, taken = c.db.execute("SELECT id, taken FROM files WHERE name LIKE 'strand_%' ORDER BY name").fetchone()
    day = taken[:10]
    ids = lambda view: [a.id for s in view.sections for a in s.assets]
    views = (lambda **m: yearly_view(c, day, ago=True, **m), lambda **m: day_view(c, day, **m), lambda **m: filter_view(c, "x", **m))
    before = [ids(v()) for v in views]
    assert all(shot in b for b in before)
    c.label_shots(("strand_*",), "Skjermbilde")
    c.hidden = ("Skjermbilde",)
    assert not any(shot in ids(v()) for v in views)
    assert [ids(v(of=shot)) for v in views] == before            # asked from the screenshot itself


def test_a_new_screenshot_is_out_of_sight_at_once(some, monkeypatch):
    from core.library import timeline_view
    from ui.settings_dialog import SettingsDialog
    win, c = some, some.catalog  # noqa: F811

    def use(dialog):
        dialog.hide_on.click()
        assert dialog.shots.isChecked()
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", use)
    win.open_settings()
    win.until(lambda: c.hidden == ("Skjermbilde",))
    picture(win.pictures / "Screenshot 2026-01-01.png", "#123456")
    win.refresh()
    win.until(lambda: c.labelled("Skjermbilde") == 1 and not win.finder.running)
    win.until(lambda: c.total() == 8 and win.box.view_data.total == 7)
    assert timeline_view(c, "x", tagId="Skjermbilde").total == 1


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
    c.label_shots(("øya*",), "S")
    c.hidden = ("S",)
    from core.library import timeline_view
    assert timeline_view(c, "").total == 7
    win.search.setText("strand")
    win._look_up()
    win.until(lambda: len(win.box.loaded_assets()) == 2)

    def answer(self):
        self.star.setChecked(True)
        return 1
    monkeypatch.setattr(LocalSearch, "exec", answer)
    win.ask_wanted()
    win.until(lambda: not win.box.loaded_assets() and not win._on_way)


def test_the_filters_are_about_what_is_shown(some, monkeypatch):
    win, c = some, some.catalog  # noqa: F811
    names = lambda: sorted(a.name for a in win.box.loaded_assets())
    seen = []

    def choose(do):
        def run(dialog):
            seen.append([label.text() for label in dialog.findChildren(QLabel) if label.property("muted")][0])
            do(dialog)
            return 1
        monkeypatch.setattr(LocalSearch, "exec", run)
        win.ask_wanted()
        win.until(lambda: not win._on_way)
    folder = next(item for path, item in win.tree.everything() if path[-1] == "Fjell")
    win.tree.setCurrentItem(folder)
    win.until(lambda: not win._on_way and win.view_title.text() == "Fjell")
    win.until(lambda: win.box.loaded_assets())
    inside = names()
    star = win.box.loaded_assets()[0]
    c.update_assets([star.id], isFavorite=True)
    choose(lambda d: d.star.setChecked(True))
    win.until(lambda: win.box.loaded_assets())
    assert seen[-1] == "Gjelder bildene i «Fjell»." and names() == [star.name] and len(inside) > 1
    assert win.view_title.text() == "Fjell: med stjerne" and "(1)" in win.b_filters.text()
    choose(lambda d: d._reset())                                # and back to the whole folder
    win.until(lambda: names() == inside)
    assert win.view_title.text() == "Fjell" and not win.wanted
    win._select_source(("timeline", "Alle bilder", {}))
    win._open_item(win.tree.currentItem())
    win.until(lambda: not win._on_way)
    choose(lambda d: None)                                      # nothing chosen: nothing happens
    assert seen[-1] == "Gjelder alle bildene." and not win._on_hits()


def test_labels_and_people_are_filters_on_the_pc_too(some):
    win, c = some, some.catalog  # noqa: F811
    first, second = [r["id"] for r in c.db.execute("SELECT id FROM files ORDER BY name LIMIT 2")]
    every = c.db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    with c.write() as db:
        db.executemany("INSERT INTO tags VALUES (?, ?)", [(first, "Filterprøve/Sommer"), (first, "Andre"), (second, "Filterprøve")])
    total = lambda **f: sum(b["count"] for b in c.buckets(**w.local_fields(f)))
    assert total(labels={"Filterprøve": "Filterprøve"}) == 2 and total(labels={"Filterprøve": "", "Andre": ""}) == 1
    with_any = c.db.execute("SELECT COUNT(DISTINCT file) FROM tags").fetchone()[0]
    assert total(no_label=True) == every - with_any
    assert w.local_fields({"people": {"7": "Kari"}}) == {"personIds": ["7"]}
    assert w.left_out({"tagIds": ["Skjermbilde"]}, ("Skjermbilde", "Annet")) == ("Annet",)
    assert w.fields({"within": ("Ferie", {"albumId": "a"}, ()), "people": {"p": "Kari"}}) == {"personIds": ["p"], "albumIds": ["a"]}


def test_the_field_says_what_it_looks_in(some):
    win = some  # noqa: F811
    win.resize(1600, 800)
    for place, said in ((w.PERSON, "Søk etter person"), (w.FOLDER, "Søk etter mappe"), (w.NAME, "Søk etter filnavn")):
        win.where.setCurrentIndex(win.where.findData(place))
        win._look_where()
        assert win.search.placeholderText() == said


def test_filters_follow_people_days_and_videos(some, monkeypatch):
    win, c = some, some.catalog  # noqa: F811
    ids = [r["id"] for r in c.db.execute("SELECT id FROM files ORDER BY name LIMIT 3")]
    who, other = [c.create_person(n) for n in ("Kari", "Nils")]
    seen = []

    def choose(do):
        def run(dialog):
            seen.append([label.text() for label in dialog.findChildren(QLabel) if label.property("muted")][0])
            do(dialog)
            return 1
        monkeypatch.setattr(LocalSearch, "exec", run)
        win.ask_wanted()
        win.until(lambda: not win._on_way)
    win._open_person(who, "Kari")                               # from the page with everybody
    win.until(lambda: not win._on_way)
    choose(lambda d: d.star.setChecked(True))
    assert seen[-1] == "Gjelder bildene i «Kari»." and win._person_shown() is None
    assert win.view_title.text() == "Kari: med stjerne" and w.scope(win.wanted) == {"personId": who}
    for page in (win.people, win.duplicates, win.map):          # the pages show something else than the person before them
        win.middle.setCurrentWidget(page)
        assert win._within() is None
    win.middle.setCurrentWidget(win.library)
    win._joined[c, who] = other                                 # Kari was Nils
    assert win._within()[1] == {"personId": other}
    day = c.asset(ids[0])["localDateTime"][:10]
    win.viewer.asset = win._all.load(win._all.sections[0])[0] if win._all.sections[0].assets is None else win._all.sections[0].assets[0]
    win._follow(("day", day, "Dagen"))
    win.until(lambda: not win._on_way)
    assert win._within()[:2] == ("Dagen", {"day": day})
    win._spec, win._make = ("videos", "Videoer"), lambda: None
    win._want({"favorite": True, "within": win._within()})
    win._search()
    win.until(lambda: win._on_hits() and not win._on_way)
    assert win._only(win.box.view_data) == "video" and win.kind.isHidden()


def test_immich_is_not_asked_for_what_cannot_be_there():
    place, label, day = ("Tromsø", {"city": "Tromsø"}, ()), ("Ferie", {"tagId": "f"}, ()), ("Dagen", {"day": "2024-05-02"}, ())
    assert w.impossible({"city": "Oslo", "within": place}) and not w.impossible({"city": "Tromsø", "within": place}) and not w.impossible({"country": "Norge", "within": place})
    assert w.impossible({"no_label": True, "within": label}) and not w.impossible({"no_label": True})
    assert w.impossible({"from": "2024-06-01", "within": day}) and not w.impossible({"favorite": True, "within": day})
    asked = w.fields({"favorite": True, "within": day})
    assert asked["takenAfter"][:10] <= "2024-05-02" <= asked["takenBefore"][:10] and "day" not in asked
    assert w.fields({"people": {"b": "B"}, "within": ("A", {"personIds": ["a"]}, ())})["personIds"] == ["b", "a"]
    assert w.local_fields({"people": {"b": "B"}, "within": ("A", {"personIds": ["a"]}, ())})["personIds"] == ["a", "b"]
