"""Pictures that are probably the same, and which of them to keep. The source does not matter here."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.language import tr
from core.config import SAME_SHAPE, SMALLER_COPY
from core.library import Asset, asset_from_dto

SURE, CHECK, VIDEO, SERIES = "sure", "check", "video", "series"
ORDER = (SURE, CHECK, VIDEO, SERIES)
COPY_NUMBER = re.compile(r"(\s*\(\d+\)|\s*-\s*(kopi|copy))+$", re.IGNORECASE)      # what Windows and browsers add

SCREENSHOT = re.compile(r"skjermbilde|skjermdump|screen ?shot|screen_shot", re.IGNORECASE)


@dataclass(eq=False, slots=True)
class Copy:
    asset: Asset
    name: str
    width: int
    height: int
    size: int                                   # bytes
    details: int = 0                            # how much is known about it: date, place, camera
    sha: str = ""                               # what is in the file, when it may be the same as another one
    folder: str = ""                            # on the PC
    print: bytes = b""                          # what it is compared by there

    @property
    def quality(self) -> tuple:
        stem = self.name.rsplit(".", 1)[0]      # of two that are the same: the one without «(2)», in the shortest place
        return self.width * self.height, self.size, self.details, not COPY_NUMBER.search(stem), -len(self.folder), -len(stem)


@dataclass(eq=False, slots=True)
class Group:
    id: str
    copies: list[Copy]                          # the best one first
    kind: str = CHECK
    why: str = ""
    keep: set[str] = field(default_factory=set)
    best: set[str] = field(default_factory=set)      # the best copy of each picture
    order: int = 0

    @property
    def trash(self) -> list[Copy]:
        return [c for c in self.copies if c.asset.id not in self.keep]

    def keep_only(self, ident: str) -> None:
        self.keep = {ident}

    def keep_all(self) -> None:
        """Kept together they are no longer duplicates. Once more: back to the best."""
        if self.trash:
            self.keep = {c.asset.id for c in self.copies}
        else:
            self.keep = set(self.best) if len(self.best) < len(self.copies) else {self.copies[0].asset.id}

    def toggle(self, ident: str) -> None:
        if self.keep != {ident}:                # one is always kept
            self.keep ^= {ident}


def _name(c: Copy) -> tuple[str, str]:
    """'IMG_1 (2).jpg' -> ('img_1', '(2)')"""
    whole = c.name.rsplit(".", 1)[0].casefold()
    stem = COPY_NUMBER.sub("", whole)
    return stem, whole[len(stem):].strip()


def _one_shape(a: Copy, b: Copy) -> bool:
    if not (a.width and a.height and b.width and b.height):
        return False
    x, y = a.width / a.height, b.width / b.height
    return max(x, y) / min(x, y) - 1 <= SAME_SHAPE


def _one_name(a: Copy, b: Copy) -> bool:
    (x, n), (y, m) = _name(a), _name(b)
    return x == y and (n == m or not (n and m))     # 'Ferie (1)' and 'Ferie (2)' are often two pictures


def _one_time(a: Copy, b: Copy) -> bool:
    return a.asset.taken[:19] == b.asset.taken[:19]


def _one_picture(a: Copy, b: Copy, pair: bool) -> bool:
    if a.sha and a.sha == b.sha:
        return True
    if not _one_shape(a, b):
        return False
    if _one_name(a, b):                         # 'image.jpg' says nothing when the time differs
        return _one_time(a, b) or sum(ch.isdigit() for ch in _name(a)[0]) >= 3
    # Another name and much smaller is a copy someone was sent. In the same size it is the next picture of a series,
    # and screenshots look alike whatever they show.
    big, small = sorted((a.width * a.height, b.width * b.height), reverse=True)
    return (big >= small * SMALLER_COPY and (pair or _one_time(a, b))
            and not (SCREENSHOT.search(a.name) and SCREENSHOT.search(b.name)))


def pictures(copies: list[Copy]) -> list[list[Copy]]:
    """The copies sorted by which picture they show. Immich also groups pictures that only look alike.
    A copy must match all the others of its picture: a small one may resemble two that are different."""
    found: list[list[Copy]] = []
    for c in copies:
        same = next((s for s in found if all(_one_picture(c, x, len(copies) == 2) for x in s)), None)
        if same is None:
            found.append([c])
        else:
            same.append(c)
    return found


def judge(copies: list[Copy], found: list[list[Copy]]) -> tuple[str, str]:
    first = copies[0]
    if first.sha and all(c.sha == first.sha for c in copies):
        return SURE, tr("Nøyaktig samme fil")
    if not all(c.asset.is_image for c in copies):
        return VIDEO, tr("Bare ett stillbilde sammenlignet")
    if len(found) == len(copies):
        return SERIES, (tr("Trolig ulike bilder") if all(_one_shape(first, c) for c in copies) else tr("Ulikt utsnitt"))
    if len(found) > 1:
        return CHECK, tr("{found} ulike bilder", found=len(found))
    if not all(_one_time(first, c) for c in copies):
        return CHECK, tr("Ulike tidspunkt")
    if len({_name(c)[0] for c in copies}) > 1:
        return CHECK, tr("Ulike filnavn")
    return SURE, tr("Samme navn, tid og utsnitt")


def make_group(ident: str, copies: list[Copy], order: int = 0) -> Group:
    copies = sorted(copies, key=lambda c: c.quality, reverse=True)
    found = pictures(copies)
    best = {max(same, key=lambda c: c.quality).asset.id for same in found}
    return Group(ident, copies, *judge(copies, found), best, set(best), order)


def arranged(groups: list[Group]) -> list[Group]:
    """The sure ones first, then newest first, so that most of the work is quick."""
    groups = sorted(groups, key=lambda g: g.copies[0].asset.taken, reverse=True)
    groups.sort(key=lambda g: ORDER.index(g.kind))
    for n, g in enumerate(groups):
        g.order = n
    return groups


def from_immich(answer: list[dict]) -> list[Group]:
    def copy(d: dict) -> Copy:
        x = d.get("exifInfo") or {}
        return Copy(asset_from_dto(d), d["originalFileName"], d.get("width") or 0, d.get("height") or 0,
                    x.get("fileSizeInByte") or 0, sum(bool(v) for v in x.values()))
    return arranged([make_group(g["duplicateId"], [copy(d) for d in g["assets"]])
                     for g in answer if len(g["assets"]) > 1])
