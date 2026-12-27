"""Captions and labels in the picture file itself, where other programs look for them. The picture is not packed anew: only
the notes in front of it change. Qt-free."""

from __future__ import annotations

import re
import struct
import zlib
from io import BytesIO
from xml.etree import ElementTree

from core.exif import PNG, XMP
from core.labels import legal
from core.metadata import SIZES

X, RDF, DC = "adobe:ns:meta/", "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "http://purl.org/dc/elements/1.1/"
DIGIKAM, LIGHTROOM = "http://www.digikam.org/ns/1.0/", "http://ns.adobe.com/lightroom/1.0/"
MICROSOFT, TIFF = "http://ns.microsoft.com/photo/1.0/", "http://ns.adobe.com/tiff/1.0/"
PREFIXES = {"x": X, "rdf": RDF, "dc": DC, "digiKam": DIGIKAM, "lr": LIGHTROOM, "MicrosoftPhoto": MICROSOFT, "tiff": TIFF}
LABELS = (f"{{{DC}}}subject", f"{{{DIGIKAM}}}TagsList", f"{{{LIGHTROOM}}}hierarchicalSubject", f"{{{MICROSOFT}}}LastKeywordXMP")
CAPTION = (f"{{{DC}}}description", f"{{{TIFF}}}ImageDescription")
LANGUAGE = "{http://www.w3.org/XML/1998/namespace}lang"
FRONT = '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'.encode()
BACK = b'\n<?xpacket end="w"?>'
DESCRIPTION, KEYWORDS = 0x010E, 0x9C9E         # in Exif. The last one is what Windows writes
SEGMENT = 65533                                 # the most one part of a JPEG can hold
PNG_XMP = b"XML:com.adobe.xmp\0\0\0\0\0"
PHOTOSHOP = b"Photoshop 3.0\0"
RESOURCE, DIGEST = 0x0404, 0x0425               # IPTC in Photoshop's block, and its check sum


class Unfit(ValueError):
    """The file cannot take the words. It has not been touched."""


def words(data: bytes, labels: list[str] | None, caption: str | None) -> bytes:
    """The file with these labels and this caption. None: leave what is there as it is."""
    caption = caption and legal(caption)
    try:
        if data[:2] == b"\xff\xd8":
            return _jpeg(data, labels, caption)
        if data[:8] == PNG:
            return _png(data, labels, caption)
    except (struct.error, IndexError, UnicodeError) as exc:
        raise Unfit("damaged") from exc
    raise Unfit("not a JPEG or PNG")


def flat(labels: list[str]) -> list[str]:
    """«Ferie/Italia» as «Ferie» and «Italia», for programs that do not know levels."""
    return list(dict.fromkeys(part for label in labels for part in label.split("/") if part))


