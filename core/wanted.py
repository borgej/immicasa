"""What the user looks for in Immich, beyond the words: who, where, when and so on. Qt-free."""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from core.language import many, tr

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
    for name, day, hour in (("takenAfter", wanted.get("from"), time.min), ("takenBefore", wanted.get("to"), time.max)):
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
    return out


def told(wanted: dict[str, Any]) -> str:
    """In the words of the user, for the heading above the pictures."""
    days = [f"{d[8:]}.{d[5:7]}.{d[:4]}" if d else "" for d in (wanted.get("from"), wanted.get("to"))]
    stars = wanted.get("stars")
    parts = [*(wanted.get("people") or {}).values(), *([tr("uten etiketter")] if wanted.get("no_label") else (wanted.get("labels") or {}).values()),
             next((wanted[k] for k in reversed(PLACES) if wanted.get(k)), ""),
             " ".join(wanted[k] for k in ("make", "model") if wanted.get(k)), wanted.get("lensModel", ""),
             "–".join(days) if any(days) else "",
             "" if not stars else tr("uten stjerner") if stars == NO_STARS else many(stars, "1 stjerne", "{n} stjerner"),
             tr("favoritter") if wanted.get("favorite") else "", tr("ikke i album") if wanted.get("no_album") else "",
             tr("i arkivet") if wanted.get("archive") else ""]
    return ", ".join(p for p in parts if p)


def count(wanted: dict[str, Any]) -> int:
    """How many kinds of things are asked for."""
    return sum(bool(wanted.get(k)) for k in ("people", "stars", "favorite", "no_album", "archive")) + sum(
        any(wanted.get(k) for k in some) for some in (PLACES, CAMERA, ("from", "to"), ("labels", "no_label")))
