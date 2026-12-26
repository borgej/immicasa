"""Carry the camera data of a JPEG over to an edited copy of it. Qt-free."""

from __future__ import annotations

import struct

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


def carry(source: bytes, copy: bytes, width: int, height: int) -> bytes | None:
    """`copy` with the Exif of `source`, marked as upright and with its new size.
    None if there is nothing usable to carry."""
    found = find(source)
    if not found or copy[:2] != b"\xff\xd8":
        return None
    try:
        exif = _adjusted(bytearray(found), width, height)
    except (struct.error, KeyError):            # damaged; better none than wrong
        return None
    return copy[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + copy[2:]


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
