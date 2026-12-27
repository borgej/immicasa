"""New names for files on this PC: worked out first, so they can be shown, then carried out.

A file goes straight to its new name. Only files that swap names go by way of a third one. The library writes down which
file is to go where before anything is done (see `Catalog.rename`), so whatever stops the work, it can be put right."""

from __future__ import annotations

import errno
import os
import time
from dataclasses import dataclass
from pathlib import Path

from core.language import many, tr
from core import config

FORBIDDEN = set('<>:"/\\|?*') | {chr(n) for n in range(32)}
RESERVED = {"con", "prn", "aux", "nul", *(f"{d}{n}" for d in ("com", "lpt") for n in range(1, 10))}


SWAP = "immicasa"               # the ending of a file while it waits for its name


@dataclass(frozen=True)
class Wish:
    text: str = ""              # empty: only the date and the number
    date: bool = False          # 2024-05-11 in front
    first: int = 1


def problem(text: str, first: bool = True) -> str:
    """Why Windows will not have this name, for the user. Empty when it is fine. first: nothing comes before it."""
    if len(text) > config.NAME_MOST:
        return tr("Navnet er for langt. Det kan ha høyst {most} tegn.", most=config.NAME_MOST)
    bad = sorted(FORBIDDEN & set(text))
    if bad:
        return tr("Et filnavn kan ikke inneholde {what}", what=" ".join(c if c.isprintable() else tr("linjeskift") for c in bad))
    if first and text.startswith((".", "$")):       # these are hidden, or not pictures at all, and the search goes past them
        return tr("Navnet kan ikke begynne med {sign}, for slike filer vises ikke i biblioteket.", sign=text[0])
    if text.split(".")[0].strip().casefold() in RESERVED:
        return tr("Windows bruker «{name}» til noe annet.", name=text)
    return tr("Et filnavn kan ikke slutte med punktum.") if text.endswith(".") else ""


class Folders:
    """What there is in the folders of these files, and which of it stays when they get new names. Looked up once."""

    def __init__(self, paths: list[str]):
        key = os.path.normcase
        self._ours = {key(p) for p in paths}
        self._there: set[str] = set()
        for folder in {os.path.dirname(p) for p in self._ours}:
            try:
                self._there.update(os.path.join(folder, key(e.name)) for e in os.scandir(folder))
            except OSError:                     # the renaming itself will tell what is wrong
                pass
        raw = {start for start, end in map(os.path.splitext, self._there) if end in config.RAW}
        leaving = set(self._ours)
        for p in self._ours:
            whole, start = notes(p)
            leaving.add(whole)
            if p.endswith(tuple(config.RAW)) or os.path.splitext(p)[0] not in raw:
                leaving.add(start)
        self._stay = self._there - leaving
        self._starts = {start for start, end in map(os.path.splitext, self._stay) if end in config.PICKED or end in config.RAW}

    def __len__(self) -> int:
        return len(self._ours)

    def free(self, path: str, new: str) -> bool:
        """Not the name of a file that stays, and nobody's notes will be taken for those of another picture."""
        new = os.path.normcase(new)
        if new == os.path.normcase(path):
            return True
        shared = notes(os.path.normcase(path))[1] in self._there and os.path.splitext(new)[0] in self._starts
        return not (shared or new in self._stay or any(n in self._stay for n in notes(new)))


def plan(files: list[tuple[str, str]], wish: Wish, folders: Folders | None = None) -> list[tuple[str, str]]:
    """files: (path, taken as 2024-05-11T…) in the order they get their numbers. (old, new) for each; every one stays
    in its folder and keeps its ending. Names of files that are not renamed are never taken. folders: made for all that
    are to be renamed, when files is only the first of them."""
    folders = folders or Folders([path for path, _taken in files])
    used: set[str] = set()
    several, wide = len(files) > 1, max(3, len(str(wish.first + max(len(files), len(folders)) - 1)))
    result, number = [], wish.first
    for path, taken in files:
        old = Path(path)
        start = " ".join(x for x in (taken[:10] if wish.date else "", wish.text.strip()) if x)
        while True:
            name = "-".join(x for x in (start, f"{number:0{wide}}" if several or not start else "") if x)
            new = str(old.with_name(name + old.suffix))
            key = os.path.normcase(new)
            if key not in used and folders.free(path, new):
                break
            if not several and start:           # one picture only gets a number when its name is taken
                several = True
                continue
            number += 1
        used.add(key)
        number += 1
        result.append((path, new))
    return result


def notes(path: str) -> tuple[str, str]:
    """What other programs call their notes about a picture: IMG.CR2.xmp in darktable and digiKam, IMG.xmp in Lightroom."""
    return path + ".xmp", os.path.splitext(path)[0] + ".xmp"


