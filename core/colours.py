"""Which colours a picture has, from a few of its points. Counted once, and kept as one number per picture."""

from __future__ import annotations

import base64
import math
from colorsys import rgb_to_hsv
import re
from functools import lru_cache
from operator import mul

from core.language import tr
from core.config import (COLOURS_KEPT, COLOUR_BLACK, COLOUR_BROWN_LIGHT, COLOUR_CODE_POINTS, COLOUR_ENDS, COLOUR_FAINT, COLOUR_GREY, COLOUR_LEAST, COLOUR_LEAST_PLAIN,
                         COLOUR_MOSTLY, COLOUR_PINK, COLOUR_RED_FULL, COLOUR_SKIN_FULL, COLOUR_TINT, COLOUR_WHITE)

NAMES = {"red": tr("rød"), "orange": tr("oransje"), "yellow": tr("gul"), "green": tr("grønn"), "blue": tr("blå"), "purple": tr("lilla"),
         "pink": tr("rosa"), "brown": tr("brun"), "black": tr("svart"), "white": tr("hvit"), "grey": tr("grå"), "mono": tr("svart-hvitt")}
BITS = {name: 1 << n for n, name in enumerate(NAMES)}       # stored, so new ones go last
UNSEEN = 1 << 30                                           # for a picture nobody can draw: no colour at all
PLAIN = ("black", "white", "grey")


def name_of(r: int, g: int, b: int) -> str:
    """What most people would call this colour."""
    hue, full, light = rgb_to_hsv(r / 255, g / 255, b / 255)
    if light < COLOUR_BLACK:
        return "black"
    if full < COLOUR_GREY:
        return "white" if light > COLOUR_WHITE else "grey"
    if full * light < COLOUR_FAINT:                 # dark or pale, with only a hint of colour
        return "grey"
    name = next(n for end, n in COLOUR_ENDS if hue * 360 < end)
    if name in ("red", "orange", "yellow") and light < COLOUR_BROWN_LIGHT and (name != "red" or full < COLOUR_RED_FULL):
        return "brown"
    if name == "orange" and full < COLOUR_SKIN_FULL:             # skin, sand and wood
        return "brown"
    if name == "red" and full < COLOUR_PINK[0] and light > COLOUR_PINK[1]:
        return "pink"
    return name


def found(points: bytes) -> int:
    """points: red, green, blue, red … The colours there is enough of, as the sum of their BITS."""
    count = dict.fromkeys(NAMES, 0)
    total, tint = len(points) // 3, 0
    if not total:
        return 0
    for i in range(0, total * 3, 3):
        r, g, b = points[i], points[i + 1], points[i + 2]
        tint += max(r, g, b) - min(r, g, b)
        count[name_of(r, g, b)] += 1
    if tint / total < COLOUR_TINT:                  # a colour photo always has some, even of snow
        return BITS["mono"] | sum(BITS[name] for name in ("black", "white") if count[name] > total * COLOUR_MOSTLY)
    return sum(BITS[name] for name, n in count.items() if n >= total * (COLOUR_LEAST_PLAIN if name in PLAIN else COLOUR_LEAST))


def in_words(bits: int) -> list[str]:
    return [NAMES[name] for name, bit in BITS.items() if bits & bit]


def asked(word: str) -> int:
    """The colour someone writes, whole or the start of it: «blå», «farge:blå», «grøn». 0 when it is none."""
    word = re.sub(r"^(farge|colou?r):?", "", word.casefold()).strip().replace("-", " ")      # a space would start a new word in the search
    if len(word) < 2:
        return 0
    whole = [BITS[n] for n, name in NAMES.items() if word == name.replace("-", " ")] or [BITS[n] for n in BITS if word == n]     # in English too, always
    start = [BITS[n] for n, name in NAMES.items() if name.replace("-", " ").startswith(word)]
    return whole[0] if whole else start[0] if len(start) == 1 else 0


def word(text: str) -> int:
    """For one word in a search: the bit when it is «farge:blå», otherwise 0."""
    return asked(text) if re.match("(farge|colou?r):", text.casefold()) else 0


# ---- the small code Immich has for each picture (ThumbHash by Evan Wallace): a few waves for light and for two colour differences
@lru_cache(maxsize=64)
def _waves(nx: int, ny: int) -> list[list[float]]:
    """How much each wave counts in each point."""
    wide, high = COLOUR_CODE_POINTS
    terms = [(cx, cy) for cy in range(ny) for cx in range(0 if cy else 1, nx) if cx * ny < nx * (ny - cy)]
    return [[math.cos(math.pi / wide * (x + .5) * cx) * math.cos(math.pi / high * (y + .5) * cy) * 2
             for cx, cy in terms] for y in range(high) for x in range(wide)]


def points_of(code: bytes) -> bytes:
    """Red, green and blue in some points of the picture the code stands for."""
    a, b = int.from_bytes(code[:3], "little"), int.from_bytes(code[3:5], "little")
    # 0 lies between two of the steps, and is stored as one of them. Read as it stands, every grey picture has a tint.
    middle = lambda n: 0.0 if n in (31, 32) else n / 31.5 - 1
    light, one, two = (a & 63) / 63, middle(a >> 6 & 63), middle(a >> 12 & 63)
    see_through, lying = a >> 23, b >> 15
    most, least = 5 if see_through else 7, b & 7
    nx, ny = (max(3, most), max(3, least)) if lying else (max(3, least), max(3, most))
    halves = [h / 7.5 - 1 for byte in code[6 if see_through else 5:] for h in (byte & 15, byte >> 4)]
    in_light, in_colour = _waves(nx, ny), _waves(3, 3)
    n, m = len(in_light[0]), len(in_colour[0])
    if len(halves) < n + 2 * m:
        raise ValueError("too short")
    strong, first, second = (a >> 18 & 31) / 31, (b >> 3 & 63) / 63 * 1.25, (b >> 9 & 63) / 63 * 1.25
    ls, ps, qs = halves[:n], halves[n:n + m], halves[n + m:n + 2 * m]
    out = bytearray()
    for waves, slow in zip(in_light, in_colour):
        l = light + strong * sum(map(mul, ls, waves))
        p = one + first * sum(map(mul, ps, slow))
        q = two + second * sum(map(mul, qs, slow))
        blue = l - 2 / 3 * p
        red = (3 * l - blue + q) / 2
        out += bytes(round(255 * min(1.0, max(0.0, v))) for v in (red, red - q, blue))
    return bytes(out)


@lru_cache(maxsize=COLOURS_KEPT)
def of_code(text: str | None) -> int:
    """The colours of a picture in Immich. Small things of another colour are not in the code, so this is a good guess."""
    try:
        return found(points_of(base64.b64decode(text or "")))
    except (ValueError, IndexError):
        return 0
