"""Finds the faces in a picture and says how alike two of them are. Qt-free, and only used in a process of its own (see ui/faces.py):
numpy and onnxruntime are large, and the work must not slow down the windows.

The two models are InsightFace buffalo_l, the same as Immich uses. A face becomes 512 numbers, its print. The product of two
prints is 1 for the same picture, usually above 0.5 for the same person and near 0 for others.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime

SIDE = 640                                      # the finder looks at a square of this size
STRIDES = 8, 16, 32
ALIKE = 0.4                                     # frames that overlap more than this are the same face
# Where eyes, nose and the corners of the mouth should be in the square the second model wants
MARKS = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)
FACE = 112


@dataclass(frozen=True)
class Face:
    box: tuple[float, float, float, float]      # left, top, right, bottom, in fractions of the picture
    sure: float
    print: np.ndarray                           # 512 numbers, of length 1


class Recogniser:
    def __init__(self, folder: Path, threads: int):
        how = onnxruntime.SessionOptions()
        how.intra_op_num_threads, how.inter_op_num_threads = threads, 1
        how.add_session_config_entry("session.intra_op.allow_spinning", "0")    # waiting must not cost anything
        how.log_severity_level = 3
        self._find, self._read = (onnxruntime.InferenceSession(str(folder / name), how, providers=["CPUExecutionProvider"])
                                  for name in ("detection.onnx", "recognition.onnx"))

    def look(self, rgb: np.ndarray, least: float, small: int) -> list[Face]:
        """rgb: height x width x 3. least: how sure it must be. small: the fewest pixels across a face."""
        high, wide = rgb.shape[:2]
        found = [(box, sure, marks) for box, sure, marks in self._frames(rgb, least) if min(box[2] - box[0], box[3] - box[1]) >= small]
        prints = self._prints([_square(rgb, marks) for _b, _s, marks in found])
        size = np.array([wide, high, wide, high], np.float32)
        return [Face(tuple(float(v) for v in np.clip(box / size, 0, 1)), float(sure), p) for (box, sure, _m), p in zip(found, prints)]

    def read(self, rgb: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray | None:
        """The print of a face somebody has drawn a frame around. None when there is no face to be seen in it."""
        high, wide = rgb.shape[:2]
        x0, y0, x1, y1 = box[0] * wide, box[1] * high, box[2] * wide, box[3] * high
        room = 0.6 * max(x1 - x0, y1 - y0)      # the finder wants to see some of what is around it
        left, top = int(max(0, x0 - room)), int(max(0, y0 - room))
        part = rgb[top:int(min(high, y1 + room)), left:int(min(wide, x1 + room))]
        if min(part.shape[:2]) < 8:
            return None
        middle = np.array([(x0 + x1) / 2 - left, (y0 + y1) / 2 - top])
        near = [(np.hypot(*((b[:2] + b[2:]) / 2 - middle)), marks) for b, _s, marks in self._frames(part, 0.3)
                if b[0] <= middle[0] <= b[2] and b[1] <= middle[1] <= b[3]]
        return self._prints([_square(part, min(near, key=lambda n: n[0])[1])])[0] if near else None

    def _frames(self, rgb: np.ndarray, least: float) -> list[tuple[np.ndarray, float, np.ndarray]]:
        high, wide = rgb.shape[:2]
        scale = min(SIDE / high, SIDE / wide)
        small = _sized(rgb, max(1, round(wide * scale)), max(1, round(high * scale)))
        square = np.zeros((SIDE, SIDE, 3), np.float32)
        square[:small.shape[0], :small.shape[1]] = small
        out = self._find.run(None, {self._find.get_inputs()[0].name: ((square - 127.5) / 128).transpose(2, 0, 1)[None]})
        boxes, sures, marks = [], [], []
        for n, stride in enumerate(STRIDES):
            sure = out[n].reshape(-1)
            good = np.flatnonzero(sure >= least)
            across = SIDE // stride
            at = np.stack([(good // 2) % across, (good // 2) // across], 1) * stride        # two guesses for each point
            away, points = out[n + 3].reshape(-1, 4)[good] * stride, out[n + 6].reshape(-1, 5, 2)[good] * stride
            boxes.append(np.concatenate([at - away[:, :2], at + away[:, 2:]], 1))
            sures.append(sure[good])
            marks.append(points + at[:, None])
        boxes, sures, marks = np.concatenate(boxes) / scale, np.concatenate(sures), np.concatenate(marks) / scale
        return [(boxes[i], sures[i], marks[i]) for i in _best(boxes, sures)]

    def _prints(self, squares: list[np.ndarray]) -> list[np.ndarray]:
        out = []
        for square in squares:                  # one at a time: a picture of a school class would need a lot of memory
            v = self._read.run(None, {self._read.get_inputs()[0].name: ((square - 127.5) / 127.5).transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
            out.append((v / np.linalg.norm(v)).astype(np.float32))
        return out


def _best(boxes: np.ndarray, sures: np.ndarray) -> list[int]:
    """The surest of those that lie over each other."""
    order, kept = np.argsort(-sures), []
    areas = np.prod(np.maximum(0, boxes[:, 2:] - boxes[:, :2]), 1)
    while order.size:
        i, order = order[0], order[1:]
        kept.append(int(i))
        both = np.prod(np.maximum(0, np.minimum(boxes[i, 2:], boxes[order, 2:]) - np.maximum(boxes[i, :2], boxes[order, :2])), 1)
        order = order[both / np.maximum(1e-6, areas[i] + areas[order] - both) <= ALIKE]
    return kept


def _picked(rgb: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The colours at places between the pixels."""
    high, wide = rgb.shape[:2]
    inside = (x > -1) & (x < wide) & (y > -1) & (y < high)
    x, y = np.clip(x, 0, wide - 1), np.clip(y, 0, high - 1)
    x0, y0 = x.astype(np.int32), y.astype(np.int32)
    x1, y1, fx, fy = np.minimum(x0 + 1, wide - 1), np.minimum(y0 + 1, high - 1), (x - x0)[..., None], (y - y0)[..., None]
    top = rgb[y0, x0] * (1 - fx) + rgb[y0, x1] * fx
    low = rgb[y1, x0] * (1 - fx) + rgb[y1, x1] * fx
    return (top * (1 - fy) + low * fy) * inside[..., None]


