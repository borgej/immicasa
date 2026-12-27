"""Labels: how they are written, found while typing, and sent to Immich beside a picture."""

from __future__ import annotations

from collections.abc import Iterable
from xml.sax.saxutils import escape

from core.people import key, tidy


def parts(value: str) -> list[str]:
    return [p for p in map(tidy, value.split("/")) if p]


def settle(value: str, known: Iterable[str]) -> str:
    """The label as it is spelled already, level by level: "ferie/roma" goes under an existing «Ferie»."""
    spelled: dict[str, str] = {}
    for label in known:
        path = label.split("/")
        for n in range(1, len(path) + 1):
            whole = "/".join(path[:n])
            if n == len(path):
                spelled[key(whole)] = whole
            else:
                spelled.setdefault(key(whole), whole)
    out = ""
    for part in parts(value):
        out = f"{out}/{part}" if out else part
        out = spelled.get(key(out), out)
    return out


def rank(value: str, text: str) -> int | None:
    """How well a label or name answers what is typed; the lowest is best, None is not at all."""
    value, text = key(value), key(text)
    if text not in value:
        return None
    if value == text:
        return 0
    if value.rsplit("/", 1)[-1].startswith(text):
        return 1
    if value.startswith(text):
        return 2
    return 3 if any(w.startswith(text) for w in value.replace("/", " ").replace("-", " ").split()) else 4


def legal(text: str) -> str:
    """Without the signs XML cannot hold."""
    return "".join(c for c in text if c in "\t\n" or " " <= c <= "\ud7ff" or "\ue000" <= c <= "\ufffd" or c >= "\U00010000")


def _angle(value: float, sides: str) -> str:
    """As XMP writes it: 69,39.000000N."""
    minutes = round(abs(value) * 60, 6)
    return f"{int(minutes // 60)},{minutes % 60:.6f}{sides[value < 0]}"


def sidecar(labels: list[str], caption: str | None = None, spot: tuple[float, float] | None = None,
            moment: str | None = None) -> bytes:
    """An XMP file for Immich. Labels from the first field it looks for; it reads / as levels there."""
    tags = "".join(f"<rdf:li>{escape(legal(x))}</rdf:li>" for x in labels)
    inner = f"<digiKam:TagsList><rdf:Seq>{tags}</rdf:Seq></digiKam:TagsList>" if labels else ""
    if caption is not None:
        text = f'<rdf:Alt><rdf:li xml:lang="x-default">{escape(legal(caption))}</rdf:li></rdf:Alt>'
        inner += (f"<tiff:ImageDescription>{text}</tiff:ImageDescription>"      # Immich looks here first
                  f"<dc:description>{text}</dc:description>")
    if spot:
        inner += (f"<exif:GPSLatitude>{_angle(spot[0], 'NS')}</exif:GPSLatitude>"
                  f"<exif:GPSLongitude>{_angle(spot[1], 'EW')}</exif:GPSLongitude>")
    if moment:                                  # without a time zone, as cameras write it
        inner += f"<exif:DateTimeOriginal>{escape(moment)}</exif:DateTimeOriginal>"
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
            'xmlns:digiKam="http://www.digikam.org/ns/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:tiff="http://ns.adobe.com/tiff/1.0/" xmlns:exif="http://ns.adobe.com/exif/1.0/">'
            f'{inner}</rdf:Description></rdf:RDF></x:xmpmeta>\n<?xpacket end="w"?>').encode("utf-8")
