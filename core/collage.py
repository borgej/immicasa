"""Where the pictures of a collage go. Qt-free: shapes in, places out. All places are parts of the width and height of the sheet."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from core import config

KINDS = "mosaic", "centre", "grid", "pile", "contact", "blend"


@dataclass(frozen=True)
class Place:
    x: float                                    # the upper left corner, before it is turned
    y: float
    w: float
    h: float
    angle: float = 0.0                          # in degrees, about its middle
    whole: bool = False                         # the picture is seen whole in there, and not cropped to fill it


def _rows(shapes: Sequence[float], sheet: float) -> list[list[int]]:
    """In order, in as many rows as crop the pictures the least."""
    best, found = math.inf, [list(range(len(shapes)))]
    for count in range(1, len(shapes) + 1):
        want, rows, row, total = sum(shapes) / count, [], [], 0.0
        for n, shape in enumerate(shapes):
            left = count - len(rows)            # rows to fill, this one too
            if row and left > 1 and (total + shape / 2 > want or len(shapes) - n < left):
                rows.append(row)
                row, total = [], 0.0
            row.append(n)
            total += shape
        rows.append(row)
        high = sum(sheet / sum(shapes[n] for n in r) for r in rows)      # of the sheet's height, if nothing was cropped
        if (off := abs(math.log(high))) < best:
            best, found = off, rows
    return found


def _mosaic(shapes: Sequence[float], sheet: float, box=(0.0, 0.0, 1.0, 1.0)) -> list[Place]:
    left, top, wide, high = box
    rows = _rows(shapes, sheet * wide / high)
    heights = [1 / sum(shapes[n] for n in r) for r in rows]
    places, y = [], top
    for row, part in zip(rows, heights):
        h, x, total = high * part / sum(heights), left, sum(shapes[n] for n in row)
        for n in row:
            w = wide * shapes[n] / total
            places.append(Place(x, y, w, h))
            x += w
        y += h
    return places


def _centre(shapes: Sequence[float], sheet: float) -> list[Place]:
    """The first one large in the middle, and the others around it."""
    others = len(shapes) - 1
    if others < 4:                              # too few to go around
        if not others:
            return _mosaic(shapes, sheet)
        side = config.COLLAGE_MIDDLE
        rest = _mosaic(shapes[1:], sheet, (side, 0.0, 1 - side, 1.0))
        return [Place(0.0, 0.0, side, 1.0), *rest]
    side = config.COLLAGE_MIDDLE
    edge = (1 - side) / 2
    strips = (0.0, 0.0, 1.0, edge), (1 - edge, edge, edge, side), (0.0, 1 - edge, 1.0, edge), (0.0, edge, edge, side)
    longs = [strip[2] * sheet + strip[3] for strip in strips]           # the longer strip gets more of them
    counts = [1, 1, 1, 1]
    for _ in range(others - 4):
        counts[max(range(4), key=lambda s: longs[s] / counts[s])] += 1
    places, n = [Place(edge, edge, side, side)], 1
    for strip, count in zip(strips, counts):
        places += _mosaic(shapes[n:n + count], sheet, strip)
        n += count
    return places


def _grid(shapes: Sequence[float], sheet: float, whole: bool) -> list[Place]:
    n, typical = len(shapes), sorted(shapes)[len(shapes) // 2]
    across = min(range(1, n + 1), key=lambda c: (abs(math.log(sheet / c * math.ceil(n / c) / typical)) + config.COLLAGE_EMPTY * (c * math.ceil(n / c) - n) / n))
    down = math.ceil(n / across)
    last = n - across * (down - 1)
    return [Place((i % across + ((across - last) / 2 if i // across == down - 1 else 0)) / across, i // across / down, 1 / across, 1 / down, whole=whole)
            for i in range(n)]


def _pile(shapes: Sequence[float], sheet: float, chance: random.Random) -> list[Place]:
    """Thrown on the table: spread evenly, and then a little off."""
    cells = _grid(shapes, sheet, False)
    area = min(config.COLLAGE_PILE_MOST, config.COLLAGE_PILE / len(shapes))         # of the sheet, for each
    places = []
    for shape, cell in zip(shapes, cells):
        h = math.sqrt(area * sheet / shape)
        w = h * shape / sheet
        x, y = (at + size * (0.5 + chance.uniform(-config.COLLAGE_OFF, config.COLLAGE_OFF)) for at, size in ((cell.x, cell.w), (cell.y, cell.h)))
        x, y = min(1 - w * 0.45, max(w * 0.45, x)), min(1 - h * 0.45, max(h * 0.45, y))         # may go a little over the edge
        places.append(Place(x - w / 2, y - h / 2, w, h, chance.uniform(-config.COLLAGE_TILT, config.COLLAGE_TILT)))
    return places


def arranged(kind: str, shapes: Sequence[float], sheet: float, seed: int = 0) -> list[Place]:
    """shapes: width / height of each picture, in order. sheet: that of the whole. The pile is drawn in order, the last on top."""
    if not shapes:
        return []
    shapes = [min(config.COLLAGE_LONG, max(1 / config.COLLAGE_LONG, s)) for s in shapes]          # a panorama must leave room for others
    if kind == "centre":
        return _centre(shapes, sheet)
    if kind == "blend":                         # all of them on top of each other
        return [Place(0.0, 0.0, 1.0, 1.0)] * len(shapes)
    if kind == "pile":
        return _pile(shapes, sheet, random.Random(seed))
    if kind in ("grid", "contact"):
        return _grid(shapes, sheet, kind == "contact")
    return _mosaic(shapes, sheet)
