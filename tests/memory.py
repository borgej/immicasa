"""An Immich that remembers what was done to it: stars, captions, edits, albums, labels, deletions and uploads."""

import json
import threading
import time

import httpx

import core.api
from tests.test_colour_bar import code
from tests.test_ui import Fake

COLOURS = {"blue": code(30, 90, 220), "red": code(220, 25, 25), "green": code(40, 160, 60)}
MONTHS = "2026-12", "2026-11", "2026-05", "2025-07"


class Memory(Fake):
    def __init__(self, months=MONTHS, each=5):
        super().__init__()
        self.lock = threading.RLock()
        self.delay = lambda method, path: 0     # seconds. (seconds,): the answer is worked out first, and is late
        self.broken = lambda method, path: False
        self.page = False                       # something that is not Immich answers
        self.all = {}
        for m in months:
            for n in range(each):
                self.add(f"{m}-{n:02}", f"{m}-{28 - n:02}T10:00:00")
        self.in_album = {"A1": ("Tur", set(list(self.all)[1::3])), "A2": ("Jul", set(list(self.all)[2::4]))}

    def add(self, ident: str, taken: str) -> None:
        self.all[ident] = {"id": ident, "taken": taken, "star": False, "trash": False, "text": "", "edits": [], "labels": set(),
                           "colour": list(COLOURS)[len(self.all) % 3]}

    def star(self, ident: str) -> bool:
        return self.all[ident]["star"]

    @staticmethod
    def _shape(a) -> tuple[int, int]:
        turned = sum(e["parameters"]["angle"] for e in a["edits"] if e["action"] == "rotate") % 180
        return (300, 400) if turned else (400, 300)

    def _find(self, q: dict) -> list[dict]:
        found = [a for a in self.all.values() if a["trash"] == (q.get("isTrashed") == "true")
                 and (a["star"] or q.get("isFavorite") != "true")
                 and (not q.get("albumId") or a["id"] in self.in_album[q["albumId"]][1])
                 and (not q.get("tagId") or q["tagId"].removeprefix("id-") in a["labels"])]
        return sorted(found, key=lambda a: a["taken"], reverse=q.get("order") != "asc")

    def _whole(self, a) -> dict:
        w, h = self._shape(a)
        return {"id": a["id"], "originalFileName": a["id"] + ".jpg", "fileCreatedAt": a["taken"] + "Z", "localDateTime": a["taken"],
                "width": w, "height": h, "type": "IMAGE", "isFavorite": a["star"], "ownerId": "me", "isTrashed": a["trash"],
                "isEdited": bool(a["edits"]), "thumbhash": COLOURS[a["colour"]], "duration": None,
                "tags": [{"id": "id-" + t, "value": t} for t in sorted(a["labels"])],
                "exifInfo": {"exifImageWidth": 400, "exifImageHeight": 300, "orientation": "1", "description": a["text"],
                             "city": "Tromsø" if a["taken"][5:7] == "11" else None}}

    def __call__(self, req):
        path, method = req.url.path.removeprefix("/api"), req.method
        if self.page:
            return httpx.Response(200, content=b"<html>Logg inn</html>", headers={"content-type": "text/html"})
        wait = self.delay(method, path)
        if wait and not isinstance(wait, tuple):
            time.sleep(wait)
        with self.lock:
            answer = httpx.Response(500, json={}) if self.broken(method, path) else self._answer(req, path, method)
        if isinstance(wait, tuple):
            time.sleep(wait[0])
        return answer

    def _answer(self, req, path: str, method: str):
        say = lambda x: httpx.Response(200, json=x)
        q, parts = dict(req.url.params), path.split("/")
        body = None if (method, path) == ("POST", "/assets") else json.loads(req.content or b"null")
        if not core.api.is_read(method, path):
            self.writes.append((method, path, body))
        if path == "/assets" and method in ("PATCH", "PUT"):
            for a in map(self.all.get, body["ids"]):
                a["star"], a["text"] = body.get("isFavorite", a["star"]), body.get("description", a["text"])
                a["taken"] = body.get("dateTimeOriginal", a["taken"])[:19]
            return say([])
        if (method, path) == ("DELETE", "/assets"):
            for i in body["ids"]:
                self.all[i]["trash"] = True
            return say([])
        if (method, path) == ("POST", "/assets"):
            self.add(new := f"new-{len(self.all)}", "2026-12-30T10:00:00")
            return say({"id": new, "status": "created"})
        if path.endswith("/edits") and method != "GET":
            self.all[parts[2]]["edits"] = (body or {}).get("edits", []) if method == "PUT" else []
            return say([])
        if method == "PUT" and path.startswith("/albums/"):
            there = self.in_album[parts[2]][1]
            told = [{"id": i, "success": False, "error": "duplicate"} if i in there else {"id": i, "success": True} for i in body["ids"]]
            there.update(body["ids"])
            return say(told)
        if path == "/timeline/buckets":
            months = [a["taken"][:7] for a in self._find(q)]
            return say([{"timeBucket": m + "-01", "count": months.count(m)} for m in dict.fromkeys(months)])
        if path == "/timeline/bucket":
            found = [a for a in self._find(q) if a["taken"][:7] == q["timeBucket"][:7]]
            shapes = [self._shape(a) for a in found]
            return say({"id": [a["id"] for a in found], "fileCreatedAt": [a["taken"] for a in found], "isImage": [True] * len(found),
                        "isFavorite": [a["star"] for a in found], "ratio": [w / h for w, h in shapes], "duration": [None] * len(found),
                        "thumbhash": [COLOURS[a["colour"]] for a in found], "ownerId": ["me"] * len(found),
                        "localOffsetHours": [0] * len(found)})
        if path in ("/search/metadata", "/search/smart"):
            words = body.get("query") or body.get("originalFileName") or ""
            found = [self._whole(a) for a in self._find({"order": body.get("order"), "albumId": (body.get("albumIds") or [""])[0]})
                     if words in a["id"] and (not body.get("city") or a["taken"][5:7] == "11") and body.get("type") != "VIDEO"]
            return say({"assets": {"items": found, "nextPage": None}})
        if path == "/albums" and method == "GET":
            return say([{"id": i, "albumName": name, "assetCount": len(there)} for i, (name, there) in self.in_album.items()])
        if path.endswith("/edits"):
            return say({"edits": self.all[parts[2]]["edits"]})
        if len(parts) == 3 and parts[2] in self.all:
            return say(self._whole(self.all[parts[2]]))
        return super().__call__(req)
