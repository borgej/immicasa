"""Everything the Exif part of a picture says, tag by tag, and changes to it. Nothing that is there is moved: cameras keep notes that
count from the start, so new and longer values go to the end. Qt-free."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from core import exif, inscribe
from core.language import tr
from core.metadata import SIZES

BYTE, ASCII, SHORT, LONG, RATIO, RAW, SIGNED, SIGNED_RATIO = 1, 2, 3, 4, 5, 7, 9, 10
PACKED = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I"}
MAIN, CAMERA, PLACE = 0, 0x8769, 0x8825        # the lists: the picture, and the two it points to
EMPTY = b"II*\0\x08\0\0\0\0\0\0\0\0\0"
SHOWN = 32                                      # numbers in one value; those with more are tables only the camera understands
_KINDS = {"B": BYTE, "A": ASCII, "S": SHORT, "L": LONG, "R": RATIO, "U": RAW, "Q": SIGNED_RATIO}


def _named(said: str) -> dict[int, tuple[str, int, int]]:
    out = {}
    for word in said.split():
        number, name, kind = word.split(":")
        out[int(number, 16)] = name, _KINDS[kind[0]], int(kind[1:] or 1)
    return out


KNOWN = {MAIN: _named("""10E:ImageDescription:A 10F:Make:A 110:Model:A 112:Orientation:S 11A:XResolution:R 11B:YResolution:R 128:ResolutionUnit:S
 131:Software:A 132:DateTime:A 13B:Artist:A 13C:HostComputer:A 13E:WhitePoint:R2 13F:PrimaryChromaticities:R6 211:YCbCrCoefficients:R3
 213:YCbCrPositioning:S 214:ReferenceBlackWhite:R6 4746:Rating:S 4749:RatingPercent:S 8298:Copyright:A 9C9B:XPTitle:B 9C9C:XPComment:B
 9C9D:XPAuthor:B 9C9E:XPKeywords:B 9C9F:XPSubject:B"""),
         CAMERA: _named("""829A:ExposureTime:R 829D:FNumber:R 8822:ExposureProgram:S 8824:SpectralSensitivity:A 8827:PhotographicSensitivity:S
 8830:SensitivityType:S 8831:StandardOutputSensitivity:L 8832:RecommendedExposureIndex:L 8833:ISOSpeed:L 9000:ExifVersion:U4 9003:DateTimeOriginal:A
 9004:DateTimeDigitized:A 9010:OffsetTime:A 9011:OffsetTimeOriginal:A 9012:OffsetTimeDigitized:A 9101:ComponentsConfiguration:U4
 9102:CompressedBitsPerPixel:R 9201:ShutterSpeedValue:Q 9202:ApertureValue:R 9203:BrightnessValue:Q 9204:ExposureBiasValue:Q 9205:MaxApertureValue:R
 9206:SubjectDistance:R 9207:MeteringMode:S 9208:LightSource:S 9209:Flash:S 920A:FocalLength:R 9214:SubjectArea:S4 9286:UserComment:U
 9290:SubSecTime:A 9291:SubSecTimeOriginal:A 9292:SubSecTimeDigitized:A 9400:Temperature:Q 9401:Humidity:R 9402:Pressure:R 9403:WaterDepth:Q
 9404:Acceleration:R 9405:CameraElevationAngle:Q A000:FlashpixVersion:U4 A001:ColorSpace:S A002:PixelXDimension:L A003:PixelYDimension:L
 A004:RelatedSoundFile:A A20B:FlashEnergy:R A20E:FocalPlaneXResolution:R A20F:FocalPlaneYResolution:R A210:FocalPlaneResolutionUnit:S
 A214:SubjectLocation:S2 A215:ExposureIndex:R A217:SensingMethod:S A300:FileSource:U A301:SceneType:U A401:CustomRendered:S A402:ExposureMode:S
 A403:WhiteBalance:S A404:DigitalZoomRatio:R A405:FocalLengthIn35mmFilm:S A406:SceneCaptureType:S A407:GainControl:S A408:Contrast:S A409:Saturation:S
 A40A:Sharpness:S A40C:SubjectDistanceRange:S A420:ImageUniqueID:A A430:CameraOwnerName:A A431:BodySerialNumber:A A432:LensSpecification:R4
 A433:LensMake:A A434:LensModel:A A435:LensSerialNumber:A A460:CompositeImage:S A500:Gamma:R"""),
         PLACE: _named("""0:GPSVersionID:B4 1:GPSLatitudeRef:A 2:GPSLatitude:R3 3:GPSLongitudeRef:A 4:GPSLongitude:R3 5:GPSAltitudeRef:B 6:GPSAltitude:R
 7:GPSTimeStamp:R3 8:GPSSatellites:A 9:GPSStatus:A A:GPSMeasureMode:A B:GPSDOP:R C:GPSSpeedRef:A D:GPSSpeed:R E:GPSTrackRef:A F:GPSTrack:R
 10:GPSImgDirectionRef:A 11:GPSImgDirection:R 12:GPSMapDatum:A 13:GPSDestLatitudeRef:A 14:GPSDestLatitude:R3 15:GPSDestLongitudeRef:A
 16:GPSDestLongitude:R3 17:GPSDestBearingRef:A 18:GPSDestBearing:R 19:GPSDestDistanceRef:A 1A:GPSDestDistance:R 1B:GPSProcessingMethod:U
 1C:GPSAreaInformation:U 1D:GPSDateStamp:A 1E:GPSDifferential:S 1F:GPSHPositioningError:R""")}
# About how the file is laid out, or notes only the maker of the camera understands. A change would do harm.
FIXED = {MAIN: {0x100: "ImageWidth", 0x101: "ImageLength", 0x102: "BitsPerSample", 0x103: "Compression", 0x106: "PhotometricInterpretation",
                0x111: "StripOffsets", 0x115: "SamplesPerPixel", 0x116: "RowsPerStrip", 0x117: "StripByteCounts", 0x11C: "PlanarConfiguration",
                0x14A: "SubIFDs", 0x2BC: "XMP", 0x83BB: "IPTC", 0x8649: "Photoshop", 0x8773: "ICCProfile", 0xC4A5: "PrintImageMatching"},
         CAMERA: {0x927C: "MakerNote", 0xA005: "InteroperabilityIFD", 0xA302: "CFAPattern", 0xA40B: "DeviceSettingDescription"}, PLACE: {}}
POINTERS = (CAMERA, PLACE)
CAPTION, KEYWORDS = 0x10E, 0x9C9E
TAKEN, SPOT = 0x9003, (1, 2, 3, 4)                # the date, and the latitude and longitude, that the library goes by
DATES, OFFSETS, WINDOWS = {0x132, 0x9003, 0x9004}, {0x9010, 0x9011, 0x9012}, range(0x9C9B, 0x9CA0)
COMMENTS = {(CAMERA, 0x9286), (PLACE, 0x1B), (PLACE, 0x1C)}
# The same said once more in XMP, under another name than in Exif, and in IPTC
XAP, SHOP = "{http://ns.adobe.com/xap/1.0/}", "{http://ns.adobe.com/photoshop/1.0/}"
DC, AUX = "{http://purl.org/dc/elements/1.1/}", "{http://ns.adobe.com/exif/1.0/aux/}"
EXIF, EXIF_NEW, TIFF = "{http://ns.adobe.com/exif/1.0/}", "{http://cipa.jp/exif/1.0/}", "{http://ns.adobe.com/tiff/1.0/}"
ALSO = {(MAIN, 0x132): [XAP + "ModifyDate"], (MAIN, 0x131): [XAP + "CreatorTool"], (MAIN, 0x13B): [DC + "creator"], (MAIN, 0x8298): [DC + "rights"],
        (MAIN, 0x4746): [XAP + "Rating"], (CAMERA, 0x9003): [SHOP + "DateCreated"], (CAMERA, 0x9004): [XAP + "CreateDate"],
        (CAMERA, 0x8827): [EXIF + "ISOSpeedRatings"], (CAMERA, 0xA434): [AUX + "Lens"], (CAMERA, 0xA431): [AUX + "SerialNumber"],
        (CAMERA, 0xA435): [AUX + "LensSerialNumber"], (CAMERA, 0xA430): [AUX + "OwnerName"], (PLACE, 1): [EXIF + "GPSLatitude"],
        (PLACE, 3): [EXIF + "GPSLongitude"], (PLACE, 0x1D): [EXIF + "GPSTimeStamp"]}
WORDS = {(MAIN, 0x13B): [80], (MAIN, 0x8298): [116], (CAMERA, 0x9003): [55, 60], (CAMERA, 0x9004): [62, 63]}
SIDES = {1: "NS", 3: "EW", 0x13: "NS", 0x15: "EW"}


@dataclass
class Tag:
    part: int                                   # MAIN, CAMERA or PLACE
    number: int
    name: str
    text: str
    fixed: bool = False                         # only to be seen
    kind: int = 0                               # as it is in the file; 0 when it is not there
    count: int = 0

    @property
    def key(self) -> tuple[int, int]:
        return self.part, self.number


def block(data: bytes) -> bytes | None:
    """The Exif of a file, from its TIFF header on."""
    if data[:2] == b"\xff\xd8":
        found = exif.find(data)
        return found[6:] if found else None
    if data[:4] in (b"II*\0", b"MM\0*"):        # TIFF, and most kinds of raw
        return data
    if data[:8] == exif.PNG:
        at = 8
        while at + 12 <= len(data):
            size, kind = struct.unpack_from(">I4s", data, at)
            if kind == b"eXIf":
                return data[at + 8:at + 8 + size]
            at += 12 + size
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        at = 12
        while at + 8 <= len(data):
            kind, size = struct.unpack_from("<4sI", data, at)
            if kind == b"EXIF":
                return data[at + 8:at + 8 + size].removeprefix(b"Exif\0\0")
            at += 8 + size + size % 2
        return None
    if data[4:8] == b"ftyp" and (m := re.search(rb"Exif\0\0(?=II\*\0|MM\0\*)", data)):
        return data[m.end():]
    return None


def every(data: bytes) -> list[Tag]:
    """All the tags in the file, in its own order. A damaged part is left out."""
    tiff, out = block(data), []
    if not tiff:
        return out
    for part in (MAIN, *POINTERS):
        try:
            order, _first, entries, _after = _list(tiff, part)
        except (struct.error, KeyError):
            continue
        for number, kind, count, where in entries:
            if part == MAIN and number in POINTERS:
                continue
            name = KNOWN[part].get(number, (FIXED[part].get(number) or f"0x{number:04X}",))[0]
            raw = tiff[where:where + SIZES.get(kind, 0) * count]
            text = _text(part, number, kind, count, raw, order)
            out.append(Tag(part, number, name, tr("{n} byte", n=len(raw)) if text is None else text,
                           text is None or number in FIXED[part] or number == KEYWORDS or not SIZES.get(kind), kind, count))
    return out


def missing(there: list[Tag]) -> list[Tag]:
    """Those the standard has that the picture has not."""
    have = {t.key for t in there}
    return [Tag(part, n, name, "") for part, known in KNOWN.items() for n, (name, _k, _c) in known.items() if (part, n) not in have and n != KEYWORDS]


def check(tag: Tag, text: str) -> None:
    """ValueError, with why, when it cannot have this value."""
    kind, count = (tag.kind, tag.count) if tag.kind else KNOWN[tag.part][tag.number][1:]
    _raw(tag.part, tag.number, kind, count, text, "<")


def changed(data: bytes, wanted: dict[tuple[int, int], str | None]) -> bytes:
    """The file with these values; None takes a tag away. The caption is changed everywhere it is written. For the others, what XMP and
    IPTC say about the same goes: it is no longer true, and what is taken away is not to be left there."""
    wanted = dict(wanted)
    if (MAIN, CAPTION) in wanted:
        data = inscribe.words(data, None, wanted.pop((MAIN, CAPTION)) or "")
    if not wanted:
        return data
    names = [ns + KNOWN[p][n][0] for p, n in wanted if n in KNOWN[p] for ns in ((TIFF,) if p == MAIN else (EXIF, EXIF_NEW))]
    names += [name for key in wanted for name in ALSO.get(key, ())]
    data = inscribe.forget(data, names, [kind for key in wanted for kind in WORDS.get(key, ())])
    return inscribe.exif(data, lambda tiff: _changed(tiff or EMPTY, wanted))


def _changed(tiff: bytes, wanted: dict) -> bytes:
    try:
        for part in (*POINTERS, MAIN):
            if mine := {n: text for (p, n), text in wanted.items() if p == part}:
                tiff = _rewritten(tiff, part, mine)
        return tiff
    except (struct.error, KeyError) as exc:
        raise inscribe.Unfit("damaged Exif") from exc


def _list(tiff: bytes, part: int) -> tuple[str, int, list[tuple[int, int, int, int]], bytes]:
    """The byte order, where the list begins (0: there is none), (number, kind, count, where the value lies), and what follows the list."""
    order = {b"II": "<", b"MM": ">"}[tiff[:2]]
    first, = struct.unpack_from(order + "I", tiff, 4)
    if part != MAIN:
        _o, _f, main, _a = _list(tiff, MAIN)
        first = next((struct.unpack_from(order + "I", tiff, where)[0] for number, _k, _c, where in main if number == part), 0)
        if not first:
            return order, 0, [], b"\0\0\0\0"
    return order, first, *_lines(tiff, order, first)


def _lines(tiff: bytes, order: str, first: int) -> tuple[list[tuple[int, int, int, int]], bytes]:
    entries = []
    n, = struct.unpack_from(order + "H", tiff, first)
    for i in range(n):
        at = first + 2 + 12 * i
        number, kind, count = struct.unpack_from(order + "HHI", tiff, at)
        size = SIZES.get(kind, 0) * count
        where = at + 8 if size <= 4 else struct.unpack_from(order + "I", tiff, at + 8)[0]
        entries.append((number, kind, count, where))
    after = tiff[first + 2 + 12 * n:first + 6 + 12 * n].ljust(4, b"\0")
    return entries, after


def _rewritten(tiff: bytes, part: int, wanted: dict[int, str | None]) -> bytes:
    order, first, entries, after = _list(tiff, part)
    if not first and all(text is None for text in wanted.values()):
        return tiff
    out = bytearray(tiff)
    lines = {number: tiff[first + 2 + 12 * i:first + 14 + 12 * i] for i, (number, *_rest) in enumerate(entries)}
    if len(lines) != len(entries):
        raise inscribe.Unfit("the same tag twice")
    kinds = {number: (kind, count) for number, kind, count, _where in entries}
    used = {(p, number): (where, SIZES.get(kind, 0) * count) for p in (MAIN, *POINTERS) for number, kind, count, where in _list(tiff, p)[2]}
    small, = struct.unpack(order + "I", _list(tiff, MAIN)[3])
    if small:                                   # what is said about the thumbnail may lie in the same place
        try:
            used |= {(-1, number): (where, SIZES.get(kind, 0) * count) for number, kind, count, where in _lines(tiff, order, small)[0]}
        except struct.error:
            pass
    room = {}                                   # where the old values were, which nobody uses any more

    def end() -> int:
        out.extend(b"\0" * (len(out) % 2))
        return len(out)
    for number, kind, count, where in entries:
        if number in wanted and (size := SIZES.get(kind, 0) * count) > 4:
            if inscribe.wipe(out, where, size, [at for key, at in used.items() if key != (part, number)]):
                room[number] = where, size
    for number, text in wanted.items():
        if text is None:
            lines.pop(number, None)
            continue
        kind, count = kinds.get(number) or KNOWN[part][number][1:]
        raw = _raw(part, number, kind, count, text, order)
        where, size = room.get(number, (0, 0))
        if 4 < len(raw) <= size:
            value = struct.pack(order + "I", where)
            out[where:where + len(raw)] = raw
        elif len(raw) > 4:
            value = struct.pack(order + "I", end())
            out += raw
        else:
            value = raw.ljust(4, b"\0")
        lines[number] = struct.pack(order + "HHI", number, kind, len(raw) // SIZES[kind]) + value
    body = struct.pack(order + "H", len(lines)) + b"".join(lines[n] for n in sorted(lines)) + after
    if first and len(lines) == len(entries):
        out[first:first + len(body)] = body
        return bytes(out)
    if first:
        out[first:first + 2 + 12 * len(entries)] = bytes(2 + 12 * len(entries))
    start = end()                               # the list has another length now, so it goes to the end
    out += body
    if part == MAIN:
        struct.pack_into(order + "I", out, 4, start)
        return bytes(out)
    return _pointed(bytes(out), part, start)


def _pointed(tiff: bytes, part: int, start: int) -> bytes:
    """The main list with where another one begins."""
    order, first, entries, after = _list(tiff, MAIN)
    out = bytearray(tiff)
    for number, _kind, _count, where in entries:
        if number == part:
            struct.pack_into(order + "I", out, where, start)
            return bytes(out)
    lines = [bytes(tiff[first + 2 + 12 * i:first + 14 + 12 * i]) for i in range(len(entries))] + [struct.pack(order + "HHII", part, LONG, 1, start)]
    lines.sort(key=lambda line: struct.unpack_from(order + "H", line)[0])
    out += b"\0" * (len(out) % 2)
    struct.pack_into(order + "I", out, 4, len(out))
    return bytes(out) + struct.pack(order + "H", len(lines)) + b"".join(lines) + after


# ---- values as words
def _text(part: int, number: int, kind: int, count: int, raw: bytes, order: str) -> str | None:
    """None: not something to read."""
    if not raw or len(raw) < SIZES.get(kind, 0) * count:
        return "" if kind == ASCII else None
    if kind == ASCII:
        return raw.rstrip(b"\0").decode("utf-8", "replace").replace("\0", " ").strip()
    if part == MAIN and number in WINDOWS:
        return raw.decode("utf-16-le", "replace").rstrip("\0")
    if (part, number) in COMMENTS:
        code, body = raw[:8].rstrip(b"\0 "), raw[8:]
        if code == b"UNICODE":
            return body.decode("utf-16-le" if order == "<" else "utf-16-be", "replace").strip("\0 ")
        return body.decode("utf-8", "replace").strip("\0 ") if code in (b"", b"ASCII") else None
    if count > SHOWN and kind != RAW:
        return None
    if kind == RAW:
        if len(raw) > 1 and all(32 <= b < 127 for b in raw.rstrip(b"\0")) and raw.strip(b"\0"):
            return raw.rstrip(b"\0").decode("ascii")
        return " ".join(map(str, raw)) if len(raw) <= 8 else None
    if kind in (RATIO, SIGNED_RATIO):
        numbers = struct.unpack(f"{order}{2 * count}{'I' if kind == RATIO else 'i'}", raw)
        return " ".join(map(_ratio, numbers[::2], numbers[1::2]))
    return " ".join(f"{n:g}" if kind in (11, 12) else str(n) for n in struct.unpack(f"{order}{count}{PACKED[kind]}", raw))


def _ratio(a: int, b: int) -> str:
    if not b:
        return f"{a}/0"
    f = Fraction(a, b)
    if f.denominator == 1:
        return str(f.numerator)
    if abs(f.numerator) == 1 and f.denominator > 3 and f.denominator != 10:
        return f"{f.numerator}/{f.denominator}"          # an exposure of 1/250
    said = f"{a / b:.10f}".rstrip("0")
    return said if Fraction(said) == f else f"{a}/{b}"


def _raw(part: int, number: int, kind: int, count: int, text: str, order: str) -> bytes:
    """ValueError, in words for the user, when it does not fit."""
    text = text.strip()
    if part != PLACE and number in DATES:
        try:
            if not re.fullmatch(r"\d{4}:\d\d:\d\d \d\d:\d\d:\d\d", text):
                raise ValueError
            datetime.strptime(text, "%Y:%m:%d %H:%M:%S")
        except ValueError:
            raise ValueError(tr("Skriv dato og klokkeslett slik: 2026:12:24 18:30:00")) from None
    if part == CAMERA and number in OFFSETS and not re.fullmatch(r"[+-]\d\d:\d\d", text):
        raise ValueError(tr("Skriv tidssonen slik: +01:00"))
    if part == PLACE and number in SIDES:
        text = text.upper()
        if text not in tuple(SIDES[number]):
            raise ValueError(tr("Skriv {a} eller {b}.", a=SIDES[number][0], b=SIDES[number][1]))
    if kind == ASCII:
        return text.replace("\0", "").encode("utf-8") + b"\0"
    if part == MAIN and number in WINDOWS:
        return text.replace("\0", "").encode("utf-16-le") + b"\0\0"
    if (part, number) in COMMENTS:
        return b"ASCII\0\0\0" + text.encode("ascii") if text.isascii() else b"UNICODE\0" + text.encode("utf-16-le" if order == "<" else "utf-16-be")
    if kind == RAW and count > 1 and re.fullmatch(r"\d{4}", text):
        return text.encode("ascii")             # a version
    words = text.replace(",", ".").split()
    if not words or (count > 1 and len(words) != count and number != 0x9214):
        raise ValueError(many_numbers(count))
    if number == 0x9214 and part == CAMERA and not 2 <= len(words) <= 4:
        raise ValueError(many_numbers(4))
    if count == 1 and len(words) != 1:
        raise ValueError(many_numbers(1))
    if part == MAIN and number == 0x112 and text not in tuple("12345678"):
        raise ValueError(tr("Skriv et tall fra 1 til 8."))
    try:
        if kind in (RATIO, SIGNED_RATIO):
            code, least, most = ("I", 0, 2 ** 32 - 1) if kind == RATIO else ("i", -2 ** 31, 2 ** 31 - 1)
            pairs = []
            for word in words:
                if re.fullmatch(r"-?\d+/\d+", word):
                    a, b = map(int, word.split("/"))
                else:
                    f = Fraction(word)
                    f = f if f.denominator <= 10 ** 6 else f.limit_denominator(10 ** 6)
                    a, b = f.numerator, f.denominator
                if not (least <= a <= most and b <= most):
                    raise ValueError
                pairs += [a, b]
            return struct.pack(f"{order}{len(pairs)}{code}", *pairs)
        if kind == RAW:
            return bytes(int(word) for word in words)
        make = float if kind in (11, 12) else int
        return struct.pack(f"{order}{len(words)}{PACKED[kind]}", *map(make, words))
    except (ValueError, struct.error, ZeroDivisionError, OverflowError):
        raise ValueError(tr("Tallet passer ikke her.")) from None


def many_numbers(n: int) -> str:
    return tr("Skriv ett tall.") if n == 1 else tr("Skriv {n} tall med mellomrom mellom.", n=n)
