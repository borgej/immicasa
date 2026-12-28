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

from core.config import CONNECT_TIMEOUT, LOOK_USUAL, READ_TIMEOUT
from core.pieces import LARGE, LARGE_EDITION, SMALL, SMALL_EDITION
from version import __version__

_MODELS = "https://huggingface.co/immich-app/"
_PACKAGES = "https://files.pythonhosted.org/packages/"


@dataclass(frozen=True)
class Part:
    name: str                                   # a .whl is unpacked in the folder for libraries
    url: str
    size: int
    sha256: str


LIBS = (
    Part("onnxruntime.whl", _PACKAGES + "6f/ee/a776ccc71ba54de3739c20c7c815d9695c55db1d08e2b3c621452676c23f/onnxruntime-1.32.0-cp313-cp313-win_amd64.whl",
         16697937, "c7f9aa98036ba2a47aa041a4a8c6d0a1f7bfe1bde44c131dcd15ce334f2f148d"),
    Part("numpy.whl", _PACKAGES + "45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/numpy-2.5.5-cp313-cp313-win_amd64.whl",
         12573354, "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68"),
)
_LARGE = "recognition", 174383860, "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"
_FINDER = "detection", 16923827, "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"
USUAL = "buffalo_l"
MODELS = {                                      # the same as Immich has to choose between: (its edition, its files)
    "antelopev2": ("51ca7e153bccebdbae224779e23c9c243e2fec85", (
        _FINDER, ("recognition", 260665334, "4ab1d6435d639628a6f3e5008dd4f929edf4c4124b1a7169e1048f9fef534cdf"))),
    USUAL: ("d09715916a0778919a770c343533641e250b8699", (_FINDER, _LARGE)),
    "buffalo_m": ("b95a1bc582b2e58f9555673bdcfd5e14e1fbdc61", (
        ("detection", 3292009, "041f73f47371333d1d17a6fee6c8ab4e6aecabefe398ff32cca4e2d5eaee0af9"), _LARGE)),
    "buffalo_s": ("0ff1751885575e62e084dff70549ce24a11fa5dc", (
        ("detection", 2524817, "5e4447f50245bbd7966bd6c0fa52938c61474a04ec7def48753668a9d8b4ea3a"),
        ("recognition", 13616099, "9cc6e4a75f0e2bf0b1aed94578f144d15175f357bdc05e815e5c4a02b319eb4f")))}
LOWER = {"buffalo_s": 0.1}                      # two pictures of the same person are this much less alike to it than to the others
_EYE = _MODELS + "ViT-B-16-SigLIP2__webli/resolve/5f3fc29104ebcf51e9d893af57604badd51a3ea6/"
CONTENT = (                                     # for searching by what is in the pictures: see core/look.py
    Part("visual.onnx", _EYE + "visual/model.onnx", 371674292, "fee10c729875dd203d94f396ac3d664e301d39c977ef6d92e7f467a2a716f0b0"),
    Part("textual.onnx", _EYE + "textual/model.onnx", 1129435819, "fc9991b415d7d0fac7ed540e875fd08a647c8a1abba99f12542531b004c4b68f"),
    Part("tokenizer.json", _EYE + "textual/tokenizer.json", 34362885, "220c63d496e0c14e63eb656c91e0215e926202e4c74b1f089e09f1920d779b04"),
    *LIBS)
LOOKERS = {                                     # the same for every one: visual.onnx, textual.onnx, tokenizer.json and what belongs to them
    "siglip2-b32": tuple(Part(name, f"{_MODELS}ViT-B-32-SigLIP2-256__webli/resolve/{SMALL_EDITION}/{path}", size, sha) for name, path, size, sha in SMALL),
    LOOK_USUAL: CONTENT[:3],
    "siglip2-l16": tuple(Part(name, f"{_MODELS}ViT-L-16-SigLIP2-256__webli/resolve/{LARGE_EDITION}/{path}", size, sha) for name, path, size, sha in LARGE)}


def looker(model: str) -> tuple[Part, ...]:
    return *LOOKERS[model], *LIBS


_PADDLE = "https://huggingface.co/PaddlePaddle/PP-OCRv6_"
READERS = {                                     # for reading what is written: see core/read.py. (finder, reader, letters) as (edition, size, sum)
    "tiny": (("2ba1506c0380b8f0b03dd142459aac66d4421f6c", 1780590, "193bab7a04fca699a6c82e6abb5b81bdb28177f0abd4062552b04908dafb19f8"),
             ("2612ab37152ae0a677521bae4e1e3d4fb4cf7c30", 4462639, "9ef676d6ed3c88256a2d92c640c44f25b0c40947e111b14b8be8f594091563e6"),
             (55571, "66170210bad538e83fff3c4a3867e547d6bf20b50d64b20347c4b913f3034ea1")),
    "small": (("28fe5895c24fd108c19eb3e8479f4ab385fbfc62", 9880512, "d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e"),
              ("b8f84f0b80c529de40b4fbb3544b84fa7233a513", 21159378, "5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634"),
              (150579, "ab078671bb49f06228eadccd34f1bb501e157f7a047095ffb943ba81512c77d1")),
    "medium": (("61323801669c338b7891481ec7bac61ce31b576a", 62032837, "eb13b44b25bb36f89528b68720af8a61d9cf381176107f465db1757b65d086e1"),
               ("50c7eacafc52fa7bcf4194e8cd08e46f8558504b", 76554979, "9c09abf0957f7968c7586464b7397b84ad2387a0497a351af40e9acc71b673ba"),
               (150580, "991b700facf5b50a7de193468207d5f4255b538dde0d312ae3b7c7a9b6873129"))}


