"""Non-destructive edits as Immich stores them: crop on the original, then
quarter turns and mirroring in list order.

Any mix of turns and mirrors equals "turn clockwise, then maybe mirror
left-right", so that is all the state there is. Rectangles are fractions 0..1.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

Rect = tuple[float, float, float, float]        # left, top, right, bottom
FULL: Rect = (0.0, 0.0, 1.0, 1.0)


@dataclass(frozen=True)
class Mend:
    """Something put right in a round place on the original picture. All are fractions; r of the longest side."""
    kind: str                                   # "spot" or "eye"
    x: float
    y: float
    r: float
    from_x: float = 0.0                         # where a spot is covered from
    from_y: float = 0.0


@dataclass(frozen=True)
class Text:
    """Written on the picture. The middle of it is a place on the original picture, and the size is a part of its longest side."""
    words: str
    x: float
    y: float
    size: float
    font: str
    colour: str = "#ffffff"
    style: str = "shadow"                       # "plain", "shadow", "outline" or "box"
    bold: bool = False
    strength: int = 100                         # less than 100 lets the picture through, as in a watermark


@dataclass(frozen=True)
class Stroke:
    """Drawn on the picture. The points are places on the original one, and the width is a part of its longest side."""
    kind: str                                   # "pen", "marker", "line", "arrow", "box" or "ring"
    points: tuple[tuple[float, float], ...]     # the way of the pen, both ends of a line, or the four corners of a shape
    width: float
    colour: str


@dataclass(frozen=True)
class Sheet:
    """Something larger that the picture lies on, so that it gets another shape without losing anything."""
    shape: float                                # width / height
    paper: str = "#ffffff"                      # a colour, or "blur": the picture itself behind


@dataclass(frozen=True)
class Edits:
    crop: Rect = FULL                           # of the original picture
    angle: int = 0
    mirrored: bool = False
    mends: tuple[Mend, ...] = ()                # Immich cannot keep these, so they are saved as a new picture
    texts: tuple[Text, ...] = ()                # nor these. Drawn last, and always upright
    strokes: tuple[Stroke, ...] = ()            # nor these. Under the text, and turned with the picture
    sheet: Sheet | None = None                  # nor this. Put around the picture as it is seen at last

    def turned(self, degrees: int) -> Edits:
        d = -degrees if self.mirrored else degrees
        return replace(self, angle=(self.angle + d) % 360)

    def flipped(self, axis: str) -> Edits:
        extra = 180 if axis == "vertical" else 0
        return replace(self, angle=(self.angle + extra) % 360, mirrored=not self.mirrored)

    def _show(self, x: float, y: float) -> tuple[float, float]:
        for _ in range(self.angle // 90):
            x, y = 1 - y, x
        return (1 - x, y) if self.mirrored else (x, y)

    def _unshow(self, x: float, y: float) -> tuple[float, float]:
        if self.mirrored:
            x = 1 - x
        for _ in range(self.angle // 90):
            x, y = y, 1 - x
        return x, y

    @staticmethod
    def _box(p: tuple[float, float], q: tuple[float, float]) -> Rect:
        return min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])

    def shown_crop(self) -> Rect:
        """The crop as seen on the turned, uncropped picture."""
        a, b, c, d = self.crop
        return self._box(self._show(a, b), self._show(c, d))

    def with_shown_crop(self, r: Rect) -> Edits:
        return replace(self, crop=self._box(self._unshow(r[0], r[1]), self._unshow(r[2], r[3])))

    def behind(self, x: float, y: float) -> tuple[float, float]:
        """The place in the original of one in the cropped and turned picture."""
        x, y = self._unshow(x, y)
        left, top, right, bottom = self.crop
        return left + x * (right - left), top + y * (bottom - top)

    def ahead(self, x: float, y: float) -> tuple[float, float]:
        """The opposite of `behind`. Outside 0..1 when it was cropped away."""
        left, top, right, bottom = self.crop
        return self._show((x - left) / (right - left), (y - top) / (bottom - top))

    def to_api(self, width: int, height: int) -> list[dict]:
        out: list[dict] = []
        x, y = round(self.crop[0] * width), round(self.crop[1] * height)
        w = max(1, min(width, round(self.crop[2] * width)) - x)
        h = max(1, min(height, round(self.crop[3] * height)) - y)
        if self.crop != FULL and (x, y, w, h) != (0, 0, width, height):
            out.append({"action": "crop", "parameters": {"x": x, "y": y, "width": w, "height": h}})
        if self.angle:
            out.append({"action": "rotate", "parameters": {"angle": self.angle}})
        if self.mirrored:
            out.append({"action": "mirror", "parameters": {"axis": "horizontal"}})
        return out

    @staticmethod
    def from_api(items: list[dict], width: int, height: int) -> Edits:
        e = Edits()
        for item in items:
            p = item["parameters"]
            if item["action"] == "crop":
                crop = (p["x"] / width, p["y"] / height, (p["x"] + p["width"]) / width,
                        (p["y"] + p["height"]) / height)
                e = replace(e, crop=crop)
            elif item["action"] == "rotate":
                e = e.turned(p["angle"])
            else:
                e = e.flipped(p["axis"])
        return e


def original_size(asset: dict) -> tuple[int, int]:
    """Size of the unedited picture the right way up (EXIF stores it unrotated)."""
    x = asset.get("exifInfo") or {}
    w, h = x.get("exifImageWidth") or asset.get("width") or 0, x.get("exifImageHeight") or asset.get("height") or 0
    return (h, w) if str(x.get("orientation")) in ("5", "6", "7", "8") else (w, h)