def packet(old: bytes | None, labels: list[str] | None, caption: str | None, drop: list[str] = ()) -> bytes:
    """An XMP packet with everything that was in the old one, but for the properties in `drop`."""
    for prefix, uri in PREFIXES.items():
        ElementTree.register_namespace(prefix, uri)
    if old:
        start = min((at for tag in (b"<x:xmpmeta", b"<rdf:RDF") if (at := old.find(tag)) >= 0), default=-1)
        end = max(old.rfind(tag) + len(tag) if tag in old else -1 for tag in (b"</x:xmpmeta>", b"</rdf:RDF>"))
        if start < 0 or end < start or b"<!ENTITY" in old:
            raise Unfit("unknown XMP")
        body = old[start:end]
        try:
            for _event, (prefix, uri) in ElementTree.iterparse(BytesIO(body), ("start-ns",)):
                if prefix and not re.fullmatch(r"ns\d+", prefix) and uri not in PREFIXES.values():
                    ElementTree.register_namespace(prefix, uri)
            root = ElementTree.fromstring(body)
        except ElementTree.ParseError as exc:
            raise Unfit("damaged XMP") from exc
    else:
        root = ElementTree.Element(f"{{{X}}}xmpmeta")
        ElementTree.SubElement(root, f"{{{RDF}}}RDF")
    rdf = root if root.tag == f"{{{RDF}}}RDF" else root.find(f"{{{RDF}}}RDF")
    if rdf is None:
        raise Unfit("unknown XMP")
    parts = rdf.findall(f"{{{RDF}}}Description")
    if not parts:
        parts = [ElementTree.SubElement(rdf, f"{{{RDF}}}Description", {f"{{{RDF}}}about": ""})]
    for part in parts:
        for name in drop:
            part.attrib.pop(name, None)
            for node in part.findall(name):
                part.remove(node)
    there, others = set(), []
    for name in (*(LABELS if labels is not None else ()), *(CAPTION if caption is not None else ())):
        for part in parts:
            if name in LABELS and (name in part.attrib or any((n.text or "").strip() for n in part.findall(name))):
                raise Unfit("labels that are not in a list")        # they would be lost, since nobody has read them
            for node in part.findall(name):
                part.remove(node)
                there.add(name)
                if name == CAPTION[0]:          # the caption in other languages
                    others += [li for li in node.iter(f"{{{RDF}}}li") if li.get(LANGUAGE, "x-default") != "x-default"]
            part.attrib.pop(name, None)

    def add(name: str, kind: str, texts: list[str]) -> ElementTree.Element:
        box = ElementTree.SubElement(ElementTree.SubElement(parts[0], name), f"{{{RDF}}}{kind}")
        for text in texts:
            li = ElementTree.SubElement(box, f"{{{RDF}}}li")
            li.text = legal(text)
            if kind == "Alt":
                li.set(LANGUAGE, "x-default")
        return box
    if labels:
        add(LABELS[0], "Bag", flat(labels))
        add(LABELS[1], "Seq", labels)
        if LABELS[2] in there:
            add(LABELS[2], "Bag", [x.replace("/", "|") for x in labels if "|" not in x])
    if caption:
        add(CAPTION[0], "Alt", [caption]).extend(others)
        if CAPTION[1] in there:
            add(CAPTION[1], "Alt", [caption])
    return FRONT + ElementTree.tostring(root, "utf-8", xml_declaration=False) + BACK


# ---- JPEG
def _split(data: bytes) -> tuple[list[list], int]:
    """[marker, contents, where the contents began] for all in front of the picture, and where that begins."""
    parts, at = [], 2
    while data[at:at + 2] != b"\xff\xda":
        if at + 4 > len(data) or data[at] != 0xFF:
            raise Unfit("damaged JPEG")
        if data[at + 1] == 0xFF:                # padding
            at += 1
            continue
        size = int.from_bytes(data[at + 2:at + 4], "big")
        if size < 2 or at + 2 + size > len(data):
            raise Unfit("damaged JPEG")
        parts.append([data[at + 1], data[at + 4:at + 2 + size], at + 4])
        at += 2 + size
    return parts, at


def _join(data: bytes, parts: list[list], at: int) -> bytes:
    if any(len(body) + 2 > SEGMENT for _marker, body, _at in parts):
        raise Unfit("too much text")
    start = 2                                   # where each of them begins now
    places = []
    for _marker, body, _at in parts:
        places.append(start + 4)
        start += 4 + len(body)
    for part, now in zip(parts, places):
        if part[0] == 0xE2 and part[1][:4] == b"MPF\0":     # says where a second picture lies, such as the one with the HDR light
            part[1] = _second(part[1], start - at, (start - now) - (at - part[2]))
    return data[:2] + b"".join(b"\xff" + bytes([m]) + (len(b) + 2).to_bytes(2, "big") + b for m, b, _at in parts) + data[at:]


def exif(data: bytes, make) -> bytes:
    """The file with other Exif. make: from what it has now, or None, to what it is to have."""
    try:
        if data[:2] == b"\xff\xd8":
            parts, at = _split(data)
            mine = next((p for p in parts if p[0] == 0xE1 and p[1].startswith(b"Exif\0\0")), None)
            body = b"Exif\0\0" + make(mine[1][6:] if mine else None)
            if mine:
                mine[1] = body
            else:
                parts.insert(1 if parts and parts[0][0] == 0xE0 else 0, [0xE1, body, None])
            return _join(data, parts, at)
        if data[:8] == PNG and data[12:16] == b"IHDR":
            at = 8
            while at + 12 <= len(data):
                size, kind = struct.unpack_from(">I4s", data, at)
                if at + 12 + size > len(data):
                    raise Unfit("damaged PNG")
                if kind == b"eXIf":
                    return data[:at] + _chunk(kind, make(data[at + 8:at + 8 + size])) + data[at + 12 + size:]
                at += 12 + size
            return data[:33] + _chunk(b"eXIf", make(None)) + data[33:]
    except (struct.error, IndexError) as exc:
        raise Unfit("damaged") from exc
    raise Unfit("not a JPEG or PNG")


