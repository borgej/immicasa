"""A GIF in pure Python: median cut for the colours, LZW for the pixels, and the NETSCAPE-block that makes it loop.
No Pillow and no Qt conversion: Qt's own indexed format was far too coarse for pictures (see tests/test_gif.py)."""

from __future__ import annotations

import contextlib
import os
import struct
from pathlib import Path

from PySide6.QtGui import QImage

from core.language import tr

CLEAR, END, FIRST = 256, 257, 258      # the two codes LZW always needs, and the first the table may use
SAMPLES = 12_000                      # colour samples for the palette, from all the frames together


def _rgb(image: QImage) -> tuple[bytes, int]:
    """The pixels as they are in memory, and how many bytes one row takes."""
    return bytes(image.constBits()), image.bytesPerLine()


def _collect(image: QImage, out: list[tuple[int, int, int]], room: int) -> None:
    """Up to `room` colours from the picture, evenly spread, so the palette knows what is in it."""
    w, h, data, stride = image.width(), image.height(), *_rgb(image)
    step = max(1, round((w * h / room) ** .5))
    enough = len(out) + room
    for y in range(0, h, step):
        row = data[y * stride: y * stride + w * 4]
        for x in range(0, w, step):
            i = 4 * x
            out.append((row[i + 2], row[i + 1], row[i]))
            if len(out) >= enough:
                return


def _median_cut(samples: list[tuple[int, int, int]], want: int = 256) -> list[tuple[int, int, int]]:
    """The average colour of each of at most `want` groups: split the group with the most pixels in its widest axis.
    A group that is one colour stays as it is, so a colour that is common cannot take the whole palette."""
    def spread(box: list[tuple[int, int, int]]) -> int:
        return max(max(p[k] for p in box) - min(p[k] for p in box) for k in range(3))

    boxes, spans = [samples], [spread(samples)]
    while len(boxes) < want:
        where, most = -1, 0
        for n in range(len(boxes)):
            if spans[n] and len(boxes[n]) > most:
                where, most = n, len(boxes[n])
        if where < 0:
            break
        box = boxes[where]
        axis, span = 0, -1
        for k in range(3):
            lo = min(p[k] for p in box)
            hi = max(p[k] for p in box)
            if hi - lo > span:
                axis, span = k, hi - lo
        box.sort(key=lambda p: p[axis])
        mid = len(box) // 2
        boxes[where:where + 1] = [box[:mid], box[mid:]]
        spans[where:where + 1] = [spread(box[:mid]), spread(box[mid:])]
    palette = [tuple(sum(c) // len(b) for c in zip(*b)) for b in boxes if b]   # type: ignore[misc]
    return palette + [(0, 0, 0)] * (want - len(palette))


def _map(image: QImage, palette: list[tuple[int, int, int]]) -> bytes:
    """One index per pixel, the nearest colour, with a cache for the 15-bit colours that repeat most."""
    w, h, data, stride = image.width(), image.height(), *_rgb(image)
    red = [c[0] for c in palette]
    green = [c[1] for c in palette]
    blue = [c[2] for c in palette]
    cache = [-1] * 32_768
    out = bytearray(w * h)
    n = 0
    for y in range(h):
        row = data[y * stride: y * stride + w * 4]
        for x in range(w):
            i = 4 * x
            r, g, b = row[i + 2], row[i + 1], row[i]
            key = ((r >> 3) << 10) | ((g >> 3) << 5) | (b >> 3)
            index = cache[key]
            if index < 0:
                index, nearest = 0, 1 << 30
                for j in range(256):
                    dr, dg, db = red[j] - r, green[j] - g, blue[j] - b
                    d = dr * dr + dg * dg + db * db
                    if d < nearest:
                        index, nearest = j, d
                        if not d:
                            break
                cache[key] = index
            out[n] = index
            n += 1
    return bytes(out)


def _lzw(indices: bytes) -> bytes:
    """GIF's LZW: the codes packed into bytes, least significant bit first."""
    out = bytearray()
    table: dict[int, int] = {}
    width, code, buf, bits = 9, FIRST, 0, 0
    grow = False                              # the last emit filled the table; widen after the next one

    def emit(number: int) -> None:
        nonlocal buf, bits
        buf |= number << bits
        bits += width
        while bits >= 8:
            out.append(buf & 0xFF)
            buf >>= 8
            bits -= 8

    emit(CLEAR)
    prefix = indices[0]
    for k in indices[1:]:
        key = (prefix << 8) | k
        found = table.get(key)
        if found is not None:
            prefix = found
            continue
        emit(prefix)
        if grow:                             # the reader widens its code one emit behind us, so we do too
            width += 1
            grow = False
        table[key] = code
        code += 1
        if code == (1 << width) and width < 12:
            grow = True
        elif code > 4095:
            emit(CLEAR)
            table = {}
            width, code, grow = 9, FIRST, False
        prefix = k
    emit(prefix)
    emit(END)
    if bits:
        out.append(buf & 0xFF)
    return bytes(out)


def _blocks(data: bytes) -> bytes:
    """The GIF way of carrying bytes: pieces of at most 255, each with its length, and a zero at the end."""
    out = bytearray()
    for i in range(0, len(data), 255):
        piece = data[i:i + 255]
        out.append(len(piece))
        out += piece
    out.append(0)
    return bytes(out)


def write(path: Path, frames: list[QImage], delay: int = 30, cancel=None) -> Path | None:
    """An animated GIF of the frames, one after another, and where it is. None if it was stopped.
    `delay` is hundredths of a second. It loops forever. Waits, in the thread it is called from."""
    if not frames:
        raise ValueError(tr("Ingen av bildene kunne leses."))
    size = frames[0].size()
    if any(f.size() != size for f in frames):
        raise ValueError(tr("Bildene må ha samme størrelse."))
    samples: list[tuple[int, int, int]] = []
    share = max(1, SAMPLES // len(frames))                 # every frame gets its share, so the palette knows them all
    for frame in frames:
        if len(samples) >= SAMPLES:
            break
        _collect(frame, samples, min(share, SAMPLES - len(samples)))
    palette = _median_cut(samples)
    part = path.with_name(f"{path.stem}.{os.getpid()}.part.gif")
    stopped = False
    try:
        with open(part, "wb") as out:
            out.write(b"GIF89a")
            out.write(struct.pack("<HH", size.width(), size.height()))
            out.write(bytes([0xF7, 0, 0]))             # a global table of 256, no sort, background 0, aspect 0
            for r, g, b in palette:
                out.write(bytes([r, g, b]))
            out.write(b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00")     # loop forever
            for frame in frames:
                if cancel and cancel.is_set():
                    stopped = True
                    break
                out.write(b"\x21\xF9\x04\x00" + struct.pack("<H", delay) + b"\x00\x00")
                out.write(b"\x2C" + struct.pack("<HHHH", 0, 0, size.width(), size.height()) + b"\x00")
                out.write(b"\x08")                     # the smallest code size for 256 colours
                out.write(_blocks(_lzw(_map(frame.convertToFormat(QImage.Format.Format_RGB32), palette))))
            if not stopped:
                out.write(b"\x3B")
        if stopped:
            return None
        os.replace(part, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        raise OSError(tr("GIF-en kunne ikke lagres: {why}", why=exc.strerror or str(exc))) from exc
    finally:
        if stopped:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
    return path