"""The search in Immich, with a server that only knows how to read."""
import threading

from core import alike
from core.library import Asset

from tests.test_alike import scene
from tests.test_ui import app  # noqa: F401
from ui import render


class Server:
    is_local = False

    def buckets(self, **_f):
        return [{"timeBucket": "2025-01-01"}, {"timeBucket": "2024-01-01"}]

    def bucket(self, month, **_f):
        ids = ["me", "small", "other"] if month == "2025-01-01" else ["video", "tall"]
        n = len(ids)
        return {"id": ids, "fileCreatedAt": [month] * n, "isImage": [i != "video" for i in ids], "isFavorite": [False] * n,
                "ratio": [.7 if i == "tall" else 1.5 for i in ids], "duration": [None] * n, "thumbhash": [i for i in ids], "ownerId": [""] * n}


def test_copies_in_immich(app, monkeypatch):  # noqa: F811
    prints = {"me": scene(1), "small": scene(1).scaled(300, 200), "other": scene(2)}
    codes = {"me": bytes(9), "small": bytes(9), "other": bytes([5]) * 9, "tall": bytes(9)}
    monkeypatch.setattr(alike, "_code", lambda h: codes.get(h, b""))
    seen = []

    def see(a):
        seen.append(a.id)
        return render.small_print(prints[a.id])
    me = Asset("me", "2025-01-01", ratio=1.5, thumbhash="me")
    v = alike.on_server(Server(), me, "T", see, lambda *_: None, threading.Event())
    assert sorted(seen) == ["me", "other", "small"]         # another shape, and a video, are not even looked at
    assert [[a.id for a in s.assets] for s in v.sections] == [["me"], ["small"]]
