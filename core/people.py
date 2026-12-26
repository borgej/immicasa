"""One rule for when two names are the same person, for every source of pictures."""

from __future__ import annotations


def tidy(name: str) -> str:
    return " ".join(name.split())


def key(name: str) -> str:
    return tidy(name).casefold()


def find(people: list[dict], name: str) -> dict | None:
    """The person who already has this name. A visible one before a hidden one."""
    same = [p for p in people if p["name"] and key(p["name"]) == key(name)]
    return min(same, key=lambda p: bool(p.get("isHidden")), default=None)
