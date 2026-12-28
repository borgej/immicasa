"""Reads what is written in pictures. Qt-free, and only used in a process of its own, as core/recognise.py.

The models are PP-OCRv6. One finds where there is writing, and the other reads a line of it at a time.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnxruntime

from core.config import READ_BATCH, READ_BOX, READ_GROW, READ_HIGH, READ_LEAST, READ_LINES, READ_SURE, READ_WIDEST

MEAN, SPREAD = np.array([.485, .456, .406], np.float32), np.array([.229, .224, .225], np.float32)


def letters(path: Path) -> list[str]:
    """Those the model knows, in its own order. The first is nothing, and the last a space."""
    found, on = [""], False
    for line in path.read_text(encoding="utf-8").split("\n"):
        if on and line.startswith("  - "):
            x = line[4:]
            found.append(x[1:-1].replace("''", "'") if x[0] == "'" else json.loads(x) if x[0] == '"' else x)
        elif on:
            break
        on = on or line.strip() == "character_dict:"
    return [*found, " "]


def islands(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Pieces that hang together. Each stretch along a row as (row, start, end) and the number of the piece it belongs to."""
    high, wide = mask.shape
    edge = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, starts = np.nonzero(edge == 1)
    ends = np.nonzero(edge == -1)[1]
    room = wide + 2
    first, last = rows * room + starts, rows * room + ends
    # those in the row below that touch it, also at a corner
    a = np.searchsorted(last, first + room, "left")
    b = np.searchsorted(first, last + room, "right")
    up = list(range(len(rows)))

    def top(i: int) -> int:
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    for i in np.nonzero(b > a)[0].tolist():
        for j in range(a[i], b[i]):
            x, y = top(i), top(j)
            if x != y:
                up[max(x, y)] = min(x, y)
    return rows, starts, ends, np.array([top(i) for i in range(len(up))], np.int64)


def around(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
    """The smallest rectangle around them, at any angle: (middle, along, length, height). along is the way the line is written."""
    hull = _hull(points)
    sides = np.diff(np.vstack([hull, hull[:1]]), axis=0)
    sides = sides[np.hypot(*sides.T) > 0]
    if not len(sides):
        return points[0].astype(float), np.array([1.0, 0.0]), 1.0, 1.0
    along = sides / np.hypot(*sides.T)[:, None]
    across = np.stack([-along[:, 1], along[:, 0]], 1)
    x, y = hull @ along.T, hull @ across.T
    n = int(np.argmin(np.ptp(x, 0) * np.ptp(y, 0)))
    middle = (x[:, n].min() + x[:, n].max()) / 2 * along[n] + (y[:, n].min() + y[:, n].max()) / 2 * across[n]
    way, long, high = along[n], float(np.ptp(x[:, n])), float(np.ptp(y[:, n]))
    if abs(way[0]) < abs(way[1]):               # the side that lies most
        way, long, high = np.array([-way[1], way[0]]), high, long
    return middle, way if way[0] > 0 else -way, long, high


def _hull(points: np.ndarray) -> np.ndarray:
    p = np.unique(points, axis=0).tolist()
    if len(p) < 3:
        return np.array(p, float)

    def half(some):
        out: list = []
        for q in some:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (q[1] - out[-2][1]) <= (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0]):
                out.pop()
            out.append(q)
        return out[:-1]
    return np.array(half(p) + half(p[::-1]), float)


def cut(image: np.ndarray, middle, way, long: float, high: float) -> np.ndarray:
    """The line, lying down and READ_HIGH high."""
    across = np.array([-way[1], way[0]])
    if high >= long * 1.5:                      # written up or down the picture
        way, across, long, high = -across, way, high, long
    wide = int(np.clip(round(READ_HIGH * long / max(high, 1)), 8, READ_WIDEST))
    fine = max(1, round(high / READ_HIGH))      # large letters: several points become one
    u = ((np.arange(wide * fine) + .5) / (wide * fine) - .5) * long
    v = ((np.arange(READ_HIGH * fine) + .5) / (READ_HIGH * fine) - .5) * high
    at = middle + u[None, :, None] * way + v[:, None, None] * across
    x, y = np.clip(at[..., 0], 0, image.shape[1] - 1.001), np.clip(at[..., 1], 0, image.shape[0] - 1.001)
    i, j = x.astype(np.int32), y.astype(np.int32)
    fx, fy = (x - i)[..., None].astype(np.float32), (y - j)[..., None].astype(np.float32)
    out = (image[j, i] * (1 - fx) + image[j, i + 1] * fx) * (1 - fy) + (image[j + 1, i] * (1 - fx) + image[j + 1, i + 1] * fx) * fy
    return out.reshape(READ_HIGH, fine, wide, fine, 3).mean((1, 3)) if fine > 1 else out


