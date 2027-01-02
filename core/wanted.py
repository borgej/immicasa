"""What the user looks for in Immich, beyond the words: who, where, when and so on. Qt-free."""

from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, time, timedelta
from functools import lru_cache
from typing import Any

from core.language import tr

PLACES, CAMERA = ("country", "state", "city"), ("make", "model", "lensModel")
NO_STARS = -1


def fields(wanted: dict[str, Any]) -> dict[str, Any]:
    """The same in the words of Immich."""
    out = {k: wanted[k] for k in (*PLACES, *CAMERA) if wanted.get(k)}
    if wanted.get("people"):
        out["personIds"] = list(wanted["people"])
    if wanted.get("no_label"):
        out["tagIds"] = None                    # that is how Immich asks for those without any
    elif wanted.get("labels"):
        out["tagIds"] = list(wanted["labels"])
    one = scope(wanted).get("day")              # within that day, whatever else is asked for
    for name, day, hour in (("takenAfter", max(filter(None, (wanted.get("from"), one)), default=""), time.min),
                            ("takenBefore", min(filter(None, (wanted.get("to"), one)), default=""), time.max)):
        if day:                                 # the day as it is on this PC
            at = datetime.combine(datetime.fromisoformat(day), hour)
            try:
                at = at.astimezone()
            except OSError:                     # Windows does not know the time zone before 1970: as in an ordinary winter
                at = at.replace(tzinfo=datetime(2001, 1, 15).astimezone().tzinfo)
            out[name] = at.isoformat(timespec="milliseconds")
    if stars := wanted.get("stars"):
        out["rating"] = None if stars == NO_STARS else stars
    for name, field in (("favorite", "isFavorite"), ("no_album", "isNotInAlbum")):
        if wanted.get(name):
            out[field] = True
    if wanted.get("archive"):
        out["visibility"] = "archive"
    for name, value in scope(wanted).items():
        if many_of := {"albumId": "albumIds", "personId": "personIds", "tagId": "tagIds"}.get(name):
            if name != "tagId" or not wanted.get("no_label"):
                out[many_of] = [*(out.get(many_of) or []), value]
        elif name == "personIds":
            out[name] = [*out.get(name, []), *value]
        elif name not in ("kind", "day"):
            out.setdefault(name, value)
    return out


def scope(wanted: dict[str, Any]) -> dict[str, Any]:
    """What the user looked at when the filters were chosen, as filters. "within" has its name too. Nothing: everywhere."""
    return wanted["within"][1] if wanted.get("within") else {}


def impossible(wanted: dict[str, Any]) -> bool:
    """Whether nothing can fit, because what is asked for is not where the user looks. Immich can only be asked for one town at a time."""
    within = scope(wanted)
    return bool(wanted.get("no_label") and "tagId" in within or any(wanted.get(k) and within.get(k, wanted[k]) != wanted[k] for k in (*PLACES, *CAMERA))
                or "day" in within and not (wanted.get("from") or within["day"]) <= within["day"] <= (wanted.get("to") or within["day"]))


def heading(text: str, wanted: dict[str, Any], everything: str = "") -> str:
    """Above what was found."""
    about = told(wanted)
    if wanted.get("within"):
        return f"{wanted['within'][0]}: " + ", ".join(filter(None, (text, about)))
    if not text and not any(v for k, v in wanted.items() if k != "shots") and about:
        return f"{tr('Alle bilder')}, {about}"
    return tr("Søk: {query}", query=", ".join(filter(None, (text, about))) or everything)


def left_out(said: dict[str, Any], hidden: tuple[str, ...]) -> tuple[str, ...]:
    """Which of the labels that are out of sight are left out of this search. Takes what is only about that out of `said`."""
    put, shots = said.pop("put", False), said.pop("shots", False)
    return () if put or shots else tuple(h for h in hidden if h not in said.get("tagIds", ()))


# ---- the pictures on the PC
ANY, NAME, FOLDER, LABEL, CAPTION, PERSON = "", "name", "folder", "label", "caption", "person"
WRITTEN = "written"                             # what is written in the picture: see ui/reading.py
CONTENT = "content"                             # what is in the picture: see ui/seeing.py


@lru_cache(256)
def _pattern(word: str) -> re.Pattern:
    return re.compile("".join({"*": ".*", "?": "."}.get(c) or re.escape(c) for c in word), re.DOTALL)


def wild(word: str) -> bool:
    return "*" in word or "?" in word


_FILE = re.compile(r"\w[_.\\]\w|[^\W\d_]\d|\d[^\W\d_]")


def describes(text: str) -> bool:
    """Whether the words may say what is in a picture. The name of a file does not, nor does a number."""
    return not wild(text) and not _FILE.search(text) and bool(re.search(r"[^\W\d_]{2}", text))


_LOOK_ALIKE = str.maketrans({"ø": "o", "φ": "o", "0": "o", "æ": "ae", "œ": "oe", "1": "l", "|": "l", "i": "l", "ß": "ss"})


def plain(text: str) -> str:
    """Letters that are read for each other become the same, and what is not a letter or a number is a space."""
    text = unicodedata.normalize("NFKD", text.casefold().translate(_LOOK_ALIKE))
    return " ".join(re.sub(r"[^\w]+", " ", "".join(c for c in text if not unicodedata.combining(c)).translate(_LOOK_ALIKE)).split())


