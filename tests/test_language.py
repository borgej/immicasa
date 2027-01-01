import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

from core import language


@pytest.fixture(autouse=True)
def norwegian_again():
    yield
    language.use("no")


@pytest.mark.parametrize("windows, choice, english", [
    (0x0414, "system", False), (0x0814, "system", False), (0x0409, "system", True), (0x041D, "system", True),
    (0x0409, "no", False), (0x0414, "en", True), (0x0414, "nonsense", False)])
def test_the_language_follows_the_choice_or_windows(monkeypatch, windows, choice, english):
    monkeypatch.setattr(language, "_windows", lambda: windows)
    language.use(choice)
    assert language.english is english and language.decimal("1.5") == ("1.5" if english else "1,5")


def test_speed_is_written_the_way_the_language_writes_numbers():
    language.use("no")
    assert language.speed(12.5 * 2**20) == "12,5 MiB/s" and language.speed(1.5 * 2**30) == "1,5 GiB/s"
    assert language.speed(512) == "512 B/s" and language.speed(12.5 * 2**10) == "12,5 KiB/s"
    language.use("en")
    assert language.speed(12.5 * 2**20) == "12.5 MiB/s" and language.speed(512) == "512 B/s"


def test_parts_are_put_in_as_they_are(monkeypatch):
    import core.english
    monkeypatch.setitem(core.english.WORDS, "Søk: {what}", "Search: {what}")
    language.use("en")
    assert language.tr("Søk: {what}", what="{50 %}") == "Search: {50 %}"
    assert language.tr("100 % {ferdig}") == "100 % {ferdig}"
    language.use("no")
    assert language.tr("Søk: {what}", what="a") == "Søk: a"


FILES = [p for folder in ("core", "ui") for p in sorted((Path(__file__).parents[1] / folder).glob("*.py"))]
NOT_FOR_PEOPLE = {"core/english.py", "core/language.py", "ui/words.py", "core/metadata.py", "core/colours.py"}


def texts():
    """Every text given to tr() and many(), with where it is."""
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "many") and path.name != "language.py":
                for given in node.args[:1] if node.func.id == "tr" else node.args[1:3]:
                    for one in (given.body, given.orelse) if isinstance(given, ast.IfExp) else (given,):
                        yield one, node, f"{path.parent.name}/{path.name}:{node.lineno}"


def test_every_text_is_there_in_english():
    from core.english import WORDS
    used = set()
    for text, _call, where in texts():
        assert isinstance(text, ast.Constant), f"{where}: the text must be written out"
        assert text.value in WORDS, f"{where}: {text.value}"
        used.add(text.value)
    assert not set(WORDS) - used, "nobody uses these any more"


def test_the_parts_are_the_same_in_both():
    from core.english import WORDS
    parts = lambda text: sorted(re.findall(r"\{\w*\}", text))
    for text, english in WORDS.items():
        assert parts(text) == parts(english), text
        assert (text.count("\t"), text[:1] == " ", text[-1:] == " ") == (english.count("\t"), english[:1] == " ", english[-1:] == " "), text
    for text, call, where in texts():
        given = {k.arg for k in call.keywords} | ({"n"} if call.func.id == "many" else set())
        assert set(re.findall(r"\{(\w*)\}", text.value)) <= given, where


def test_no_norwegian_text_goes_past_the_dictionary():
    for path in FILES:
        if f"{path.parent.name}/{path.name}" in NOT_FOR_PEOPLE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        fine = {id(c) for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("tr", "many") for a in n.args for c in ast.walk(a)}
        fine |= {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in fine:
                assert not re.search("[æøåÆØÅ«»]| (er|og|til|ikke|av) ", n.value) or n.value in ("æ", "ø", "å"), f"{path.name}:{n.lineno}: {n.value}"


def test_the_letters_and_dialogs_hold_in_english_too():
    """In a program of its own, because the texts are read when the modules are loaded."""
    here = Path(__file__).parent
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "tests.english",
                           "tests/test_ui.py", "tests/test_batch.py", "tests/test_paperscan_ui.py",
                           "-k", "same_letter or letter_for_each or cancel_cancels or letter_for_each_answer"], cwd=here.parent, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and " passed" in done.stdout and "skipped" not in done.stdout, done.stdout[-2000:]


def test_the_choice_is_kept_and_a_strange_one_does_no_harm(tmp_path, monkeypatch):
    from core import settings
    monkeypatch.setenv("IMMICHASA_HOME", str(tmp_path))
    assert settings.load()["language"] == "system"
    settings.save({**settings.load(), "language": "en"})
    language.use(settings.load()["language"])
    assert language.english