def _halved(rgb: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[0] // 2 * 2, rgb.shape[1] // 2 * 2
    v = rgb[:h, :w].astype(np.float32)
    return (v[0::2, 0::2] + v[1::2, 0::2] + v[0::2, 1::2] + v[1::2, 1::2]) / 4


def _sized(rgb: np.ndarray, wide: int, high: int) -> np.ndarray:
    while rgb.shape[1] >= 2 * wide and rgb.shape[0] >= 2 * high:
        rgb = _halved(rgb)
    x, y = np.meshgrid((np.arange(wide) + .5) * rgb.shape[1] / wide - .5, (np.arange(high) + .5) * rgb.shape[0] / high - .5)
    return _picked(rgb, x.astype(np.float32), y.astype(np.float32))


def _square(rgb: np.ndarray, marks: np.ndarray) -> np.ndarray:
    """The face turned and sized so that eyes and mouth are where the model wants them."""
    marks = marks.astype(np.float32)
    # The turn, size and move that takes `MARKS` closest to `marks`: complex numbers do all of it at once
    a, b = MARKS[:, 0] + 1j * MARKS[:, 1], marks[:, 0] + 1j * marks[:, 1]
    turn = np.vdot(a - a.mean(), b - b.mean()) / np.vdot(a - a.mean(), a - a.mean())
    move = b.mean() - turn * a.mean()
    while abs(turn) >= 2 and min(rgb.shape[:2]) >= 4:       # a large face: halved first, or it would be grainy
        rgb, turn, move = _halved(rgb), turn / 2, move / 2 - (.25 + .25j)
    x, y = np.meshgrid(np.arange(FACE), np.arange(FACE))
    at = turn * (x + 1j * y) + move
    return _picked(rgb, at.real.astype(np.float32), at.imag.astype(np.float32))


# ---- who is like whom
def _rows(prints: bytes) -> np.ndarray:
    return np.frombuffer(prints, np.float32).reshape(-1, 512)


def nearest(some: bytes, known: bytes) -> tuple[list[int], list[float]]:
    """For each: the known one that is most like it, and how much. -1 when nobody is known."""
    a, b = _rows(some), _rows(known)
    if not len(b):
        return [-1] * len(a), [-1.0] * len(a)
    which, much = [], []
    for i in range(0, len(a), CHUNK):
        still_here()
        like = a[i:i + CHUNK] @ b.T
        best = like.argmax(1)
        which += best.tolist()
        much += like[np.arange(len(best)), best].tolist()
    return which, much


def groups(loose: bytes, fresh: int, same: float, least: int) -> list[list[int]]:
    """Those that belong together, where at least one has `least` that are alike, itself included.
    fresh: only so many, the first ones, are new. The rest have been through this before, and only matter if a new one is like them."""
    a = _rows(loose)
    near: dict[int, np.ndarray] = {}

    def look(rows: np.ndarray) -> None:
        for i in range(0, len(rows), CHUNK):
            still_here()
            part = rows[i:i + CHUNK]
            like = a[part] @ a.T >= same
            near.update((int(r), np.flatnonzero(line)) for r, line in zip(part, like))
    look(np.arange(min(fresh, len(a))))
    touched = np.unique(np.concatenate([*near.values(), np.empty(0, np.int64)])).astype(np.int64)
    look(np.array([t for t in touched.tolist() if t not in near], np.int64))
    out, taken = [], set()
    for start in sorted(near, key=lambda n: -len(near[n])):
        if start in taken or len(near[start]) < least:
            continue
        group, todo = {start}, [start]
        while todo:
            for n in near[todo.pop()].tolist():
                if n not in group and n not in taken:
                    group.add(n)
                    if len(near.get(n, ())) >= least:       # one at the edge does not bring its own friends
                        todo.append(n)
        taken |= group
        out.append(sorted(group))
    return out


CHUNK = 512                                     # at 50 000 faces: 100 MB at a time
still_here = lambda: None                       # said between the parts of a long answer


# ---- the process
def serve(pipe, folder: str, libraries: str, threads: int) -> None:
    """Answers questions until the app is gone. (name, arguments) in, (True, answer) or (False, why) out."""
    recogniser = None

    def models() -> Recogniser:
        nonlocal recogniser
        recogniser = recogniser or Recogniser(Path(folder), threads)
        return recogniser

    def look(pixels: bytes, wide: int, high: int, least: float, small: int):
        rgb = np.frombuffer(pixels, np.uint8).reshape(high, wide, 3)
        return [(f.box, f.sure, f.print.tobytes()) for f in models().look(rgb, least, small)]

    def read(pixels: bytes, wide: int, high: int, box: tuple):
        found = models().read(np.frombuffer(pixels, np.uint8).reshape(high, wide, 3), box)
        return found.tobytes() if found is not None else None
    can = {"look": look, "read": read, "nearest": nearest, "groups": groups, "ready": lambda: bool(models())}
    global still_here
    still_here = lambda: pipe.send((None, None))
    pipe.send((True, "here"))
    while True:
        try:
            name, given = pipe.recv()
        except (EOFError, OSError):
            return
        try:
            answer = True, can[name](*given)
        except Exception as exc:                # one picture must not stop the rest
            answer = False, f"{type(exc).__name__}: {exc}"
        try:
            pipe.send(answer)
        except OSError:
            return
