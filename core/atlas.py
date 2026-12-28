"""Pieces of map and names of places from OpenStreetMap. Qt-free. All they learn is which part of the world is looked at and what
is searched for, never anything about the pictures. Their terms: say which app it is, keep each piece for a week at least, get only
what is seen, search only when the user asks and at most once a second, and show where the map comes from."""

from __future__ import annotations

import contextlib
import os
import threading
import time
from dataclasses import dataclass
from email.utils import formatdate
from pathlib import Path

import httpx

from core import config
from version import __version__


@dataclass(frozen=True)
class Found:
    name: str
    lat: float
    lon: float
    box: tuple[float, float, float, float]      # south, north, west, east


def _picture(data: bytes | None) -> bool:
    """Not the page of a hotel that wants a password, or half a file."""
    return bool(data) and (data.startswith(b"\x89PNG") and b"IEND" in data[-16:] or data.startswith((b"\xff\xd8", b"RIFF")))


class Atlas:
    """Any thread may ask."""

    def __init__(self, folder: Path, tiles: str = "", search: str = "", transport=None):
        self.folder, self.tiles, self.searches = folder, tiles or config.MAP_TILES, search or config.MAP_SEARCH
        self._through, self._client, self._making = transport, None, threading.Lock()
        self._known: dict[tuple[str, str], list[Found]] = {}
        self._turn = threading.Lock()
        self._asked = 0.0

    @property
    def _web(self) -> httpx.Client:
        """Made when it is needed: it takes a tenth of a second, and few open the map each time."""
        with self._making:
            if self._client is None:
                self._client = httpx.Client(headers={"User-Agent": f"ImmiCasa/{__version__}"}, transport=self._through, timeout=config.MAP_TIMEOUT,
                                            follow_redirects=True, limits=httpx.Limits(max_connections=config.MAP_WORKERS))
            return self._client

    def close(self) -> None:
        with self._making:
            if self._client:
                self._client.close()

    def tile(self, zoom: int, column: int, row: int) -> bytes:
        path = self.folder / str(zoom) / str(column) / f"{row}.png"
        kept = when = None
        with contextlib.suppress(OSError):
            when = path.stat().st_mtime
            kept = path.read_bytes()
            if not _picture(kept):
                kept = None
            elif 0 <= time.time() - when < config.MAP_FRESH:
                return kept
        try:
            answer = self._web.get(self.tiles.format(z=zoom, x=column, y=row),
                                   headers={"If-Modified-Since": formatdate(when, usegmt=True)} if kept else {})
            if kept and answer.status_code == 304:
                with contextlib.suppress(OSError):
                    os.utime(path)
                return kept
            answer.raise_for_status()
            if not _picture(answer.content):
                raise httpx.DecodingError("not a piece of map")
        except httpx.HTTPError:
            if kept:                            # an old map is better than none
                return kept
            raise
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(answer.content)
            os.replace(tmp, path)
        except OSError:                         # a full disk: it can be shown anyway
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
        return answer.content

    def tidy(self) -> None:
        """Pieces nobody has looked at for a long time."""
        for path in self.folder.glob("*/*/*"):
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > config.MAP_KEEP:
                    path.unlink()

    def search(self, words: str, language: str) -> list[Found]:
        key = " ".join(words.casefold().split()), language
        with self._turn:
            if key not in self._known:
                time.sleep(max(0.0, self._asked + 1.1 - time.monotonic()))
                try:
                    answer = self._web.get(self.searches, params={"q": words, "format": "jsonv2", "limit": config.MAP_HITS, "accept-language": language})
                    answer.raise_for_status()
                finally:
                    self._asked = time.monotonic()
                self._known[key] = [Found(d["display_name"], float(d["lat"]), float(d["lon"]), tuple(map(float, d["boundingbox"]))) for d in answer.json()]
            return self._known[key]