@lru_cache(1 << 17)
def nearly(word: str, words: str) -> bool:
    """Whether the word is there, both as from `plain`. In a longer one a letter may be wrong, too many or missing, and in a long one two beside each other."""
    if word in words:
        return True
    may = 0 if len(word) < 5 else 1 if len(word) < 8 else 2
    return may > 0 and any(abs(len(w) - len(word)) <= may and _apart(word, w) <= may for w in words.split())


def alike(a: str, b: str) -> bool:
    """Whether two lines are the same one, read twice. One with a number in it must be read the same: that may be all that differs."""
    x, y = plain(a), plain(b)
    may = 0 if min(len(x), len(y)) < 5 or re.search(r"\d", a + b) else 1 if len(x) < 8 else 2
    return x == y or abs(len(x) - len(y)) <= may and _apart(x, y) <= may


def _apart(a: str, b: str) -> int:
    """How long the part is where they differ."""
    least, n, m = min(len(a), len(b)), 0, 0
    while n < least and a[n] == b[n]:
        n += 1
    while m < least - n and a[-1 - m] == b[-1 - m]:
        m += 1
    return max(len(a), len(b)) - n - m


def fits(word: str, *texts: str | None) -> bool:
    """Whether the word, in small letters, is in one of them. With * or ? it must be the whole of one: * is anything, ? is one character."""
    known = [t.casefold() for t in texts if t]
    return any(map(_pattern(word).fullmatch, known)) if wild(word) else any(word in t for t in known)


def named(word: str, name: str) -> bool:
    return fits(word, name, name.rpartition(".")[0])


def patterns(said: str) -> tuple[str, ...]:
    """What the user has written in the settings, with ; between: names of files that are not shown among all the others."""
    return tuple(dict.fromkeys(p for p in (p.strip().casefold() for p in said.split(";")) if p.strip("*? ")))


@lru_cache(4096)
def foldered(word: str, folder: str) -> bool:
    return fits(word, folder, *(folder.split("\\") if wild(word) else ()))


@lru_cache(4096)
def below(place: str, folder: str) -> bool:
    """The folder is this one, or somewhere in it. As in Windows, where capital letters say nothing."""
    start = os.path.normcase(place).rstrip("\\") + "\\"
    return (os.path.normcase(folder).rstrip("\\") + "\\").startswith(start)


def _midnight(day: str, later: int = 0) -> float:
    at = datetime.fromisoformat(day) + timedelta(days=later)
    return at.timestamp() if at.year > 1970 else 0.0             # Windows does not know the time zone before that


def local_fields(wanted: dict[str, Any]) -> dict[str, Any]:
    """The same as filters for the library on the PC. put: where the user has put them, so screenshots are shown too."""
    within = {k: v for k, v in scope(wanted).items() if k != "kind"}
    out: dict[str, Any] = within | ({"put": True} if within.keys() & {"folder", "tagId", "albumId", "isFavorite"} else {}) | {k: True for k, name in (("isFavorite", "favorite"), ("shots", "shots")) if wanted.get(name)}
    if wanted.get("people"):
        out["personIds"] = [*within.get("personIds", ()), *wanted["people"]]
    if wanted.get("no_label"):
        out["no_label"] = True
    elif wanted.get("labels"):
        out["tagIds"] = list(wanted["labels"])
    if wanted.get("from") or wanted.get("to"):
        out["between"] = wanted.get("from") or "", wanted.get("to") or "9999"
    if wanted.get("changed_from") or wanted.get("changed_to"):
        out["changed"] = (_midnight(wanted["changed_from"]) if wanted.get("changed_from") else 0.0,
                          _midnight(wanted["changed_to"], 1) if wanted.get("changed_to") else float("inf"))
    return out


def _span(first: str | None, last: str | None) -> str:
    days = [f"{d[8:]}.{d[5:7]}.{d[:4]}" if d else "" for d in (first, last)]
    return "–".join(days) if any(days) else ""


def told(wanted: dict[str, Any]) -> str:
    """In the words of the user, for the heading above the pictures."""
    changed = _span(wanted.get("changed_from"), wanted.get("changed_to"))
    stars = wanted.get("stars")
    parts = [*(wanted.get("people") or {}).values(), *([tr("uten etiketter")] if wanted.get("no_label") else (wanted.get("labels") or {}).values()),
             next((wanted[k] for k in reversed(PLACES) if wanted.get(k)), ""),
             " ".join(wanted[k] for k in ("make", "model") if wanted.get(k)), wanted.get("lensModel", ""),
             _span(wanted.get("from"), wanted.get("to")), tr("endret {when}", when=changed) if changed else "",
             "" if not stars else tr("uten vurdering") if stars == NO_STARS else "★" * stars,
             tr("med stjerne") if wanted.get("favorite") else "", tr("ikke i album") if wanted.get("no_album") else "",
             tr("i arkivet") if wanted.get("archive") else "", tr("også skjermbilder") if wanted.get("shots") else ""]
    return ", ".join(p for p in parts if p)


def asks(wanted: dict[str, Any]) -> bool:
    """Whether anything is chosen, so that it is a search without words too."""
    return any(v for k, v in wanted.items() if k != "within")


def count(wanted: dict[str, Any]) -> int:
    """How many kinds of things are asked for."""
    return sum(bool(wanted.get(k)) for k in ("people", "stars", "favorite", "no_album", "archive", "shots")) + sum(
        any(wanted.get(k) for k in some) for some in (PLACES, CAMERA, ("from", "to"), ("changed_from", "changed_to"), ("labels", "no_label")))
