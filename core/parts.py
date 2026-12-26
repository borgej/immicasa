"""What is needed to know faces again, and is not in the app itself: two models and two libraries, about 220 MB. They are fetched
when the user turns it on, checked against the sums below, and can be removed again. Qt-free."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from core.config import CONNECT_TIMEOUT, READ_TIMEOUT
from version import __version__

_MODELS = "https://huggingface.co/immich-app/buffalo_l/resolve/d09715916a0778919a770c343533641e250b8699/"
_PACKAGES = "https://files.pythonhosted.org/packages/"


@dataclass(frozen=True)
class Part:
    name: str                                   # a .whl is unpacked in the folder for libraries
    url: str
    size: int
    sha256: str


PARTS = (
    Part("detection.onnx", _MODELS + "detection/model.onnx", 16923827, "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"),
    Part("recognition.onnx", _MODELS + "recognition/model.onnx", 174383860, "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"),
    Part("onnxruntime.whl", _PACKAGES + "6f/ee/a776ccc71ba54de3739c20c7c815d9695c55db1d08e2b3c621452676c23f/onnxruntime-1.32.0-cp313-cp313-win_amd64.whl",
         16697937, "c7f9aa98036ba2a47aa041a4a8c6d0a1f7bfe1bde44c131dcd15ce334f2f148d"),
    Part("numpy.whl", _PACKAGES + "45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/numpy-2.5.5-cp313-cp313-win_amd64.whl",
         12573354, "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68"),
)
SIZE = sum(p.size for p in PARTS)
ROOM = SIZE + 150_000_000                       # on the disk while it is unpacked
EDITION = "1"                                   # another number when the parts above change: the old ones are fetched anew
LIBRARIES = "bibliotek"


class Damaged(ValueError):
    """What came was not what was asked for."""


def ready(folder: Path) -> bool:
    try:
        return (folder / "ready").read_text() == EDITION
    except OSError:
        return False


def fetch(folder: Path, told: Callable[[int], None], cancelled: Callable[[], bool], transport: httpx.BaseTransport | None = None,
          parts: tuple[Part, ...] = PARTS) -> bool:
    """All parts into the folder. told(bytes so far). False if it was cancelled. What has come is kept for the next try."""
    folder.mkdir(parents=True, exist_ok=True)
    so_far = 0
    with httpx.Client(headers={"User-Agent": f"ImmiCasa/{__version__}"}, follow_redirects=True, transport=transport,
                      timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT)) as web:
        for part in parts:
            path = folder / part.name
            if not (path.exists() and path.stat().st_size == part.size and _sum(path) == part.sha256):
                if not _fetch_one(web, part, path, lambda n: told(so_far + n), cancelled):
                    return False
            so_far += part.size
            told(so_far)
    fresh = folder / (LIBRARIES + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    for part in parts:
        if part.name.endswith(".whl"):
            with zipfile.ZipFile(folder / part.name) as z:
                z.extractall(fresh)
    shutil.rmtree(folder / LIBRARIES, ignore_errors=True)
    os.replace(fresh, folder / LIBRARIES)
    for part in parts:
        if part.name.endswith(".whl"):
            (folder / part.name).unlink()
    (folder / "ready").write_text(EDITION)
    return True


def _fetch_one(web: httpx.Client, part: Part, path: Path, told, cancelled) -> bool:
    tmp = path.with_name(path.name + ".part")
    had = tmp.stat().st_size if tmp.exists() else 0
    if had >= part.size:
        had = 0
    with web.stream("GET", part.url, headers={"Range": f"bytes={had}-"} if had else {}) as answer:
        if had and answer.status_code != 206:   # it does not do parts: from the beginning
            had = 0
        answer.raise_for_status()
        with open(tmp, "ab" if had else "wb") as fh:
            for data in answer.iter_bytes(1 << 18):
                if cancelled():
                    return False
                fh.write(data)
                had += len(data)
                if had > part.size:
                    break
                told(had)
    if had != part.size or _sum(tmp) != part.sha256:
        if had >= part.size:                    # a shorter one can go on from where it stopped
            tmp.unlink()
        raise Damaged(part.name)
    os.replace(tmp, path)
    return True


def _sum(path: Path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def remove(folder: Path) -> None:
    """Everything here was fetched, and can be fetched again."""
    (folder / "ready").unlink(missing_ok=True)
    for part in PARTS:
        for name in (part.name, part.name + ".part"):
            (folder / name).unlink(missing_ok=True)
    for name in (LIBRARIES, LIBRARIES + ".new"):
        shutil.rmtree(folder / name, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def usable() -> bool:
    """The libraries are made for this Python."""
    return sys.version_info[:2] == (3, 13) and sys.maxsize > 2 ** 32
