"""Carry the camera data of a JPEG over to an edited copy of it. Qt-free."""

from __future__ import annotations

import re
import struct
import zlib

PNG, XMP = b"\x89PNG\r\n\x1a\n", b"http://ns.adobe.com/xap/1.0/\0"
ORIENTATION, EXIF_IFD, PIXEL_WIDTH, PIXEL_HEIGHT = 0x0112, 0x8769, 0xA002, 0xA003


def find(jpeg: bytes) -> bytes | None:
    """The Exif segment's content, without its marker and length."""
    if jpeg[:2] != b"\xff\xd8":
        return None
    at = 2
    while at + 4 <= len(jpeg) and jpeg[at] == 0xFF and jpeg[at + 1] != 0xDA:
        size = int.from_bytes(jpeg[at + 2:at + 4], "big")
        if jpeg[at + 1] == 0xE1 and jpeg[at + 4:at + 10] == b"Exif\0\0":
            return jpeg[at + 4:at + 2 + size]
        at += 2 + size
    return None


def orientation(jpeg: bytes) -> int:
    """1..8 as in the Exif standard; 1 (upright) if it is not known."""
    exif = find(jpeg)
    try:
        order = {b"II": "<", b"MM": ">"}[exif[6:8]] if exif else ""
        if order:
            first, = struct.unpack_from(order + "I", exif, 10)
            for i in range(struct.unpack_from(order + "H", exif, 6 + first)[0]):
                tag, _kind, _n, value = struct.unpack_from(order + "HHIH", exif, 8 + first + 12 * i)
                if tag == ORIENTATION and 1 <= value <= 8:
                    return value
    except (struct.error, KeyError):
        pass
    return 1


def turned(jpeg: bytes, tag: int) -> bytes | None:
    """The same JPEG with its Exif Orientation tag set to `tag` (1..8), and the XMP with it, and nothing else touched, so the
    picture is turned without a single pixel being redrawn. None if there is no Exif segment with an orientation tag to set:
    then the pixels have to be turned for real."""
    if jpeg[:2] != b"\xff\xd8" or not 1 <= tag <= 8:
        return None
    out, at, seen = [jpeg[:2]], 2, False
    while at + 4 <= len(jpeg) and jpeg[at] == 0xFF and jpeg[at + 1] != 0xDA:
        size = int.from_bytes(jpeg[at + 2:at + 4], "big")
        body, marker = jpeg[at + 4:at + 2 + size], jpeg[at + 1]
        if marker == 0xE1 and body.startswith(b"Exif\0\0"):
            tiff = bytearray(body[6:])
            if _set_orientation(tiff, tag):
                out.append(b"\xff\xe1" + (len(tiff) + 8).to_bytes(2, "big") + b"Exif\0\0" + bytes(tiff))
                seen = True
            else:
                out.append(jpeg[at:at + 2 + size])
        elif marker == 0xE1 and body.startswith(XMP):
            xmp = _turned_xmp(body, tag)
            out.append(b"\xff\xe1" + (len(xmp) + 2).to_bytes(2, "big") + xmp)
        else:
            out.append(jpeg[at:at + 2 + size])
        at += 2 + size
    if not seen:
        return None
    return b"".join(out + [jpeg[at:]])


def _set_orientation(tiff: bytearray, tag: int) -> bool:
    """The orientation tag of a TIFF header, in place. False if there is no such tag, or it holds something else."""
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return False
    order = "<" if tiff[:2] == b"II" else ">"
    first, = struct.unpack_from(order + "I", tiff, 4)
    if struct.unpack_from(order + "H", tiff, 2)[0] != 42 or first + 2 > len(tiff):
        return False
    for i in range(struct.unpack_from(order + "H", tiff, first)[0]):
        entry = first + 2 + 12 * i
        if entry + 12 > len(tiff):
            return False
        tag_id, kind, count = struct.unpack_from(order + "HHI", tiff, entry)
        if tag_id == ORIENTATION:
            if kind == 3 and count == 1:
                struct.pack_into(order + "H", tiff, entry + 8, tag)
                return True
            if kind == 4 and count == 1:
                struct.pack_into(order + "I", tiff, entry + 8, tag)
                return True
            return False
    return False