def reader(model: str) -> tuple[Part, ...]:
    finds, reads, known = READERS[model]
    where = lambda kind, edition, name: f"{_PADDLE}{model}_{kind}_onnx/resolve/{edition}/{name}"
    return (Part("detection.onnx", where("det", finds[0], "inference.onnx"), *finds[1:]), Part("recognition.onnx", where("rec", reads[0], "inference.onnx"), *reads[1:]),
            Part("letters.yml", where("rec", reads[0], "inference.yml"), *known), *LIBS)


def of(model: str) -> tuple[Part, ...]:
    edition, files = MODELS[model]
    return *(Part(f"{name}.onnx", f"{_MODELS}{model}/resolve/{edition}/{name}/model.onnx", size, sha) for name, size, sha in files), *LIBS


def size(parts: tuple[Part, ...]) -> int:
    return sum(p.size for p in parts)


def room(parts: tuple[Part, ...]) -> int:
    """On the disk while it is unpacked."""
    return size(parts) + 150_000_000


EDITION = "1"                                   # another number when the parts above change: the old ones are fetched anew
LIBRARIES = "bibliotek"


class Damaged(ValueError):
    """What came was not what was asked for."""


def stamp(model: str) -> str:
    return EDITION if model == USUAL else f"{EDITION} {model}"


def _says(folder: Path) -> str:
    try:
        return (folder / "ready").read_text()
    except OSError:
        return ""


def ready(folder: Path, mark: str = EDITION) -> bool:
    return _says(folder) == mark


def missing(folder: Path, parts: tuple[Part, ...]) -> tuple[Part, ...]:
    """What must be fetched: the libraries stay when only the model is another one."""
    has = _says(folder).split(" ")[0] == EDITION and (folder / LIBRARIES).is_dir()
    return tuple(p for p in parts if not (has and p.name.endswith(".whl")))


def fetch(folder: Path, told: Callable[[int], None], cancelled: Callable[[], bool], transport: httpx.BaseTransport | None = None,
          parts: tuple[Part, ...] = (), mark: str = EDITION) -> bool:
    """All parts into the folder. told(bytes so far). False if it was cancelled. What has come is kept for the next try."""
    folder.mkdir(parents=True, exist_ok=True)
    so_far, parts = 0, missing(folder, parts)
    if _says(folder) and any(p.name.endswith(".whl") for p in parts):
        (folder / "ready").unlink()
    elif _says(folder):
        (folder / "ready").write_text(EDITION + " -")           # the libraries, and no model
    with httpx.Client(headers={"User-Agent": f"ImmiCasa/{__version__}"}, follow_redirects=True, transport=transport,
                      timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT)) as web:
        for part in parts:
            path = folder / part.name
            if not (path.exists() and path.stat().st_size == part.size and _sum(path) == part.sha256):
                if not _fetch_one(web, part, path, lambda n: told(so_far + n), cancelled):
                    return False
            so_far += part.size
            told(so_far)
    if any(p.name.endswith(".whl") for p in parts):
        _unpack(folder, parts)
    if any(p.name == "visual.onnx" for p in parts):             # another model for smart search may have had a hundred files more
        for path in folder.iterdir():
            if path.is_file() and path.name != "ready" and path.name not in {p.name for p in parts}:
                path.unlink(missing_ok=True)
    (folder / "ready").write_text(mark)
    return True


def _unpack(folder: Path, parts: tuple[Part, ...]) -> None:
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


def _fetch_one(web: httpx.Client, part: Part, path: Path, told, cancelled) -> bool:
    tmp = path.with_name(f"{path.name}.{part.sha256[:8]}.part")       # not on with half of another model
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
    for name in {p.name for p in (*of(USUAL), *reader("small"), *(p for model in LOOKERS.values() for p in model))}:
        for path in (folder / name, *folder.glob(name + "*.part")):
            path.unlink(missing_ok=True)
    for name in (LIBRARIES, LIBRARIES + ".new"):
        shutil.rmtree(folder / name, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def usable() -> bool:
    """The libraries are made for this Python."""
    return sys.version_info[:2] == (3, 13) and sys.maxsize > 2 ** 32
