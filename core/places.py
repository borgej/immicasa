"""Where things are on a map. Qt-free. The world is a square from 0 to 1 both ways (Web Mercator), as map tiles are cut."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field

NORTH = 85.0511                                 # the map ends here


def to_world(lat: float, lon: float) -> tuple[float, float]:
    lat = math.radians(max(-NORTH, min(NORTH, lat)))
    return (lon + 180) / 360 % 1.0, (1 - math.asinh(math.tan(lat)) / math.pi) / 2


def from_world(x: float, y: float) -> tuple[float, float]:
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), x % 1.0 * 360 - 180


@dataclass
class Group:
    x: float                                    # the middle of the pictures in it
    y: float
    ids: list[str] = field(default_factory=list)
    cell: tuple[int, int] = (0, 0)


def grouped(points: Iterable[tuple[str, float, float]], cell: float) -> list[Group]:
    """points: id and place in the world, the most important first. cell: how near they are put together, in parts of the world.
    The same pictures are together however the map is moved, as the squares are fixed to the world."""
    cells: dict[tuple[int, int], Group] = {}
    for i, x, y in points:
        key = int(x / cell), int(y / cell)
        if (g := cells.get(key)) is None:
            cells[key] = g = Group(0.0, 0.0, cell=key)
        g.ids.append(i)
        g.x += x
        g.y += y
    for g in cells.values():
        g.x, g.y = g.x / len(g.ids), g.y / len(g.ids)
    return sorted(cells.values(), key=lambda g: len(g.ids))


def columns(left: float, right: float, cell: float) -> set[int]:
    """The columns of squares that are seen between these two, which may lie on each side of the date line."""
    if right - left >= 1:
        return set(range(math.ceil(1 / cell) + 1))
    left, right = left % 1.0, right % 1.0
    parts = [(left, right)] if left <= right else [(left, 1.0), (0.0, right)]
    return {c for a, b in parts for c in range(int(a / cell), int(b / cell) + 1)}


def around(points: list[tuple[float, float]], wide: float, high: float, tile: int, most: int) -> tuple[float, float, int]:
    """The middle and the zoom that show all the points in a room of this many pixels."""
    if not points:
        return 0.5, 0.35, 1
    xs, ys = sorted({p[0] for p in points}), [p[1] for p in points]
    # over the date line when that is the shorter way
    gap, start = max(((b - a) % 1.0 or 1.0, b) for a, b in zip(xs, xs[1:] + xs[:1])) if len(xs) > 1 else (1.0, xs[0])
    span, tall = 1.0 - gap, max(ys) - min(ys)
    zoom = most
    while zoom > 1 and (span * tile * 2 ** zoom > wide or tall * tile * 2 ** zoom > high):
        zoom -= 1
    return (start + span / 2) % 1.0, (max(ys) + min(ys)) / 2, zoom


def tiles(x: float, y: float, zoom: int, wide: float, high: float, tile: int) -> list[tuple[int, int, float, float]]:
    """The tiles that are seen with this in the middle: column, row, and where the corner goes. Those nearest the middle first."""
    n, left, top = 2 ** zoom, x * tile * 2 ** zoom - wide / 2, y * tile * 2 ** zoom - high / 2
    found = [(c % n, r, c * tile - left, r * tile - top)
             for r in range(max(0, math.floor(top / tile)), min(n - 1, math.floor((top + high) / tile)) + 1)
             for c in range(math.floor(left / tile), math.floor((left + wide) / tile) + 1)]
    return sorted(found, key=lambda t: (t[2] + tile / 2 - wide / 2) ** 2 + (t[3] + tile / 2 - high / 2) ** 2)
