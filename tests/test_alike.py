import random
import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

from core import alike
from core.library import Asset
from tests.test_ui import app  # noqa: F401
from ui import render


def scene(seed: int, w=900, h=600) -> QImage:
    r = random.Random(seed)
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(r.randrange(256), r.randrange(256), r.randrange(256)))
    p = QPainter(image)
    p.setPen(Qt.PenStyle.NoPen)
    for _ in range(25):
        p.setBrush(QColor(r.randrange(256), r.randrange(256), r.randrange(256)))
        p.drawEllipse(r.randrange(w), r.randrange(h), r.randrange(60, 300), r.randrange(60, 300))
    p.end()
    return image


def test_prints_tell_copies_from_other_pictures(app):  # noqa: F811
    one, other = scene(1), scene(2)
    small = one.scaled(300, 200, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    a, b, c = map(render.small_print, (one, small, other))
    assert len(a) == 256 and alike.far(a, b) <= alike.config.ALIKE_SAME and alike.far(a, c) > alike.config.ALIKE_LIKE
    assert render.small_print(QImage()) is None


def test_the_view_has_a_heading_for_each_kind():
    me, twin, small, near = (Asset(x, "2025-01-01") for x in "abcd")
    v = alike._view("T", me, [twin], [(5, near), (.4, small)])
    assert [[a.id for a in s.assets] for s in v.sections] == [["a"], ["b"], ["c"], ["d"]] and v.ranked
    assert len(alike._view("T", me, [], []).sections) == 1


def test_it_can_be_stopped():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(alike.Stopped):
        alike._in_steps([1], str, None, cancel)


def test_what_is_done_is_kept_when_it_is_stopped(monkeypatch):
    monkeypatch.setattr(alike.config, "ALIKE_BATCH", 2)
    cancel, kept = threading.Event(), []

    def keep(some):
        kept.extend(some)
        cancel.set()
    with pytest.raises(alike.Stopped):
        alike._in_steps([1, 2, 3], str, lambda *_: None, cancel, keep)
    assert kept == ["1", "2"]


def test_a_file_in_the_cloud_is_not_read(tmp_path, monkeypatch):
    from types import SimpleNamespace
    file = tmp_path / "a.jpg"
    file.write_bytes(b"x")
    assert alike._checksum(str(file), threading.Event())
    monkeypatch.setattr(alike.os, "stat", lambda _p: SimpleNamespace(st_file_attributes=alike.IN_CLOUD))
    with pytest.raises(OSError):
        alike._checksum(str(file), threading.Event())