def _jpeg(data: bytes, labels, caption) -> bytes:
    parts, at = _split(data)
    of = lambda marker, start: next((p for p in parts if p[0] == marker and p[1].startswith(start)), None)
    exif, xmp = of(0xE1, b"Exif\0\0"), of(0xE1, XMP)
    first = 1 if parts and parts[0][0] == 0xE0 else 0
    if caption is not None:
        if exif:
            made = exif[1][:6] + _described(exif[1][6:], caption)
            if len(made) + 2 <= SEGMENT or _put(exif[1][6:], DESCRIPTION, 2, b"\0", False) != exif[1][6:]:
                exif[1] = made                  # if it is full, and has no caption that would be wrong, the one in XMP is enough
        elif caption:
            exif = [0xE1, b"Exif\0\0" + _described(b"II*\0\x08\0\0\0\0\0\0\0\0\0", caption), None]
            parts.insert(first, exif)
    if labels is not None and exif:
        exif[1] = exif[1][:6] + _keywords(exif[1][6:], labels)
    made = XMP + packet(xmp[1][len(XMP):] if xmp else None, labels, caption)
    if xmp:
        xmp[1] = made
    else:
        parts.insert(parts.index(exif) + 1 if exif else first, [0xE1, made, None])
    if blocks := [p for p in parts if p[0] == 0xED and p[1].startswith(PHOTOSHOP)]:
        body = b"".join(p[1][len(PHOTOSHOP):] for p in blocks)          # one thing may go on from one part to the next
        if (new := _photoshop(body, labels, caption)) != body:
            where, room = parts.index(blocks[0]), SEGMENT - 2 - len(PHOTOSHOP)
            parts = [p for p in parts if not any(p is b for b in blocks)]
            parts[where:where] = [[0xED, PHOTOSHOP + new[n:n + room], None] for n in range(0, len(new), room)]
    return _join(data, parts, at)


