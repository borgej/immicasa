"""One rule for when two names are the same person, for every source of pictures."""

from __future__ import annotations

from core.language import number, tr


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
    the one Immich gives, which is nearly the same. Those hidden in Immich always stay in that one: their numbers come a few
    at a time, as they are scrolled to, and nobody must move then."""
    if by == "name":
        return sorted(people, key=lambda p: (not p["name"], key(p["name"])))
    many = lambda p: p["count"] if "count" in p else 0 if p.get("isHidden") else counts.get(p["id"], 0)
    return sorted(people, key=lambda p: (not p["name"], -many(p)))


def together(names: list[str]) -> str:
    """What the pictures with all of these are called."""
    if len(names) > 3:
        return tr("{some} og {n} til", some=", ".join(names[:2]), n=number(len(names) - 2))
    return tr("{some} og {last}", some=", ".join(names[:-1]), last=names[-1]) if names[1:] else names[0]
