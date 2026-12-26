"""What a picture or video file says about itself, read from its first part. Never writes. Qt-free."""

from __future__ import annotations

import re
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

from core.config import HEAD_BYTES, VIDEOS

TO_1970 = 2082844800                            # seconds from 1904, where MP4 starts counting
EPOCH_1970 = datetime(1970, 1, 1, tzinfo=timezone.utc)
SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
IN_NAME = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?([01]\d)[-_.]?([0-3]\d)(?:[-_ T.]*(?:at |kl\. ?)?([0-2]\d)[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?")


@dataclass
class Facts:
    width: int = 0                              # the right way up
    height: int = 0
    taken: str = ""                             # local time, "2026-12-24T18:30:00"
    make: str = ""
    model: str = ""
    aperture: float | None = None
    exposure: str = ""
    iso: int | None = None
    focal: float | None = None
    lat: float | None = None
    lon: float | None = None
    caption: str = ""
    duration: int | None = None                 # milliseconds
    tags: list[str] = field(default_factory=list)       # "Ferie/Italia"
    loose: list[str] = field(default_factory=list)      # from places that do not know levels, where that one is "Ferie" and "Italia"


def read(path: Path) -> Facts:
    """Damaged files give what could be read. OSError if the file cannot be opened."""
    with path.open("rb") as fh:
        return _facts(path.suffix.lower(), fh.read(HEAD_BYTES), fh)


def of(data: bytes, ending: str) -> Facts:
    """From all of the file, however far in the words are."""
    return _facts(ending, data, BytesIO())


def notes(data: bytes) -> tuple[list[str], str]:
    """The labels and the caption in an .xmp file."""
    facts = Facts()
    _guard(_xmp, data, facts)
    return sorted(set(facts.tags), key=str.casefold), facts.caption


def _facts(ending: str, head: bytes, fh) -> Facts:
    facts = Facts()
    try:
        _read(ending, head, fh, facts)
    except (struct.error, IndexError, ValueError, KeyError, OverflowError, ElementTree.ParseError):
        pass
    inside = {part.replace(";", ",").casefold() for tag in facts.tags for part in tag.split("/")}
    facts.tags += [w for w in facts.loose if w.replace(";", ",").casefold() not in inside]
    facts.tags = sorted(set(facts.tags), key=str.casefold)
    return facts


def _read(kind: str, head: bytes, fh, f: Facts) -> None:
    if head[:2] == b"\xff\xd8":
        _jpeg(head, fh, f)
    elif head[:8] == b"\x89PNG\r\n\x1a\n":
        _png(head, f)
    elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        _webp(head, fh, f)
    elif head[:3] == b"GIF":
        f.width, f.height = struct.unpack_from("<HH", head, 6)
    elif head[:2] == b"BM":
        w, h = struct.unpack_from("<ii", head, 18)
        f.width, f.height = w, abs(h)
    elif head[4:8] == b"ftyp" and kind not in VIDEOS:
        _heic(head, f)
    elif head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot"):
        _movie(fh, f)
    elif head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        _avi(head, f)
    elif head[:2] in (b"II", b"MM"):
        _tiff(head, f)


# ---- still pictures
def _jpeg(head: bytes, fh, f: Facts) -> None:
    at, turned = 2, 1
    while at + 4 <= len(head) and head[at] == 0xFF:
        marker = head[at + 1]
        if marker == 0xFF:                      # padding
            at += 1
            continue
        if marker == 0xDA:
            break
        size, = struct.unpack_from(">H", head, at + 2)
        if at + 2 + size > len(head):           # large profiles may push the size of the picture further out
            more = fh.read(HEAD_BYTES)
            if not more:
                break
            head += more
            continue
        body = head[at + 4:at + 2 + size]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            f.height, f.width = struct.unpack_from(">HH", body, 1)
            break
        if marker == 0xE1 and body[:6] == b"Exif\0\0":
            turned = _guard(_tiff, body[6:], f) or 1
            f.width = f.height = 0              # the frame itself knows best
        elif marker == 0xE1 and body.startswith(b"http://ns.adobe.com/xap/1.0/\0"):
            _guard(_xmp, body[29:], f)
        elif marker == 0xED:
            _guard(_iptc, body, f)
        at += 2 + size
    if turned >= 5:
        f.width, f.height = f.height, f.width


def _guard(reader, data: bytes, f: Facts):
    try:
        return reader(data, f)
    except (struct.error, IndexError, ValueError, KeyError, OverflowError, ElementTree.ParseError):
        return None


def _png(head: bytes, f: Facts) -> None:
    at, turned = 8, 1
    while at + 8 <= len(head):
        size, kind = struct.unpack_from(">I4s", head, at)
        body = head[at + 8:at + 8 + size]
        if kind == b"IHDR":
            f.width, f.height = struct.unpack_from(">II", body)
        elif kind == b"eXIf":
            w, h = f.width, f.height
            turned = _guard(_tiff, body, f) or 1
            f.width, f.height = w, h
        elif kind == b"iTXt" and body.startswith(b"XML:com.adobe.xmp\0\0\0"):
            _guard(_xmp, body[22:], f)
        elif kind == b"IDAT":
            break
        at += 12 + size
    if turned >= 5:
        f.width, f.height = f.height, f.width


def _webp(head: bytes, fh, f: Facts) -> None:
    at, end = 12, 8 + struct.unpack_from("<I", head, 4)[0]
    turned = 1
    while at + 8 <= end:
        fh.seek(at)
        start = fh.read(18)
        if len(start) < 8:
            break
        kind, size = struct.unpack_from("<4sI", start)
        if kind == b"VP8X":
            f.width = 1 + int.from_bytes(start[12:15], "little")
            f.height = 1 + int.from_bytes(start[15:18], "little")
        elif kind == b"VP8 " and not f.width:
            w, h = struct.unpack_from("<HH", start, 14)
            f.width, f.height = w & 0x3FFF, h & 0x3FFF
        elif kind == b"VP8L" and not f.width:
            bits, = struct.unpack_from("<I", start, 9)
            f.width, f.height = (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        elif kind in (b"EXIF", b"XMP ") and size < HEAD_BYTES:
            fh.seek(at + 8)
            body, w, h = fh.read(size), f.width, f.height
            if kind == b"EXIF":
                turned = _guard(_tiff, body.removeprefix(b"Exif\0\0"), f) or 1
            else:
                _guard(_xmp, body, f)
            f.width, f.height = w, h
        at += 8 + size + size % 2
    if turned >= 5:
        f.width, f.height = f.height, f.width


def _heic(head: bytes, f: Facts) -> None:
    for m in re.finditer(rb"Exif\0\0(?=II\*\0|MM\0\*)", head):
        _guard(_tiff, head[m.end():], f)
        break
    sizes = [struct.unpack_from(">II", head, m.end() + 4) for m in re.finditer(b"ispe", head) if m.end() + 12 <= len(head)]
    if sizes:                                   # the picture, its tiles and its thumbnail
        f.width, f.height = max(sizes, key=lambda s: s[0] * s[1])
    turn = head.find(b"irot")
    if turn > 0 and head[turn + 4] & 1:
        f.width, f.height = f.height, f.width


def _values(data: bytes, order: str, at: int) -> dict[int, object]:
    """One list of tags in an Exif/TIFF block."""
    out: dict[int, object] = {}
    n, = struct.unpack_from(order + "H", data, at)
    for i in range(min(n, 512)):
        e = at + 2 + 12 * i
        if e + 12 > len(data):
            break
        tag, kind, count = struct.unpack_from(order + "HHI", data, e)
        size = SIZES.get(kind, 0) * count
        if not size or size > 65536:
            continue
        where = e + 8 if size <= 4 else struct.unpack_from(order + "I", data, e + 8)[0]
        raw = data[where:where + size]
        if len(raw) < size:
            continue
        if kind == 2:
            out[tag] = raw.split(b"\0")[0].decode("utf-8", "replace").strip()
        elif kind in (1, 6, 7):
            out[tag] = raw
        elif kind in (3, 4, 8, 9, 13):
            got = struct.unpack(order + str(count) + {3: "H", 4: "I", 8: "h", 9: "i", 13: "I"}[kind], raw)
            out[tag] = got[0] if count == 1 else got
        elif kind in (5, 10):
            pairs = struct.unpack(order + str(2 * count) + ("I" if kind == 5 else "i"), raw)
            got = [a / b if b else 0.0 for a, b in zip(pairs[::2], pairs[1::2])]
            out[tag] = got[0] if count == 1 else got
    return out


def _tiff(data: bytes, f: Facts) -> int:
    """Fills in the facts and returns the orientation, 1..8."""
    order = {b"II": "<", b"MM": ">"}[data[:2]]
    main = _values(data, order, struct.unpack_from(order + "I", data, 4)[0])
    inner = _values(data, order, main[0x8769]) if isinstance(main.get(0x8769), int) else {}
    f.make, f.model = str(main.get(0x10F) or ""), str(main.get(0x110) or "")
    f.taken = stamp(inner.get(0x9003)) or stamp(inner.get(0x9004)) or stamp(main.get(0x132))
    text = main.get(0x10E)
    f.caption = f.caption or (text if isinstance(text, str) and text.upper() not in ("OLYMPUS DIGITAL CAMERA", "DCIM") else "")
    if isinstance(main.get(0x9C9E), bytes):     # the keywords Windows writes
        f.loose += [x.strip() for x in main[0x9C9E].decode("utf-16-le", "replace").strip("\0").split(";") if x.strip()]
    if isinstance(inner.get(0x829D), float) and inner[0x829D] > 0:
        f.aperture = round(inner[0x829D], 1)
    t = inner.get(0x829A)
    if isinstance(t, float) and t > 0:
        f.exposure = f"{t:g}" if t >= 0.4 else f"1/{round(1 / t)}"
    iso = inner.get(0x8827)
    f.iso = iso[0] if isinstance(iso, tuple) else iso if isinstance(iso, int) else None
    if isinstance(inner.get(0x920A), float) and inner[0x920A] > 0:
        f.focal = round(inner[0x920A], 1)
    if isinstance(main.get(0x8825), int):
        gps = _guard(lambda d, _f: _values(d, order, main[0x8825]), data, f) or {}
        lat, lon = _degrees(gps.get(2), gps.get(1), "S"), _degrees(gps.get(4), gps.get(3), "W")
        if lat is not None and lon is not None and (lat or lon):
            f.lat, f.lon = lat, lon
    w, h = inner.get(0xA002) or main.get(0x100), inner.get(0xA003) or main.get(0x101)
    turned = main.get(0x112)
    turned = turned if isinstance(turned, int) and 1 <= turned <= 8 else 1
    if isinstance(w, int) and isinstance(h, int):
        f.width, f.height = (h, w) if turned >= 5 else (w, h)
    return turned


def _degrees(parts, side, negative: str) -> float | None:
    if not isinstance(parts, list) or len(parts) != 3:
        return None
    value = parts[0] + parts[1] / 60 + parts[2] / 3600
    return round(-value if side == negative else value, 6) if value <= 180 else None


def _iptc(body: bytes, f: Facts) -> None:
    """Keywords and caption as Picasa and older programs store them."""
    at, utf8 = body.find(b"8BIM\x04\x04"), b"\x1b%G" in body
    if at < 0:
        return
    at += 6
    at += (body[at] + 2) // 2 * 2               # the name of the block, padded
    end = at + 4 + struct.unpack_from(">I", body, at)[0]
    at += 4
    while at + 5 <= min(end, len(body)) and body[at] == 0x1C:
        record, kind, size = struct.unpack_from(">BBH", body, at + 1)
        raw = body[at + 5:at + 5 + size]
        text = raw.decode("utf-8" if utf8 or _is_utf8(raw) else "cp1252", "replace").strip()
        if (record, kind) == (2, 25) and text:
            f.loose.append(text)
        elif (record, kind) == (2, 120) and text:
            f.caption = text
        at += 5 + size


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _xmp(body: bytes, f: Facts) -> None:
    name = b"x:xmpmeta" if b"<x:xmpmeta" in body else b"rdf:RDF"
    start, end = body.find(b"<" + name), body.rfind(b"</" + name + b">")
    if start < 0 or end < 0 or b"<!ENTITY" in body:
        return
    root = ElementTree.fromstring(body[start:end + len(name) + 3])
    flat, trees = [], []
    for node in root.iter():
        name = node.tag.rsplit("}", 1)[-1]
        if name in ("subject", "hierarchicalSubject", "TagsList", "LastKeywordXMP"):
            words = [x.text.strip() for x in node.iter() if x.tag.endswith("}li") and x.text and x.text.strip()]
            if name == "subject":
                flat += words
            else:
                trees += [w.replace("|", "/") for w in words] if name == "hierarchicalSubject" else words
        elif name == "description" and not f.caption:
            f.caption = next((x.text.strip() for x in node.iter() if x.tag.endswith("}li") and x.text), "")
    inside = {part.casefold() for t in trees for part in t.split("/")}
    f.tags += trees + [w for w in flat if w.casefold() not in inside]


# ---- video
def _movie(fh, f: Facts) -> None:
    """Walks the boxes of an MP4 or MOV; the one we need may be at the very end."""
    fh.seek(0, 2)
    end, at = fh.tell(), 0
    while at + 8 <= end:
        fh.seek(at)
        size, kind = struct.unpack(">I4s", fh.read(8))
        skip = 8
        if size == 1:
            size, skip = struct.unpack(">Q", fh.read(8))[0], 16
        elif size == 0:
            size = end - at
        if size < skip:
            return
        if kind == b"moov":
            return _moov(fh.read(min(size - skip, 32 * HEAD_BYTES)), f)
        at += size


def _moov(data: bytes, f: Facts) -> None:
    at = data.find(b"mvhd") + 4
    if at < 4:
        return
    if data[at]:                                # version 1 has long numbers
        made, _changed, scale, length = struct.unpack_from(">QQIQ", data, at + 4)
    else:
        made, _changed, scale, length = struct.unpack_from(">IIII", data, at + 4)
    if scale and length / scale < 10 ** 6:      # "unknown" is written as an enormous number
        f.duration = round(length * 1000 / scale)
    if 0 < made - TO_1970 < 2 ** 32:            # some cameras leave it at zero
        f.taken = from_clock(made - TO_1970)
    for m in re.finditer(b"tkhd", data):
        box = m.end() + (36 + 12 if data[m.end()] else 36)
        a, b, _u, c, d = struct.unpack_from(">iiiii", data, box + 4)
        w, h = (x >> 16 for x in struct.unpack_from(">II", data, box + 40))
        if w and h:                             # sound has no size
            f.width, f.height = (h, w) if not a and b else (w, h)
            break


def _avi(head: bytes, f: Facts) -> None:
    f.width, f.height = struct.unpack_from("<II", head, head.index(b"avih") + 8 + 32)
    at = head.index(b"vids", head.index(b"strh"))
    scale, rate, _start, frames = struct.unpack_from("<IIII", head, at + 20)
    more = head.find(b"dmlh")                   # large files say here how many there really are
    if more > 0:
        frames = max(frames, *struct.unpack_from("<I", head, more + 8))
    if rate and frames * scale / rate < 10 ** 6:
        f.duration = round(frames * scale * 1000 / rate)


# ---- time
def stamp(text) -> str:
    """'2026:12:24 18:30:00' -> '2026-12-24T18:30:00', or '' if it is not a real time."""
    try:
        t = datetime.strptime(str(text)[:19], "%Y:%m:%d %H:%M:%S")
        return t.isoformat() if t.year >= 1826 else ""
    except ValueError:
        return ""


def from_name(name: str) -> str:
    """'IMG_20200916_122744.jpg' and the like: phones and screenshots put the time in the name."""
    m = IN_NAME.search(name)
    if not m:
        return ""
    try:
        t = datetime(*(int(x) for x in m.group(1, 2, 3)), *(int(x or 0) for x in m.group(4, 5, 6)))
    except ValueError:
        return ""
    return t.isoformat() if 1990 <= t.year and t <= datetime.now() + timedelta(days=1) else ""


def from_clock(seconds: float) -> str:
    """The file's own time, in local time. Windows itself cannot convert times before 1970 or in the far future."""
    try:
        when = EPOCH_1970 + timedelta(seconds=seconds)
        try:
            when = when.astimezone()
        except OSError:
            when -= timedelta(seconds=time.timezone)
        return when.replace(tzinfo=None).isoformat(timespec="seconds")
    except OverflowError:
        return "1970-01-01T00:00:00"
