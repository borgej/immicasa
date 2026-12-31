"""Old paper photos on the scanner glass: find them, straighten them, cut them out. Qt-free but for QImage.

The glass is one even colour and the photos are not. The scan is shrunk, every pixel that differs from
the colour of the borders is marked, the marks are cleaned and grouped into connected pieces, and the
smallest rectangle around each big piece is the photo. The tilt of that rectangle is what to turn by,
and how much of the rectangle the photo fills says whether it is a photo or just clutter.
"""

from __future__ import annotations

import math
from pathlib import Path
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from core import config, labels, tone, transfer
from core.language import tr

Point = tuple[float, float]


def bbox(corners) -> tuple[int, int, int, int]:
    """The smallest whole-pixel rectangle around `corners`, as x0, y0, x1, y1."""
    xs = [float(c[0]) for c in corners]
    ys = [float(c[1]) for c in corners]
    return math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))


class Find:
    """One photo on the glass. `corners` are in the image's own coordinates in one round order; `angle`
    is the tilt of its near-horizontal edge in degrees, positive when that edge goes down to the right.
    `share` and `fill` say how big it is and how rectangular; `upright` is the suggestion for which way
    up it lies, and None means the app is not sure; `sure` means it can be trusted without a look."""

    __slots__ = ("corners", "angle", "share", "fill", "upright", "sure")

    def __init__(self, corners: list[Point], angle: float, share: float, fill: float,
                 upright: bool | None, sure: bool):
        self.corners, self.angle = corners, angle
        self.share, self.fill = share, fill
        self.upright, self.sure = upright, sure

    @property
    def box(self) -> tuple[int, int, int, int]:
        return bbox(self.corners)


def find(image: QImage) -> list[Find]:
    """Every photo that can be seen on the scanned sheet, the biggest first."""
    small, factor = _small(image)
    if small.isNull():
        return []
    w, h = small.width(), small.height()
    rows, buf, stride = _marks(small)
    rows = _tidy(rows, w)
    finds = []
    for count, spans in _regions(rows):
        if count < config.SCAN_MIN_SHARE * w * h:
            continue
        rect = _tight_rect(_hull(spans))
        if rect is None:
            continue
        angle, corners, area = rect
        share = area / (w * h)
        if share < config.SCAN_MIN_SHARE:
            continue
        fill = count / area
        if fill < config.SCAN_FILL:
            continue
        x0, y0, x1, y1 = bbox(corners)
        touching = (x0 <= config.SCAN_TOUCH or y0 <= config.SCAN_TOUCH
                    or x1 >= w - config.SCAN_TOUCH or y1 >= h - config.SCAN_TOUCH)
        finds.append(Find([(x / factor, y / factor) for x, y in _ordered(corners)],
                          angle, share, fill, _upright(buf, stride, spans, touching), not touching))
    finds.sort(key=lambda one: one.share, reverse=True)
    return finds


