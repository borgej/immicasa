"""The sums behind a face film: which pictures, where they lie, and what is seen when. Qt-free."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from core import config


def spread(times: Sequence[str], most: int) -> list[int]:
    """Which of the pictures, that come in the order they were taken. Half by number and half by time, so that a year with few
    pictures is not lost, and a year with many is not everything."""
    n = len(times)
    if n <= most:
        return list(range(n))
    if most < 2:
        return [0][:most]
    when = [_seconds(t) for t in times]
    span = when[-1] - when[0]
    at = [i / (n - 1) + ((w - when[0]) / span if span > 0 else i / (n - 1)) for i, w in enumerate(when)]       # 0 to 2, and never down
    out, i = [], 0
    for k in range(most):
        want, last = 2 * k / (most - 1), n - (most - k)     # the others must have room too
        while i < last and abs(at[i + 1] - want) <= abs(at[i] - want):
            i += 1
        out.append(i)
        i += 1
    return out


def _seconds(taken: str) -> float:
    try:
        return (datetime.fromisoformat(taken[:19]) - datetime(1970, 1, 1)).total_seconds()      # timestamp() knows nothing before 1970
    except ValueError:
        return 0.0


def laid(face: tuple[float, float, float, float], picture: tuple[int, int], sheet: tuple[int, int], size: float) -> tuple[float, float, float, float]:
    """Where the picture goes (x, y, width, height) for the face to be in the same place each time. face: in fractions of the picture.
    size: how much of the sheet's shorter side the face takes."""
    (x0, y0, x1, y1), (pw, ph), (w, h) = face, picture, sheet
    tall = max((y1 - y0) * ph, (x1 - x0) * pw, 1.0)
    scale = size * min(w, h) / tall
    return w / 2 - (x0 + x1) / 2 * pw * scale, h * config.FACEFILM_HEIGHT - (y0 + y1) / 2 * ph * scale, pw * scale, ph * scale


def seen(t: float, each: float, count: int) -> tuple[int, float]:
    """(which picture, how much of the next one is over it) after t seconds."""
    n = min(count - 1, max(0, int(t / each)))
    if n >= count - 1:
        return count - 1, 0.0
    fade = each * config.FACEFILM_FADE
    into = (t - n * each - (each - fade)) / fade
    return n, 0.0 if into <= 0 else into * into * (3 - 2 * into)        # softly in and out
