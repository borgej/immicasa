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


def in_order(people: list[dict], by: str, counts: dict[str, int]) -> list[dict]:
    """by: "name", or "count" for most pictures first. Those without a name are last. Until the numbers are known, the order is
    the one Immich gives, which is nearly the same."""
    if by == "name":
        return sorted(people, key=lambda p: (not p["name"], key(p["name"])))
    return sorted(people, key=lambda p: (not p["name"], -counts.get(p["id"], 0)))
