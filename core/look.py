"""Finds pictures by what is in them, from words in many languages. Qt-free, and only used in a process of its own, as core/recognise.py.

The models are SigLIP2 (ViT-B-32, B-16 and L-16), which Immich can use too. A picture becomes 768 numbers or more, and so do some words. The product of
the two says how well they fit: about 0.10 for a good match, and around 0.03 for something else.
"""

from __future__ import annotations

import json
import re
import sqlite3
import string
import time
from pathlib import Path

import numpy as np
import onnxruntime

from core.config import LOOK_LIKE, LOOK_NEAR, LOOK_USUAL, LOOK_WORDS_S, LOOKS

WORDS = 64                                      # the model reads so many pieces of words
END, NOTHING = 1, 0


class Pieces:
    """Splits words the way the model has learnt them: letters that are often together are put together, the most common first."""

    def __init__(self, path: Path):
        with open(path, encoding="utf-8") as fh:
            told = json.load(fh)["model"]
        self.numbers = told["vocab"]
        self.order = {(a, b): n for n, (a, b) in enumerate(told["merges"])}

    def of(self, text: str) -> list[int]:
        text = re.sub(r"[/,;|+&]", " ", text)     # «hund/katt» is two words
        text = " ".join(text.translate(str.maketrans("", "", string.punctuation)).lower().split()).replace(" ", "\u2581")
        parts: list[str] = []
        for letter in text:
            parts += [letter] if letter in self.numbers else [f"<0x{b:02X}>" for b in letter.encode()]
        last = len(self.order)
        while len(parts) > 1:
            n, i = min((self.order.get(pair, last), i) for i, pair in enumerate(zip(parts, parts[1:])))
            if n == last:
                break
            parts[i:i + 2] = [parts[i] + parts[i + 1]]
        numbers = [self.numbers[p] for p in parts][:WORDS - 1] + [END]
        return numbers + [NOTHING] * (WORDS - len(numbers))


class Looker:
    def __init__(self, folder: Path, threads: int):
        self.folder, self.how = folder, onnxruntime.SessionOptions()
        self.how.intra_op_num_threads, self.how.inter_op_num_threads = threads, 1
        self.how.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.how.log_severity_level = 3
        self._sees = self._reads = self._pieces = None
        self._asked, self._known = 0.0, {}
        self._db, self._from, self._edition, self._ids, self._all = None, "", None, [], None

    def _model(self, name: str):
        return onnxruntime.InferenceSession(str(self.folder / name), self.how, providers=["CPUExecutionProvider"])

    def ready(self) -> bool:
        self._sees = self._sees or self._model("visual.onnx")
        return True

    def see(self, pixels: bytes) -> bytes:
        """pixels: red, green and blue of a picture that has been made as wide and high as the model wants it."""
        self.ready()
        if self._reads and time.monotonic() - self._asked > LOOK_WORDS_S:       # more than a gigabyte, and nobody is searching
            self._reads = self._pieces = None
        side = round((len(pixels) / 3) ** 0.5)
        rgb = np.frombuffer(pixels, np.uint8).reshape(side, side, 3).astype(np.float32) / 127.5 - 1
        return _whole(self._sees.run(None, {self._sees.get_inputs()[0].name: rgb.transpose(2, 0, 1)[None]})[0]).astype(np.float16).tobytes()

    def warm(self) -> bool:
        """The first search should not have to wait for this."""
        self._asked = time.monotonic()
        self._pieces = self._pieces or Pieces(self.folder / "tokenizer.json")
        self._reads = self._reads or self._model("textual.onnx")
        return True

    def read(self, text: str) -> np.ndarray:
        if text not in self._known:
            self.warm()
            given = np.array([self._pieces.of(text)], np.int32)
            self._known[text] = _whole(self._reads.run(None, {self._reads.get_inputs()[0].name: given})[0])
        return self._known[text]

    def search(self, database: str, text: str, most: int, among: list[str] | None = None, model: str = LOOK_USUAL, near: float = LOOK_NEAR) -> list[str]:
        """The pictures that fit the words, the best first. among: only these. near: how much of the best fit a hit must have."""
        words = self.read(text)
        self._gather(database, model)
        if not self._ids:
            return []
        fit = self._all @ words
        order = np.argsort(-fit)
        if among is not None:
            fine = set(among)
            order = [i for i in order if self._ids[i] in fine]
        order = order[:most]
        if not len(order):
            return []
        least = max(LOOKS[model][1], float(fit[order[0]]) * min(1.0, near + LOOKS[model][2]))
        return [self._ids[i] for i in order if fit[i] >= least]

    def like(self, database: str, picture: str, most: int, model: str = LOOK_USUAL, alike: float = LOOK_LIKE) -> list[str]:
        """The pictures with something like it in them, the best first. Nothing for one nobody has looked at yet."""
        self._gather(database, model)
        if picture not in self._ids:
            return []
        me = self._ids.index(picture)
        fit = self._all @ self._all[me]
        fit[me] = -1
        return [self._ids[i] for i in np.argsort(-fit)[:most] if fit[i] >= alike + LOOKS[model][3]]

    def _gather(self, database: str, model: str = LOOK_USUAL) -> None:
        """What the pictures have become, straight from the library. It is only read again when something is new there."""
        if database != self._from:
            if self._db:
                self._db.close()
            self._from, self._edition = database, None
            self._db = sqlite3.connect(f"{Path(database).as_uri()}?mode=ro", uri=True, timeout=30)
        edition = self._db.execute("PRAGMA data_version").fetchone()[0]
        edition = edition, model                # what two models say cannot be compared
        if edition == self._edition:
            return
        rows = self._db.execute("SELECT id, v FROM seen JOIN files ON id = file WHERE length(v) > 0 AND COALESCE(seen.model, ?) = ?", (LOOK_USUAL, model)).fetchall()
        self._ids = [r[0] for r in rows]
        self._all = np.frombuffer(b"".join(r[1] for r in rows), np.float16).reshape(len(rows), -1).astype(np.float32) if rows else None
        self._edition = edition


def _whole(numbers: np.ndarray) -> np.ndarray:
    numbers = numbers.reshape(-1).astype(np.float32)
    return numbers / max(float(np.linalg.norm(numbers)), 1e-9)


def serve(pipe, folder: str, _libraries: str, threads: int) -> None:
    from core.engine import answer
    looker = Looker(Path(folder), threads)
    answer(pipe, {"ready": looker.ready, "see": looker.see, "warm": looker.warm, "search": looker.search, "like": looker.like})