def _second(body: bytes, grown: int, after: int) -> bytes:
    """grown: how much longer the first picture is. after: how much of that comes behind this block, from which it counts."""
    try:
        out, base = bytearray(body), 4
        order = {b"II": "<", b"MM": ">"}[body[4:6]]
        at = base + struct.unpack_from(order + "I", body, base + 4)[0]
        for i in range(struct.unpack_from(order + "H", body, at)[0]):
            tag, _kind, size, where = struct.unpack_from(order + "HHII", body, at + 2 + 12 * i)
            if tag == 0xB002:
                for n in range(size // 16):
                    entry = base + where + 16 * n
                    length, offset = struct.unpack_from(order + "II", body, entry + 4)
                    struct.pack_into(order + "II", out, entry + 4, length + (0 if n else grown), offset + after if offset else 0)
        return bytes(out)
    except (struct.error, KeyError) as exc:
        raise Unfit("unknown second picture") from exc


def _described(tiff: bytes, caption: str) -> bytes:
    return _put(tiff, DESCRIPTION, 2, caption.encode("utf-8").replace(b"\0", b"") + b"\0", bool(caption))


def _keywords(tiff: bytes, labels: list[str]) -> bytes:
    """Only where there are some already."""
    return _put(tiff, KEYWORDS, 1, ";".join(x.replace(";", ",") for x in flat(labels)).encode("utf-16-le") + b"\0\0", False)


def _put(tiff: bytes, wanted: int, kind: int, text: bytes, new: bool) -> bytes:
    """Exif with this text. Nothing in it is moved, since cameras keep notes that count from the start.
    new: also when it had no such text."""
    try:
        order = {b"II": "<", b"MM": ">"}[tiff[:2]]
        out = bytearray(tiff)
        first, = struct.unpack_from(order + "I", tiff, 4)
        n, = struct.unpack_from(order + "H", tiff, first)
        entries = [tiff[first + 2 + 12 * i:first + 14 + 12 * i] for i in range(n)]
        after = tiff[first + 2 + 12 * n:first + 6 + 12 * n].ljust(4, b"\0")
        mine = next((i for i, e in enumerate(entries) if struct.unpack_from(order + "H", e)[0] == wanted), None)
        if mine is None and not new:
            return tiff
        if mine is not None:
            room, where = struct.unpack_from(order + "II", entries[mine], 4)
            if struct.unpack_from(order + "H", entries[mine], 2)[0] == kind and 4 < len(text) <= room and where + room <= len(tiff):
                out[where:where + room] = text.ljust(room, b"\0")
                return bytes(out)
            if room > 4 and struct.unpack_from(order + "H", entries[mine], 2)[0] in (1, 2, 7):
                rest = [struct.unpack_from(order + "HII", e, 2) for i, e in enumerate(entries) if i != mine]
                wipe(out, where, room, [(at, SIZES.get(k, 0) * n) for k, n, at in rest if SIZES.get(k, 0) * n > 4])
        if len(text) > 4:
            out += b"\0" * (len(out) % 2)
            value = struct.pack(order + "I", len(out))
            out += text
        else:
            value = text.ljust(4, b"\0")
        entry = struct.pack(order + "HHI", wanted, kind, len(text)) + value
        if mine is not None:
            out[first + 2 + 12 * mine:first + 14 + 12 * mine] = entry
            return bytes(out)
        entries = sorted([*entries, entry], key=lambda e: struct.unpack_from(order + "H", e)[0])
        out += b"\0" * (len(out) % 2)
        struct.pack_into(order + "I", out, 4, len(out))     # the list itself has no room for one more, so it goes to the end
        return bytes(out) + struct.pack(order + "H", len(entries)) + b"".join(entries) + after
    except (struct.error, KeyError) as exc:
        raise Unfit("damaged Exif") from exc


def wipe(out: bytearray, where: int, size: int, others: list[tuple[int, int]]) -> bool:
    """What is taken away is not to be found in the file any more, unless something else uses the same bytes. others: (where, size)."""
    if where + size > len(out) or any(at < where + size and where < at + n for at, n in others):
        return False
    out[where:where + size] = bytes(size)
    return True


def forget(data: bytes, names: list[str], sets: list[int]) -> bytes:
    """The file without these properties in XMP and these kinds of words in IPTC. The same bytes if it has none of them."""
    short = [name.split("}")[1].encode() for name in names]
    try:
        if data[:2] == b"\xff\xd8":
            parts, at = _split(data)
            before = [p[1] for p in parts]
            for p in parts:
                if p[0] == 0xE1 and p[1].startswith(XMP) and any(x in p[1] for x in short):
                    p[1] = XMP + packet(p[1][len(XMP):], None, None, names)
            blocks = [p for p in parts if p[0] == 0xED and p[1].startswith(PHOTOSHOP)]
            body = b"".join(p[1][len(PHOTOSHOP):] for p in blocks)
            if any(bytes((0x1C, 2, kind)) in body for kind in sets):
                body, room, first = _photoshop(body, None, None, sets), SEGMENT - 2 - len(PHOTOSHOP), parts.index(blocks[0])
                parts = [p for p in parts if not any(p is b for b in blocks)]
                parts[first:first] = [[0xED, PHOTOSHOP + body[n:n + room], None] for n in range(0, len(body), room)]
            return data if [p[1] for p in parts] == before else _join(data, parts, at)
        if data[:8] == PNG:
            at = 8
            while at + 12 <= len(data):
                size, kind = struct.unpack_from(">I4s", data, at)
                body = data[at + 8:at + 8 + size]
                if kind == b"iTXt" and body.startswith(PNG_XMP[:18]) and (body[18] or any(x in body for x in short)):
                    if body[18]:
                        raise Unfit("packed XMP")
                    return data[:at] + _chunk(b"iTXt", PNG_XMP + packet(body[20:].split(b"\0", 2)[2], None, None, names)) + data[at + 12 + size:]
                at += 12 + size
    except (struct.error, IndexError, UnicodeError) as exc:
        raise Unfit("damaged") from exc
    return data


def _photoshop(body: bytes, labels, caption, drop=()) -> bytes:
    """The words go first, since programs look for them in the first part only."""
    at, words, out = 0, b"", b""
    while at + 12 <= len(body) and body[at:at + 4] == b"8BIM":
        kind, = struct.unpack_from(">H", body, at + 4)
        name = (body[at + 6] + 2) // 2 * 2
        size, = struct.unpack_from(">I", body, at + 6 + name)
        start = at + 10 + name
        if start + size > len(body):
            raise Unfit("damaged Photoshop data")
        if kind == RESOURCE:
            inner = _iptc(body[start:start + size], labels, caption, drop)
            words += body[at:at + 6 + name] + struct.pack(">I", len(inner)) + inner + b"\0" * (len(inner) % 2)
        elif kind != DIGEST:                    # that one says that nobody has changed the words
            out += body[at:start + size].ljust(start + size + size % 2 - at, b"\0")
        at = start + size + size % 2
    if b"8BIM\x04\x04" in body[at:]:
        raise Unfit("damaged Photoshop data")
    return words + out + body[at:] if words else body


def _iptc(data: bytes, labels, caption, drop=()) -> bytes:
    sets, at = [], 0
    while at + 5 <= len(data) and data[at] == 0x1C:
        record, kind, size = struct.unpack_from(">BBH", data, at + 1)
        if size & 0x8000 or at + 5 + size > len(data):
            raise Unfit("unknown IPTC")
        sets.append((record, kind, data[at + 5:at + 5 + size]))
        at += 5 + size
    utf8 = any(s[:2] == (1, 90) and s[2] == b"\x1b%G" for s in sets)

    def text(raw: bytes) -> bytes:
        try:
            raw.decode("utf-8")
            return raw
        except UnicodeDecodeError:
            return raw if utf8 else raw.decode("cp1252", "replace").encode("utf-8")
    first = [(1, 90, b"\x1b%G")] + [s for s in sets if s[0] == 1 and s[1] != 90]
    rest = [(r, k, raw if k == 0 else text(raw) if r == 2 and k < 200 and k != 125 else raw) for r, k, raw in sets if r != 1]
    rest = [s for s in rest if s[0] != 2 or s[1] not in drop]
    if labels is not None:
        rest = [s for s in rest if s[:2] != (2, 25)] + [(2, 25, x.encode("utf-8")) for x in flat(labels)]
    if caption is not None:
        rest = [s for s in rest if s[:2] != (2, 120)] + ([(2, 120, caption.encode("utf-8")[:0x7FFF].decode("utf-8", "ignore").encode("utf-8"))] if caption else [])
    rest.sort(key=lambda s: s[0])
    return b"".join(struct.pack(">BBBH", 0x1C, r, k, len(raw)) + raw for r, k, raw in first + rest)


# ---- PNG
def _png(data: bytes, labels, caption) -> bytes:
    at, out, old = 8, [], None
    while at + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        body, end = data[at + 8:at + 8 + size], at + 12 + size
        if end > len(data):
            raise Unfit("damaged PNG")
        if kind == b"iTXt" and body.startswith(PNG_XMP[:18]):
            if body[18] or old is not None or any(x[4:8] == b"IDAT" for x in out):  # packed, or where no program looks
                raise Unfit("unknown XMP")
            old = body[18 + 2:].split(b"\0", 2)[2]
        elif kind == b"eXIf":
            body = body if caption is None else _described(body, caption)
            out.append(_chunk(kind, body if labels is None else _keywords(body, labels)))
        else:
            out.append(data[at:end])
        at = end
    if not out or out[0][4:8] != b"IHDR":
        raise Unfit("damaged PNG")
    out.insert(1, _chunk(b"iTXt", PNG_XMP + packet(old, labels, caption)))
    return data[:8] + b"".join(out) + data[at:]


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