def _turned_xmp(body: bytes, tag: int) -> bytes:
    """The XMP with its orientation set to `tag`, the way `_upright` sets it to 1."""
    return re.sub(rb'(tiff:Orientation(?:="|>))[1-8]', lambda m: m.group(1) + str(tag).encode(), body)


def carry(source: bytes, copy: bytes, width: int, height: int) -> bytes | None:
    """`copy` with the Exif of `source`, marked as upright and with its new size, and with its keywords and captions.
    None if there is nothing usable to carry."""
    if source[:8] == copy[:8] == PNG:
        return _carry_png(source, copy, width, height)
    if copy[:2] != b"\xff\xd8":
        return None
    found, kept = find(source), _words(source)
    try:
        exif = _adjusted(bytearray(found), width, height) if found else b""
    except (struct.error, KeyError):            # damaged; better none than wrong
        exif = b""
    if exif:
        kept.insert(0, (0xE1, exif))
    if not kept:
        return None
    return copy[:2] + b"".join(b"\xff" + bytes([kind]) + (len(x) + 2).to_bytes(2, "big") + x for kind, x in kept) + copy[2:]


def _upright(xmp: bytes) -> bytes:
    """The picture has been turned, and no film follows it any more."""
    xmp = re.sub(rb'(tiff:Orientation(?:="|>))[2-8]', rb"\g<1>1", xmp)
    return re.sub(rb'(G?Camera:(?:MotionPhoto|MicroVideo)(?:="|>))1', rb"\g<1>0", xmp)


def _words(jpeg: bytes) -> list[tuple[int, bytes]]:
    """The segments with keywords and captions: XMP and IPTC."""
    out, at = [], 2
    while jpeg[:2] == b"\xff\xd8" and at + 4 <= len(jpeg) and jpeg[at] == 0xFF and jpeg[at + 1] != 0xDA:
        size = int.from_bytes(jpeg[at + 2:at + 4], "big")
        body = jpeg[at + 4:at + 2 + size]
        if jpeg[at + 1] == 0xE1 and body.startswith(XMP):
            out.append((0xE1, _upright(body)))
        elif jpeg[at + 1] == 0xED:
            out.append((0xED, body))
        at += 2 + size
    return out


def _carry_png(source: bytes, copy: bytes, width: int, height: int) -> bytes | None:
    kept, at = b"", 8
    while at + 12 <= len(source):
        size, kind = struct.unpack_from(">I4s", source, at)
        body = source[at + 8:at + 8 + size]
        at += 12 + size
        if kind == b"eXIf":
            try:
                body = bytes(_adjusted(bytearray(b"Exif\0\0" + body), width, height)[6:])
            except (struct.error, KeyError):
                continue
        elif kind == b"iTXt":
            body = _upright(body)
        elif kind not in (b"tEXt", b"zTXt"):
            continue
        kept += struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    after = 8 + 12 + 13                         # the first chunk always has the same size
    return copy[:after] + kept + copy[after:] if kept else None


def _adjusted(exif: bytearray, width: int, height: int) -> bytes:
    base = 6                                    # offsets count from the TIFF header
    order = {b"II": "<", b"MM": ">"}[bytes(exif[base:base + 2])]

    def walk(offset: int, wanted: dict[int, int]) -> tuple[int, int]:
        """Overwrite the wanted tags; returns (position of the link to the next list, Exif list)."""
        n, = struct.unpack_from(order + "H", exif, base + offset)
        inner = 0
        for i in range(n):
            entry = base + offset + 2 + 12 * i
            tag, kind = struct.unpack_from(order + "HH", exif, entry)
            if tag in wanted:
                struct.pack_into(order + ("H" if kind == 3 else "I"), exif, entry + 8, wanted[tag])
            elif tag == EXIF_IFD:
                inner, = struct.unpack_from(order + "I", exif, entry + 8)
        return base + offset + 2 + 12 * n, inner

    first, = struct.unpack_from(order + "I", exif, base + 4)
    link, inner = walk(first, {ORIENTATION: 1})
    struct.pack_into(order + "I", exif, link, 0)        # drop the thumbnail: it shows the unedited picture
    if inner:
        walk(inner, {PIXEL_WIDTH: width, PIXEL_HEIGHT: height})
    return bytes(exif)