def cut(image: QImage, corners, angle: float, turn: int = 0,
        mirror: tuple[bool, bool] = (False, False), straighten: bool = True) -> QImage | None:
    """The photo inside `corners`, straightened, turned and mirrored. The original is not changed."""
    x0, y0, x1, y1 = bbox(corners)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(image.width(), x1), min(image.height(), y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    piece = image.copy(x0, y0, x1 - x0, y1 - y0)
    twist = -angle if straighten else 0.0
    if twist:
        w, h = piece.width(), piece.height()
        spot = QTransform()
        spot.translate(w / 2, h / 2)
        spot.rotate(twist)
        spot.translate(-w / 2, -h / 2)
        moved = [spot.map(QPointF(x - x0, y - y0)) for x, y in corners]
        left = math.floor(min(p.x() for p in moved))
        upper = math.floor(min(p.y() for p in moved))
        right = math.ceil(max(p.x() for p in moved))
        below = math.ceil(max(p.y() for p in moved))
        canvas = QImage(right - left, below - upper, piece.format())
        canvas.fill(QColor(0, 0, 0))
        painter = QPainter(canvas)
        world = QTransform()
        world.translate(-left, -upper)
        world.translate(w / 2, h / 2)
        world.rotate(twist)
        world.translate(-w / 2, -h / 2)
        painter.setTransform(world, True)
        painter.drawImage(0, 0, piece)
        painter.end()
        piece = canvas
    for _ in range(turn % 4):
        piece = piece.transformed(QTransform().rotate(90.0), Qt.TransformationMode.FastTransformation)
    sideways, upside = mirror
    if sideways or upside:
        out = QImage(piece.size(), piece.format())
        out.fill(QColor(0, 0, 0))
        painter = QPainter(out)
        painter.translate(piece.width() if sideways else 0, piece.height() if upside else 0)
        painter.scale(-1 if sideways else 1, -1 if upside else 1)
        painter.drawImage(0, 0, piece)
        painter.end()
        piece = out
    return piece


class Frame:
    """One photo to cut out: `corners` in the scan's own coordinates in one round order, `angle` the tilt of
    its near-horizontal edge the way `Find.angle` is, `turn` quarter turns clockwise, `mirror` (sideways,
    upside). The user drags, turns and mirrors it; `sure` means it was found without a second look."""

    __slots__ = ("corners", "angle", "turn", "mirror", "sure")

    def __init__(self, corners, angle: float = 0.0, turn: int = 0,
                 mirror: tuple[bool, bool] = (False, False), sure: bool = True):
        self.corners = list(corners)
        self.angle, self.turn, self.mirror, self.sure = angle, turn % 4, mirror, sure

    @property
    def center(self) -> tuple[float, float]:
        return (sum(x for x, _ in self.corners) / len(self.corners), sum(y for _, y in self.corners) / len(self.corners))


def tilt(corners) -> float:
    """The tilt of the near-horizontal edge of these corners, folded the way `Find.angle` is."""
    (x0, y0), (x1, y1) = corners[0], corners[1]
    return _tilt(math.degrees(math.atan2(y1 - y0, x1 - x0)))


def grown(corners, amount: float) -> list[Point]:
    """The corners pushed `amount` pixels away from the centre of the frame, or towards it when amount is negative."""
    cx = sum(x for x, _ in corners) / len(corners)
    cy = sum(y for _, y in corners) / len(corners)
    out = []
    for x, y in corners:
        dx, dy = x - cx, y - cy
        length = math.hypot(dx, dy)
        out.append((x, y) if length < 1e-9 else (x + amount * dx / length, y + amount * dy / length))
    return out


def share_grown(corners, share: float) -> list[Point]:
    """Pushed out by `share` of the short side of the frame, so that the white frame around a photo comes along."""
    sides = [math.dist(corners[i], corners[(i + 1) % len(corners)]) for i in range(len(corners))]
    return grown(corners, share * min(sides)) if sides else list(corners)


def revive(piece: QImage) -> QImage:
    """Faded colours brought back, with the same auto-levels the editor uses. The piece itself is not changed."""
    sample = piece.scaled(config.SAMPLE * 2, config.SAMPLE * 2, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.FastTransformation)
    sample = sample.convertToFormat(QImage.Format.Format_RGBX8888)
    tables = tone.Tone().with_auto("lucky", bytes(sample.constBits())).tables()
    out = piece.convertToFormat(QImage.Format.Format_RGBX8888)
    data, strip = out.bits(), out.bytesPerLine() * max(1, config.PIXELS_AT_ONCE // max(1, out.width()))
    for start in range(0, len(data), strip):
        data[start:start + strip] = tone.apply(bytes(data[start:start + strip]), tables)
    return out


def save_all(image: QImage, frames: list[Frame], folder: Path, prefix: str,
             moment: str | None = None, revive_colors: bool = False, frame_share: float = 0.0) -> tuple[int, list[str]]:
    """Cut each frame out and save it as its own JPEG; the scan itself is untouched. `prefix` begins every file
    name, and `moment` ("YYYY-MM-DDTHH:MM:SS", the way the rest of the app writes times) is written as the date
    in an XMP file beside each picture.
    `frame_share` pushes every frame out by that part of its short side, for the white frame around a photo.
    Returns (how many were saved, what went wrong)."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return 0, [tr("Mappen kunne ikke opprettes: {why}", why=exc)]
    stem = transfer.safe_name(prefix)
    if stem and not stem.endswith((" ", "-", "_")):
        stem += " "
    saved, errors = 0, []
    for n, frame in enumerate(frames, 1):
        try:
            corners = share_grown(frame.corners, frame_share) if frame_share > 0 else frame.corners
            piece = cut(image, corners, frame.angle, frame.turn, frame.mirror)
            if piece is None:
                errors.append(tr("Bilde {n} er for lite til å klippe ut.", n=n))
                continue
            if revive_colors:
                piece = revive(piece)
            path = transfer.free_path(folder, f"{stem}{n:02d}.jpg")
            if not piece.save(str(path), "JPG", config.COPY_QUALITY):
                errors.append(tr("Bilde {n} kunne ikke lagres.", n=n))
                continue
            if moment:
                path.with_suffix(".xmp").write_bytes(labels.sidecar([], moment=moment))
            saved += 1
        except OSError as exc:
            errors.append(tr("Bilde {n} kunne ikke lagres: {why}", n=n, why=exc))
    return saved, errors


def _small(image: QImage) -> tuple[QImage, float]:
    """The image shrunk for examining, and the factor that takes back from it."""
    if max(image.width(), image.height()) <= config.SCAN_SIDE:
        return image, 1.0
    small = image.scaled(config.SCAN_SIDE, config.SCAN_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.FastTransformation)
    return small, small.width() / image.width()


def _marks(small: QImage):
    """One bit per pixel that differs from the glass, and the pixels themselves."""
    img = small.convertToFormat(QImage.Format.Format_RGB888)
    w, h = img.width(), img.height()
    buf = bytes(img.constBits())
    stride = img.bytesPerLine()
    limit = config.SCAN_DIFF * config.SCAN_DIFF
    glass = _glass(buf, stride, w, h)
    rows = []
    for y in range(h):
        row, at = 0, y * stride
        for x in range(w):
            dr = buf[at] - glass[0]
            dg = buf[at + 1] - glass[1]
            db = buf[at + 2] - glass[2]
            if dr * dr + dg * dg + db * db > limit:
                row |= 1 << x
            at += 3
        rows.append(row)
    return rows, buf, stride


def _glass(buf: bytes, stride: int, w: int, h: int) -> tuple[int, int, int]:
    """The colour of the glass: the middle of the colour of the borders."""
    band = max(3, min(w, h) // 30)
    step = max(1, (2 * (w + h)) // 1200)
    samples: list[list[int]] = [[], [], []]

    def take(x: int, y: int) -> None:
        at = y * stride + 3 * x
        for c in range(3):
            samples[c].append(buf[at + c])

    for x in range(0, w, step):
        for y in range(band):
            take(x, y)
            take(x, h - 1 - y)
    for y in range(0, h, step):
        for x in range(band):
            take(x, y)
            take(w - 1 - x, y)
    return tuple(sorted(s)[len(s) // 2] for s in samples)      # type: ignore[return-value]


def _tidy(rows: list[int], w: int) -> list[int]:
    """Away with the specks, into with the pinholes: one opening and one closing."""
    full = (1 << w) - 1

    def grow(lines: list[int]) -> list[int]:
        sides = [((r << 1) & full) | r | (r >> 1) for r in lines]
        out = []
        for y, r in enumerate(sides):
            if y:
                r |= sides[y - 1]
            if y + 1 < len(sides):
                r |= sides[y + 1]
            out.append(r)
        return out

    def shrink(lines: list[int]) -> list[int]:
        sides = [((r << 1) & full) & r & (r >> 1) for r in lines]
        out = []
        for y, r in enumerate(sides):
            if y:
                r &= sides[y - 1]
            if y + 1 < len(sides):
                r &= sides[y + 1]
            out.append(r)
        return out

    return shrink(grow(shrink(rows)))


def _regions(rows: list[int]) -> list[tuple[int, list[tuple[int, int, int]]]]:
    """The connected marks: (how many pixels, [(row, first, last), …]), the biggest first."""
    runs: list[tuple[int, int, int]] = []
    for y, row in enumerate(rows):
        while row:
            low = row & -row
            x = low.bit_length() - 1
            tail = row >> x
            length = ((~tail) & (tail + 1)).bit_length() - 1      # the ones at the bottom
            runs.append((y, x, x + length - 1))
            row &= ~(((1 << length) - 1) << x)
    by_row: dict[int, list[int]] = {}
    for i, (y, _first, _last) in enumerate(runs):
        by_row.setdefault(y, []).append(i)
    parent = list(range(len(runs)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    years = sorted(by_row)
    for above, below in zip(years, years[1:]):
        if below != above + 1:
            continue
        a_list, b_list = by_row[above], by_row[below]
        i = j = 0
        while i < len(a_list) and j < len(b_list):
            a0, a1 = runs[a_list[i]][1], runs[a_list[i]][2]
            b0, b1 = runs[b_list[j]][1], runs[b_list[j]][2]
            if a1 < b0:
                i += 1
            elif b1 < a0:
                j += 1
            else:
                ra, rb = root(a_list[i]), root(b_list[j])
                if ra != rb:
                    parent[rb] = ra
                if a1 <= b1:
                    i += 1
                if b1 <= a1:
                    j += 1
    groups: dict[int, list[tuple[int, int, int]]] = {}
    for i, run in enumerate(runs):
        groups.setdefault(root(i), []).append(run)
    out = [(sum(last - first + 1 for _y, first, last in spans), spans) for spans in groups.values()]
    out.sort(key=lambda item: item[0], reverse=True)
    return out


def _hull(spans: list[tuple[int, int, int]]) -> list[tuple[int, int]]:
    """The convex hull of the marks, from the ends of every row of them."""
    points = set()
    for y, first, last in spans:
        points.add((first, y))
        points.add((last + 1, y + 1))
    pts = sorted(points)
    if len(pts) < 3:
        return pts

    def turn(o, a, b) -> int:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) > 1 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) > 1 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _tight_rect(hull: list[tuple[int, int]]) -> tuple[float, list[Point], float] | None:
    """The smallest rectangle around the hull: (tilt, the four corners, area). None: no rectangle."""
    n = len(hull)
    if n < 3:
        return None
    best: tuple[float, list[Point], float] | None = None
    for i in range(n):
        x0, y0 = hull[i]
        x1, y1 = hull[(i + 1) % n]
        ex, ey = x1 - x0, y1 - y0
        length = math.hypot(ex, ey)
        if length < 1e-9:
            continue
        ux, uy = ex / length, ey / length
        vx, vy = -uy, ux
        t_lo = t_hi = p_lo = p_hi = None
        for x, y in hull:
            t = x * ux + y * uy
            p = x * vx + y * vy
            t_lo = t if t_lo is None or t < t_lo else t_lo
            t_hi = t if t_hi is None or t > t_hi else t_hi
            p_lo = p if p_lo is None or p < p_lo else p_lo
            p_hi = p if p_hi is None or p > p_hi else p_hi
        area = (t_hi - t_lo) * (p_hi - p_lo)
        if best is None or area < best[0]:
            corners = [(t * ux + p * vx, t * uy + p * vy)
                       for t, p in ((t_lo, p_lo), (t_hi, p_lo), (t_hi, p_hi), (t_lo, p_hi))]
            best = (area, corners, _tilt(math.degrees(math.atan2(uy, ux))))
    return None if best is None else (best[2], best[1], best[0])


def _tilt(angle: float) -> float:
    """The tilt of an edge as a turn: -45 to 45 degrees, positive when it goes down to the right."""
    a = angle % 90.0
    return a - 90.0 if a > 45.0 else a


def _ordered(corners: list[Point]) -> list[Point]:
    """The four corners in one round order, so that drawing them makes one simple shape."""
    cx = sum(x for x, _ in corners) / 4
    cy = sum(y for _, y in corners) / 4
    return sorted(corners, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))


def _upright(buf: bytes, stride: int, spans: list[tuple[int, int, int]], touching: bool) -> bool | None:
    """Which way up the photo probably lies: the brighter third wins. None when it is a coin flip."""
    if touching:
        return None
    ys = [y for y, _first, _last in spans]
    top, bottom = min(ys), max(ys) + 1
    third = (bottom - top) // 3
    if third < 4:
        return None
    counts = [0, 0]
    sums = [0.0, 0.0]
    for y, first, last in spans:
        band = 0 if y < top + third else 1 if y >= bottom - third else -1
        if band < 0:
            continue
        at = y * stride + 3 * first
        for _x in range(first, last + 1):
            counts[band] += 1
            sums[band] += (buf[at] * 299 + buf[at + 1] * 587 + buf[at + 2] * 114) // 1000
            at += 3
    if not counts[0] or not counts[1]:
        return None
    diff = sums[0] / counts[0] - sums[1] / counts[1]
    if abs(diff) < config.SCAN_SKY:
        return None
    return diff > 0                                   # the top is the brighter: sky up