def beside(path: str) -> list[int]:
    """Which of the `notes` there are. The last kind belongs to the raw file when there is one with that name."""
    whole, start = notes(path)
    ending = os.path.splitext(path)[1].lower()
    raw = lambda: any(os.path.exists(os.path.splitext(path)[0] + e) for e in config.RAW)
    return [n for n, there in enumerate((os.path.exists(whole), os.path.exists(start) and (ending in config.RAW or not raw()))) if there]


def note(path: str) -> str:
    """Where notes about this picture are to be written. IMG.xmp only if it cannot be about another one, such as the film or the
    JPEG from the same moment."""
    whole, start = notes(path)
    if os.path.exists(whole) or not os.path.exists(start):
        return whole
    stem, mine = os.path.splitext(path)
    others = config.RAW if mine.lower() in config.RAW else config.PICKED | config.RAW       # a raw file goes before the others
    return whole if any(os.path.exists(stem + e) for e in others if e != mine.lower()) else start


def steps(moves: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The order that never lets a file meet another one. In a ring, one of them steps aside first."""
    key = os.path.normcase
    left: dict[str, tuple[str, str]] = {}
    for a, b in moves:
        if a != b:
            left.setdefault(key(a), (a, b))
    result: list[tuple[str, str]] = []
    while left:
        chain = [next(iter(left))]              # from this one to the one whose name it wants, and so on
        seen = set(chain)
        while (after := key(left[chain[-1]][1])) in left and after not in seen:
            chain.append(after)
            seen.add(after)
        if after not in seen or after == chain[-1]:         # the last one goes where it is free, then the one before it …
            result += [left.pop(k) for k in reversed(chain)]
            continue
        inside = chain[chain.index(after):]
        a, b = left.pop(inside[-1])
        result += [(a, aside(a)), *(left.pop(k) for k in reversed(inside[:-1])), (aside(a), b)]
    return result


def aside(path: str) -> str:
    return f"{path}.{SWAP}"


def plain(path: str) -> str:
    """The name without the ending it has while it waits."""
    return path.removesuffix("." + SWAP)


def move(a: str, b: str, waits: tuple[float, ...] | None = None) -> None:
    """waits: how long to wait each time the file is in use, before it is given up."""
    if os.path.exists(b) and not os.path.samefile(a, b):    # os.rename on Windows says so too, but not elsewhere
        raise FileExistsError(errno.EEXIST, tr("«{name}» finnes fra før.", name=Path(b).name))
    for wait in (*(config.RENAME_WAITS if waits is None else waits), None):
        try:
            return os.rename(a, b)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def moved(paths: list[str], folder: str) -> list[str]:
    """What the files are to be called in another folder: as now, or with a number where the name is taken there. A raw file
    and its JPEG go on having the same name, and nobody's notes will be taken for those of another picture."""
    key = os.path.normcase
    try:
        taken = {os.path.splitext(key(e.name))[0] for e in os.scandir(folder)}      # of IMG.jpg.xmp this is IMG.jpg
    except OSError as exc:
        raise FileNotFoundError(errno.ENOENT, "", folder) from exc
    if any(os.stat(p).st_dev != os.stat(folder).st_dev for p in paths):
        raise ValueError(tr("Filer kan bare flyttes til en mappe på samme disk. Bruk «Kopier til mappe» i stedet."))
    together: dict[str, list[str]] = {}
    for path in paths:
        together.setdefault(key(os.path.splitext(path)[0]), []).append(path)
    new = {}
    for files in together.values():
        n, number = 1, ""
        while any({key(stem + number), key(stem + number + end)} & taken
                  for stem, end in (os.path.splitext(os.path.basename(p)) for p in files)):
            n += 1
            number = f" ({n})"
        for path in files:
            stem, end = os.path.splitext(os.path.basename(path))
            new[path] = os.path.join(folder, stem + number + end)
        taken |= {key(os.path.splitext(os.path.basename(new[p]))[0]) for p in files} | {key(os.path.basename(new[p])) for p in files}
    return [new[p] for p in paths]


class Halfway(OSError):
    """Something failed, and not every file could get the name it had back at once. moved: (that name, the one it has now).
    waiting: how many get theirs back later, when they are no longer in use or their disk is there again.
    back: it was old names they were to get."""

    def __init__(self, moved: list[tuple[str, str]], waiting: int, back: bool = False):
        self.moved, self.waiting = moved, waiting
        text = tr("Noen filer kunne ikke nås.")
        if waiting:
            text += " " + (many(waiting, "1 fil får det nye navnet tilbake når det går.", "{n} filer får det nye navnet tilbake når det går.")
                           if back else
                           many(waiting, "1 fil får det gamle navnet tilbake når det går.", "{n} filer får det gamle navnet tilbake når det går."))
        if others := [Path(b).name for _a, b in moved][waiting:]:
            first = tr("«{name}»", name=others[0]) + (tr(" og {n} til", n=len(others) - 1) if others[1:] else "")
            text += " " + tr("{files} fikk et annet navn, fordi det nye er tatt." if back else
                             "{files} fikk et annet navn, fordi det gamle er tatt.", files=first)
        super().__init__(text)
