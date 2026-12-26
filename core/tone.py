"""Picasa's fixes: light and colour as three lookup tables, one per channel. Qt-free.

The same tables are used for the small preview and for the full picture that is
saved, so what is seen is what is stored.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, replace

from core import config

Level = tuple[float, float, float]              # black point, white point, exponent; all on a 0..1 scale


@dataclass(frozen=True)
class Tone:
    brightness: int = 0                         # the sliders, -100..100
    contrast: int = 0
    gamma: int = 0
    fill: int = 0                               # 0..100
    highlights: int = 0                         # 0..100
    shadows: int = 0                            # 0..100
    warmth: int = 0
    grey: tuple[float, float, float] | None = None      # how much of each channel, so that something grey becomes grey
    straighten: int = 0                         # drawn by ui.render, like `look`
    look: str = ""                              # one of ui.effects.EFFECTS
    strength: int = 100                         # of the look
    tint: str = ""                              # its colour, as "#rrggbb", when it is not the usual one
    spot: tuple[float, float] = (0.5, 0.5)      # what it is about, as parts of the picture
    auto: str = ""                              # "", "lucky", "contrast" or "colour"; `levels` is what it found
    levels: tuple[Level, Level, Level] | None = None

    def tables(self) -> tuple[bytes, bytes, bytes]:
        power = 2 ** (-self.gamma / 100)        # +100 is gamma 2: brighter shadows, same black and white
        slope = 1 + self.contrast / 100 * (config.CONTRAST_UP if self.contrast > 0 else config.CONTRAST_DOWN)
        lift = self.brightness / 100 * config.BRIGHTNESS

        fill = self.fill / 100 * config.FILL
        black, white = self.shadows / 100 * config.SHADOWS, 1 - self.highlights / 100 * config.HIGHLIGHTS
        warm = self.warmth / 100 * config.WARMTH

        def value(v: int, level: Level, gain: float, cast: float) -> int:
            low, high, bend = level
            x = min(1.0, max(0.0, (v / 255 * cast - low) / (high - low))) ** bend
            x **= 1 - fill * (1 - x)            # strongest in the shadows, nothing at white
            x = min(1.0, max(0.0, (x - black) / (white - black)) * gain)
            x = (x ** power - 0.5) * slope + 0.5 + lift
            return round(255 * min(1.0, max(0.0, x)))
        return tuple(bytes(value(v, level, gain, cast) for v in range(256)) for level, gain, cast in
                     zip(self.levels or ((0.0, 1.0, 1.0),) * 3, (1 + warm, 1.0, 1 - warm), self.grey or (1.0, 1.0, 1.0)))

    def with_grey(self, red: float, green: float, blue: float) -> Tone:
        """What has this colour in the picture (0 to 255) is to be grey, and as light as it was. What was done to the colours before is dropped."""
        light = 0.299 * red + 0.587 * green + 0.114 * blue
        least, most = config.GREY_GAIN
        gains = tuple(round(min(most, max(least, light / max(1.0, c))), 4) for c in (red, green, blue))
        kept = self.auto if self.auto == "contrast" else ""
        return replace(self, grey=None if gains == (1.0, 1.0, 1.0) else gains, warmth=0, auto=kept, levels=self.levels if kept else None)

    def with_auto(self, kind: str, rgbx: bytes) -> Tone:
        """Those that look at each colour by itself take away the cast too, so it is not done twice."""
        return replace(self, auto=kind, levels=find_levels(kind, rgbx) if kind else None, grey=None if kind in ("lucky", "colour") else self.grey)


SLIDERS = ("brightness", "contrast", "gamma", "fill", "highlights", "shadows", "warmth")


def as_setup(t: Tone) -> dict:
    """What can be used on other pictures too, for the settings. Not what belongs to this one: how it is levelled, and its grey."""
    kept = {k: getattr(t, k) for k in (*SLIDERS, "look", "strength", "tint", "auto")}
    return {k: v for k, v in kept.items() if v != getattr(Tone(), k)}


def from_setup(given: object, looks) -> Tone | None:
    """None: not a set-up. The file may have been changed by hand, or come from a newer version."""
    if not isinstance(given, dict):
        return None
    found = {}
    for k in (*SLIDERS, "strength"):
        v = given.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            found[k] = min(100, max(0 if k in ("fill", "highlights", "shadows", "strength") else -100, v))
    if given.get("look") in tuple(looks):
        found["look"] = given["look"]
    if isinstance(tint := given.get("tint"), str) and re.fullmatch("#[0-9a-fA-F]{6}", tint):
        found["tint"] = tint
    if given.get("auto") in ("lucky", "contrast", "colour"):
        found["auto"] = given["auto"]
    return Tone(**found) if Tone(**found) != Tone() else None


def apply(rgbx: bytes, tables: tuple[bytes, bytes, bytes]) -> bytes:
    """rgbx: four bytes per pixel; the fourth is left alone."""
    out = bytearray(rgbx)
    for channel, table in enumerate(tables):
        out[channel::4] = rgbx[channel::4].translate(table)
    return bytes(out)


def find_levels(kind: str, rgbx: bytes) -> tuple[Level, Level, Level]:
    """"contrast" uses the whole range from black to white. "colour" only takes away a colour cast.
    "lucky" does both, gently, and lifts or lowers the middle tones. Limits keep night photos dark."""
    ranges, counts = [], [Counter(rgbx[c::4]) for c in range(3)]
    total = sum(counts, Counter())
    common = _ends(total)
    if kind == "contrast":
        return ((min(common[0], config.ENHANCE_BLACK), max(common[1], config.ENHANCE_WHITE), 1.0),) * 3
    if kind == "colour":
        return tuple(((own[0] - common[0]) * config.AUTO_COLOUR, 1 + (own[1] - common[1]) * config.AUTO_COLOUR, 1.0)
                     for own in map(_ends, counts))
    for count in counts:
        own = _ends(count)
        mix = [c + (o - c) * config.ENHANCE_COLOUR for c, o in zip(common, own)]
        ranges.append((min(mix[0], config.ENHANCE_BLACK), max(mix[1], config.ENHANCE_WHITE)))
    low, high = min(common[0], config.ENHANCE_BLACK), max(common[1], config.ENHANCE_WHITE)
    middle = min(0.95, max(0.05, (_percentile(total, 0.5) - low) / (high - low)))
    least, most = config.ENHANCE_BEND
    bend = min(most, max(least, math.log(config.ENHANCE_MIDDLE) / math.log(middle)))
    return tuple((lo, hi, bend) for lo, hi in ranges)


def _ends(count: Counter) -> tuple[float, float]:
    return _percentile(count, config.ENHANCE_CLIP), _percentile(count, 1 - config.ENHANCE_CLIP)


def _percentile(count: Counter, part: float) -> float:
    left = part * count.total()
    for v in range(256):
        left -= count[v]
        if left <= 0:
            return v / 255
    return 1.0