class Reader:
    def __init__(self, folder: Path, threads: int):
        self.folder, self.how = folder, onnxruntime.SessionOptions()
        self.how.intra_op_num_threads, self.how.inter_op_num_threads = threads, 1
        self.how.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.how.log_severity_level = 3
        self._finds = self._reads = self._letters = None

    def _model(self, name: str):
        return onnxruntime.InferenceSession(str(self.folder / name), self.how, providers=["CPUExecutionProvider"])

    def ready(self) -> bool:
        self._finds = self._finds or self._model("detection.onnx")
        self._reads = self._reads or self._model("recognition.onnx")
        self._letters = self._letters or letters(self.folder / "letters.yml")
        return True

    def read(self, pixels: bytes, wide: int, high: int) -> list[tuple[str, float, list[float]]]:
        """pixels: red, green and blue. Each line as (words, how sure, corners in fractions of the picture), from the top."""
        self.ready()
        image = np.frombuffer(pixels, np.uint8).reshape(high, wide, 3)[:, :, ::-1].astype(np.float32)       # they have learnt blue, green, red
        places = self._places(image)
        found = []
        order = sorted(range(len(places)), key=lambda n: places[n][2] / places[n][3])
        for n in range(0, len(order), READ_BATCH):
            some = [places[i] for i in order[n:n + READ_BATCH]]
            cuts = [cut(image, *p) for p in some]
            read = self._lines(cuts)
            if up := [n for n, p in enumerate(some) if p[3] >= p[2] * 1.5]:         # up or down the picture: that is not to be seen beforehand
                for n, other in zip(up, self._lines([cuts[n][::-1, ::-1] for n in up])):
                    read[n] = max(read[n], other, key=lambda r: r[1])
            for place, (words, sure) in zip(some, read):
                if words.strip() and sure >= READ_LEAST:
                    middle, way, long, tall = place
                    a, b = way * long / 2, np.array([-way[1], way[0]]) * tall / 2
                    corners = np.array([middle - a - b, middle + a - b, middle + a + b, middle - a + b]) / (wide, high)
                    found.append((words.strip(), round(sure, 3), [round(float(x), 4) for x in corners.ravel()]))
        return sorted(found, key=lambda f: (round(f[2][1] * 50), f[2][0]))

    def _places(self, image: np.ndarray) -> list[tuple]:
        high, wide = image.shape[:2]
        full = np.zeros((-(-high // 32) * 32, -(-wide // 32) * 32, 3), np.float32)
        full[:high, :wide] = image
        given = ((full / 255 - MEAN) / SPREAD).transpose(2, 0, 1)[None]
        chance = self._finds.run(None, {self._finds.get_inputs()[0].name: given})[0][0, 0][:high, :wide]
        rows, starts, ends, piece = islands(chance > READ_SURE)
        if not len(rows):
            return []
        summed = np.cumsum(np.pad(chance, ((0, 0), (1, 0))), axis=1)
        inside = summed[rows, ends] - summed[rows, starts]
        names, which = np.unique(piece, return_inverse=True)
        many = np.bincount(which, ends - starts)
        sure = np.bincount(which, inside) / many
        out = []
        for n in np.argsort(-many)[:READ_LINES].tolist():
            if many[n] < 12 or sure[n] < READ_BOX:
                continue
            mine = which == n
            r, s, e = rows[mine], starts[mine], ends[mine]
            points = np.concatenate([np.stack([s, r], 1), np.stack([e, r], 1), np.stack([s, r + 1], 1), np.stack([e, r + 1], 1)])
            middle, way, long, tall = around(points)
            if min(long, tall) < 3:
                continue
            grow = long * tall * READ_GROW / (long + tall)          # on both sides together
            out.append((middle, way, long + grow, tall + grow))
        return out

    def _lines(self, cuts: list[np.ndarray]) -> list[tuple[str, float]]:
        given = np.zeros((len(cuts), 3, READ_HIGH, max(max(c.shape[1] for c in cuts), READ_HIGH)), np.float32)
        for n, c in enumerate(cuts):
            given[n, :, :, :c.shape[1]] = (c / 127.5 - 1).transpose(2, 0, 1)
        out = []
        for steps in self._reads.run(None, {self._reads.get_inputs()[0].name: given})[0]:
            best = steps.argmax(1)
            keep = (best != 0) & np.concatenate([[True], best[1:] != best[:-1]])
            out.append(("".join(self._letters[i] for i in best[keep]), float(steps.max(1)[keep].mean()) if keep.any() else 0.0))
        return out


def serve(pipe, folder: str, _libraries: str, threads: int) -> None:
    from core.engine import answer
    reader = Reader(Path(folder), threads)
    answer(pipe, {"ready": reader.ready, "read": reader.read})
