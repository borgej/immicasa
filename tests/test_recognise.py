"""The other process, and what is fetched for it. The real models are only tried where they lie in the project folder."""

import hashlib
import io
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).parent))

from core import parts
from core.engine import Engine, Stopped
from test_faces import who
from test_ui import app  # noqa: F401 (a fixture)

MODELS, PEOPLE = HERE / "modell" / "buffalo_l", HERE / "testbilder" / "ansikter"
numpy = pytest.mark.skipif(not (HERE / "venv/Lib/site-packages/numpy").exists(), reason="numpy is not installed")


@pytest.fixture(scope="module")
def engine():
    e = Engine(MODELS, None)
    yield e
    e.close()


@numpy
def test_who_is_like_whom(engine):
    some, known = who(1, .1) + who(9), who(5) + who(1)
    which, much = engine.ask("nearest", some, known)
    assert which[0] == 1 and much[0] > .99 and much[1] < .1
    assert engine.ask("nearest", some, b"") == ([-1, -1], [-1.0, -1.0])


@numpy
def test_groups(engine):
    faces = [who(1), who(2), who(1, .1), who(3), who(1, .2), who(2, .1)]
    assert engine.ask("groups", b"".join(faces), 6, .5, 3) == [[0, 2, 4]]
    assert engine.ask("groups", b"".join(faces), 6, .5, 2) == [[0, 2, 4], [1, 5]]
    # only the first is new: it makes the group of ones, and the twos are left as they were
    assert engine.ask("groups", b"".join(faces), 1, .5, 2) == [[0, 2, 4]]
    assert engine.ask("groups", b"".join(faces), 0, .5, 2) == [] and engine.ask("groups", b"", 0, .5, 2) == []


@numpy
def test_a_question_that_fails_and_a_process_that_dies(engine):
    with pytest.raises(ValueError):
        engine.ask("look", b"123", 10, 10, .5, 10)
    assert engine.ask("ready")
    engine._process.kill()
    with pytest.raises(Stopped):
        engine.ask("ready")
    assert engine.ask("ready")                      # a new one


@numpy
def test_one_that_dies_while_it_starts_is_started_once_more(engine, monkeypatch):
    real, starts = engine._start, []

    def start():
        real()
        starts.append(1)
        if len(starts) <= dying:
            engine._process.kill()
            engine._process.join()
    monkeypatch.setattr(engine, "_start", start)
    engine._end()
    dying = 1
    assert engine.ask("ready") and len(starts) == 2
    engine._end()
    starts.clear()
    dying = 9
    with pytest.raises(Stopped):
        engine.ask("ready")
    assert len(starts) == 2


def test_closed_is_closed():
    e = Engine(MODELS, None)
    e.close()
    with pytest.raises(Stopped):
        e.ask("ready")


@pytest.mark.skipif(not (MODELS.exists() and PEOPLE.exists()), reason="the models are not here")
def test_real_faces(app, engine):
    from ui.faces import pixels
    prints = []
    for name in ("Guion_Bluford_0", "Guion_Bluford_1", "Mae_Jemison_3"):
        found = engine.ask("look", *pixels(str(PEOPLE / f"{name}.jpg")), .6, 24)
        big = max(found, key=lambda f: f[0][2] - f[0][0])
        prints.append(big[2])
        again = engine.ask("read", *pixels(str(PEOPLE / f"{name}.jpg")), big[0])
        assert engine.ask("nearest", again, big[2])[1][0] > .8
    like = engine.ask("nearest", prints[0], prints[1])[1][0], engine.ask("nearest", prints[0], prints[2])[1][0]
    assert like[0] > .5 > .3 > like[1]


def wheel(**files) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(name + ".py", text)
    return out.getvalue()


def test_fetching_goes_on_where_it_stopped_and_checks_what_came(tmp_path):
    model, lib = bytes(range(256)) * 3000, wheel(thing="x = 1")
    given = {"/m": model, "/l": lib}
    want = tuple(parts.Part(n, "https://example.com" + p, len(d), hashlib.sha256(d).hexdigest())
                 for n, p, d in (("detection.onnx", "/m", model), ("numpy.whl", "/l", lib)))
    asked = []

    def web(req):
        start = int(req.headers.get("range", "bytes=0-")[6:-1])
        asked.append((req.url.path, start))
        return httpx.Response(206 if start else 200, content=given[req.url.path][start:])
    told, folder = [], tmp_path / "f"
    go = lambda cancelled=lambda: False: parts.fetch(folder, told.append, cancelled, httpx.MockTransport(web), want)
    assert not go(lambda: len(told) > 0) and not parts.ready(folder)
    assert go() and parts.ready(folder)
    assert asked[1][1] > 0 and (folder / "detection.onnx").read_bytes() == model
    assert (folder / parts.LIBRARIES / "thing.py").read_text() == "x = 1" and told[-1] == len(model) + len(lib)
    parts.remove(folder)
    assert not folder.exists()
    given["/m"] = b"y" * len(model)
    with pytest.raises(parts.Damaged):
        go()
    assert not parts.ready(folder) and not list(folder.glob("*.part"))


@numpy
@pytest.mark.parametrize("model", ["antelopev2", "buffalo_m", "buffalo_s"])
def test_the_other_models_find_faces_too(app, model):  # noqa: F811
    from PySide6.QtGui import QImage
    from ui.faces import pixels_of
    folder = HERE / "modell" / model
    if not (folder / "detection.onnx").exists() or not PEOPLE.exists():
        pytest.skip("the model is not here")
    e = Engine(folder, None)
    try:
        found = e.ask("look", *pixels_of(QImage(str(PEOPLE / "Sally_Ride_0.jpg"))), .5, 24)
        assert found and len(found[0][2]) == 2048
    finally:
        e.close()
