"""New names for many files."""

import os
import time
from pathlib import Path

import pytest

from core import rename
from core.rename import Wish, plan, problem, steps


def files(folder, *names):
    for n in names:
        (folder / n).write_text(n)
    return [(str(folder / n), f"2024-05-1{i}T10:00:00") for i, n in enumerate(names)]


def names(pairs): return [Path(b).name for _a, b in pairs]
def carry_out(pairs): [rename.move(a, b) for a, b in steps(pairs)]
def on_disk(folder): return {p.name: p.read_text() for p in folder.iterdir()}


def test_numbers_and_dates(tmp_path):
    f = files(tmp_path, "a.jpg", "b.JPG", "c.mp4")
    assert names(plan(f, Wish("Hytta"))) == ["Hytta-001.jpg", "Hytta-002.JPG", "Hytta-003.mp4"]
    assert names(plan(f, Wish("Hytta", date=True, first=9))) == ["2024-05-10 Hytta-009.jpg", "2024-05-11 Hytta-010.JPG", "2024-05-12 Hytta-011.mp4"]
    assert names(plan(f[:1], Wish("Hytta"))) == ["Hytta.jpg"]
    assert names(plan(f, Wish("", date=True)))[0] == "2024-05-10-001.jpg"
    assert names(plan(f[:1], Wish(""))) == ["001.jpg"]


def test_other_files_keep_their_names(tmp_path):
    f = files(tmp_path, "a.jpg", "b.jpg")
    files(tmp_path, "Hytta-001.jpg", "hytta.jpg")
    assert names(plan(f, Wish("Hytta"))) == ["Hytta-002.jpg", "Hytta-003.jpg"]
    assert names(plan(f[:1], Wish("Hytta"))) == ["Hytta-002.jpg"]
    assert names(plan(f[:1], Wish("a"))) == ["a.jpg"]


def test_there_and_back_again(tmp_path):
    f = files(tmp_path, "x-002.jpg", "x-001.jpg", "z.jpg")
    before = on_disk(tmp_path)
    pairs = plan(f, Wish("x"))
    carry_out(pairs)                                            # the first two swap names
    assert on_disk(tmp_path) == {"x-001.jpg": "x-002.jpg", "x-002.jpg": "x-001.jpg", "x-003.jpg": "z.jpg"}
    carry_out([(b, a) for a, b in pairs])
    assert on_disk(tmp_path) == before


def test_only_the_size_of_the_letters(tmp_path):
    f = files(tmp_path, "ferie.jpg")
    carry_out(plan(f, Wish("Ferie")))
    assert os.listdir(tmp_path) == ["Ferie.jpg"]


def test_only_files_that_swap_go_by_way_of_another_name(tmp_path):
    f = files(tmp_path, "a.jpg", "n-001.jpg", "n-002.jpg", "n-003.jpg")      # each wants the name of the next
    pairs = plan(f, Wish("n"))
    assert not any(b.endswith(".immicasa") for _a, b in steps(pairs))
    carry_out(pairs)
    assert on_disk(tmp_path) == {"n-001.jpg": "a.jpg", "n-002.jpg": "n-001.jpg", "n-003.jpg": "n-002.jpg", "n-004.jpg": "n-003.jpg"}
    carry_out([(b, a) for a, b in pairs])
    assert all(name == text for name, text in on_disk(tmp_path).items())


def test_ten_thousand_in_a_row_are_quick(tmp_path):
    pairs = [(str(tmp_path / f"{n}.jpg"), str(tmp_path / f"{n + 1}.jpg")) for n in range(10_000)]
    began = time.perf_counter()
    assert steps(pairs)[0][0].endswith("9999.jpg")
    assert time.perf_counter() - began < 3


def test_a_name_whose_notes_belong_to_another_file_is_passed_over(tmp_path):
    f = files(tmp_path, "a.jpg", "b.jpg")
    (tmp_path / "n-001.xmp").write_text("about n-001.nef")
    (tmp_path / "n-003.jpg.xmp").write_text("about a picture that is gone")
    assert names(plan(f, Wish("n"))) == ["n-002.jpg", "n-004.jpg"]
    (tmp_path / "a.xmp").write_text("about a.jpg")
    assert names(plan(f[:1], Wish("a"))) == ["a.jpg"]            # its own are no hindrance


@pytest.mark.parametrize("stays", ["n-001.nef", "n-001.mp4"])
def test_notes_do_not_end_up_beside_another_picture(tmp_path, stays):
    f = files(tmp_path, "a.jpg", "b.jpg")
    (tmp_path / stays).write_text("stays")
    assert names(plan(f, Wish("n"))) == ["n-001.jpg", "n-002.jpg"]
    (tmp_path / "a.xmp").write_text("about a.jpg")
    assert names(plan(f, Wish("n"))) == ["n-002.jpg", "n-003.jpg"]


def test_someone_took_the_name_meanwhile(tmp_path):
    f = files(tmp_path, "a.jpg")
    pairs = plan(f, Wish("b"))
    files(tmp_path, "b.jpg")
    with pytest.raises(FileExistsError):
        carry_out(pairs)
    assert on_disk(tmp_path) == {"a.jpg": "a.jpg", "b.jpg": "b.jpg"}


def test_names_windows_refuses():
    assert problem("a/b") and problem("CON") and problem("hei.") and problem('"') and not problem("Ferie 2024, Kåre & co") and not problem("") and "200" in problem("x" * 201)


def test_names_the_search_goes_past_are_refused():
    assert problem(".skjult") and problem("$tur") and not problem(".skjult", first=False) and not problem("a.b $")
