"""Drawing edits and light on pictures, and saving the result as a new picture or in the place of the old one."""

from __future__ import annotations

import contextlib
import math
import struct
import tempfile
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRect, QRectF, QResource, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QTransform

from core.language import tr
from core import alike, config, exif, tone
from core.api import ImmichError, taken
from core.edits import FULL, Edits, original_size
from core.problems import explain
from ui.drawing import drawn
from ui.effects import FRAMED, mapped, pixel_format, pixels, with_effect
from ui.letters import laid, lettered
from ui.mend import mended
from ui.sheet import laid_on, seen_opening


QImageReader.setAllocationLimit(config.DECODE_MB)
SOLID = QImage.Format.Format_RGB32, QImage.Format.Format_RGB888, QImage.Format.Format_Grayscale8      # drawn on as they are
TURNS = {1: (0, 1), 2: (0, -1), 3: (180, 1), 4: (180, -1), 5: (90, -1), 6: (90, 1), 7: (270, -1), 8: (270, 1)}


def decode(data: bytes, unpack=None) -> QImage:
    """The right way up. Raises ValueError for formats Qt cannot read."""
    image = (unpack or unpacked)(data)
    if image.isNull():
        raise ValueError(tr("ukjent bildeformat"))
    angle, mirror = TURNS[exif.orientation(data)]
    if angle or mirror < 0:
        image = turned(image, QTransform().rotate(angle) * QTransform().scale(mirror, 1))
    return image


def unpacked(data: bytes) -> QImage:
    """By way of a file. QImage.fromData keeps Python's lock until it is done, so the window stands still meanwhile. Worse, it
    waits with it for Qt's own lock on picture formats, and a thread that has that one may be waiting for Python: then
    everything stops for good. A QImageReader that reads from a file waits without Python's lock. ValueError if there is no room."""
    if not data:
        return QImage()
    image = None
    try:
        with tempfile.NamedTemporaryFile(prefix="ImmiCasa-", delete_on_close=False) as fh:
            fh.write(data)
            fh.close()
            image = in_file(fh.name)
    except OSError as exc:                      # the disk is full; or another program has the file open, and it stays behind
        if image is None:                       # no other way: a QBuffer needs Python while Qt has its lock, and stops everything too
            raise ValueError(tr("det er ikke plass til midlertidige filer på disken")) from exc
    return image


def in_memory(data: bytes) -> QImage:
    """For what must never be on the disk. The picture is made a resource in Qt, laid out as rcc does it: Qt then reads it without
    Python, so it does not stop as described above."""
    if not data:
        return QImage()
    name, code = uuid.uuid4().hex, 0
    for letter in name:                         # how Qt finds a name
        code = (code << 4) + ord(letter)
        code = (code ^ (code & 0xF0000000) >> 23) & 0x0FFFFFFF
    names = struct.pack(">HI", len(name), code) + name.encode("utf-16-be")
    tree = struct.pack(">IHII", 0, 2, 1, 1) + struct.pack(">IHHHI", 0, 0, 0, 1, 0)       # a folder with one file in it
    whole = b"qres" + struct.pack(">4I", 1, 20, 20 + len(tree) + len(names), 20 + len(tree)) + tree + names + struct.pack(">I", len(data)) + data
    if not QResource.registerResourceData(whole, "/" + name):
        return QImage()
    try:
        return in_file(f":/{name}/{name}")
    finally:
        QResource.unregisterResourceData(whole, "/" + name)


def in_file(path: str) -> QImage:
    """As it is, whatever the file is called. The file is free again afterwards."""
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    return reader.read()


def reduced(path: str, side: int) -> QImage:
    """No larger than needed to fill a square with this side, the right way up. Empty if Qt cannot read it. Qt takes a photo
    down in size while it reads it, and several times faster than afterwards."""
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    full = reader.size()
    if max(full.width(), full.height()) > side * 1.5:
        reader.setScaledSize(full.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio).expandedTo(QSize(1, 1)))
    return reader.read()


def turned(image: QImage, t: QTransform) -> QImage:
    """By a quarter turn or more, or mirrored. In strips, for Python's lock is held for as long as each of them takes."""
    w, h = image.width(), image.height()
    rows = max(1, config.PIXELS_AT_ONCE // max(1, w))
    if t.isIdentity() or rows >= h or image.format() not in SOLID:
        out = image.transformed(t)              # Qt makes room for see-through corners when it both turns and mirrors
        if out.format() == image.format() or image.hasAlphaChannel():
            return out
        return out.convertToFormat(QImage.Format.Format_RGB32 if image.colorCount() else image.format())
    whole = QImage.trueMatrix(t, w, h)
    out = QImage(whole.mapRect(QRect(0, 0, w, h)).size(), image.format())
    out.setColorSpace(image.colorSpace())
    out.setDotsPerMeterX(image.dotsPerMeterX())
    out.setDotsPerMeterY(image.dotsPerMeterY())
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    for y in range(0, h, rows):
        strip = QRect(0, y, w, min(rows, h - y))
        p.drawImage(whole.mapRect(strip).topLeft(), image.copy(strip).transformed(t))
    p.end()
    return out


def moves(data: bytes) -> bool:
    """An animation, and not just a picture in the same format."""
    if data[:4] == b"RIFF":
        return b"ANIM" in data[12:64]
    return data[:3] == b"GIF" and data.count(b"\x21\xf9\x04") > 1


def edited(image: QImage, e: Edits, cropped: bool = True) -> QImage:
    image = mended(image, e.mends)
    if cropped and e.crop != FULL:
        w, h = image.width(), image.height()
        x, y = round(e.crop[0] * w), round(e.crop[1] * h)
        image = image.copy(x, y, max(1, round(e.crop[2] * w) - x), max(1, round(e.crop[3] * h) - y))
    t = QTransform().rotate(e.angle)
    if e.mirrored:
        t = t * QTransform().scale(-1, 1)
    return turned(image, t)


def level_shrink(w: int, h: int, degrees: float) -> float:
    a = math.radians(abs(degrees))
    return 1 / max(math.cos(a) + h / w * math.sin(a), math.cos(a) + w / h * math.sin(a))


def straightened(image: QImage, degrees: float) -> QImage:
    """Turned a little, and cropped to the largest frame of the same shape without empty corners."""
    w, h = image.width(), image.height()
    shrink = level_shrink(w, h, degrees)
    out = QImage(max(1, int(w * shrink)), max(1, int(h * shrink)), pixel_format(image))
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.translate(out.width() / 2, out.height() / 2)
    p.rotate(degrees)
    p.drawImage(QPointF(-w / 2, -h / 2), image)
    p.end()
    out.setColorSpace(image.colorSpace())
    return out


def toned(image: QImage, t: tone.Tone, straighten: bool = True) -> QImage:
    if t.straighten and straighten:
        image = straightened(image, t.straighten / 100 * config.STRAIGHTEN)
    if replace(t, straighten=0) == tone.Tone():
        return image
    space = image.colorSpace()
    image = mapped(image, t.tables())
    if t.look:
        image = with_effect(image, t.look, t.strength, t.tint, t.spot)
    image.setColorSpace(space)
    return image


def marked(image: QImage, e: Edits, t: tone.Tone) -> QImage:
    """The light, and then what is drawn and written. A frame goes around both. image: cropped and turned."""
    if not (e.texts or e.strokes):
        return toned(image, t)
    framed = t.look in FRAMED
    out = toned(image, replace(t, look="") if framed else t)
    size, degrees = (image.width(), image.height()), t.straighten / 100 * config.STRAIGHTEN
    out = lettered(drawn(out, e, size, degrees), laid(e, size, degrees, (out.width(), out.height())))
    return toned(out, tone.Tone(look=t.look, strength=t.strength, tint=t.tint)) if framed else out


def finished(image: QImage, e: Edits, t: tone.Tone) -> QImage:
    """As it is saved. image: cropped and turned."""
    return laid_on(marked(image, e, t), e.sheet)


def small_pixels(image: QImage) -> bytes:
    """Enough of the picture to count its colours."""
    return pixels(image.scaled(config.SAMPLE, config.SAMPLE, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation))


def small_print(image: QImage) -> bytes | None:
    """What core/alike.py compares pictures by."""
    if image.isNull():
        return None
    small = image.scaled(alike.SIDE, alike.SIDE, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_Grayscale8)
    data, line = bytes(small.constBits()), small.bytesPerLine()
    return b"".join(data[y * line:y * line + alike.SIDE] for y in range(alike.SIDE))


def measured(t: tone.Tone, image: QImage) -> tone.Tone:
    """With what the automatic choice finds in this very picture."""
    return t.with_auto(t.auto, small_pixels(image)) if t.auto and not t.levels else t


def full_size(client, info: dict) -> tuple[QImage, bytes]:
    """The unedited picture in full size, and the file it came from."""
    data = client.original(info["id"])
    try:
        image = decode(data)
    except ValueError:
        image = None
    size = original_size(info)
    if image is None or (image.width() < image.height()) != (size[0] < size[1]):
        try:                                    # HEIC, RAW, turned TIFF: Immich may keep a full-size JPEG of them
            image = decode(client.thumbnail(info["id"], "fullsize", edited=False))
        except (ImmichError, ValueError):
            image = None
        if image is None or image.width() < 0.95 * size[0]:
            if client.is_local:
                raise ValueError(tr("Windows kan ikke vise dette bildet i full størrelse."))
            raise ValueError(tr("Bildet finnes ikke i full størrelse i et format som kan redigeres. Slå på "
                             "bilder i full størrelse i Immich, under Administrasjon og Bildeinnstillinger.")) from None
    return image, data


def largest(client, info: dict, edited: bool) -> QImage:
    """The picture as Immich shows it, with all its pixels. Immich answers a request for the full size with a
    redirect when the original will do, so then the original is what we ask for."""
    if not edited and Path(info["originalFileName"]).suffix.lower() in config.READABLE:
        image, (w, h) = decode(client.original(info["id"])), original_size(info)
        if (image.width() < image.height()) == (w < h):         # not so for a turned WebP or PNG
            return image
    return decode(client.thumbnail(info["id"], "fullsize", edited=edited))


@dataclass(frozen=True)
class Copy:
    """How it went with a new copy. As text: what the user is told."""
    name: str
    known: bool = False                         # there was one just like it from before
    binned: bool = False                        # that one was in the trash, and has been taken back
    lacks: str = ""                             # why the album, star, date and caption did not follow

    def __str__(self) -> str:
        if self.binned:
            return tr("Den samme kopien lå i papirkurven og er hentet tilbake: «{name}».", name=self.name)
        if self.known:
            return tr("Den samme kopien finnes allerede i biblioteket: «{name}».", name=self.name)
        if self.lacks:
            return tr("Lagret «{name}», men album, stjerne, dato eller bildetekst fulgte ikke med: {lacks}", name=self.name, lacks=self.lacks)
        return tr("Lagret som ny kopi: «{name}». Originalen er urørt.", name=self.name)


def mover(size: tuple[int, int], e: Edits, straighten: int):
    """Where a frame in the picture as it was, is in what `finished` makes of it. All in fractions. size: as it was."""
    left, top, right, bottom = e.crop
    w, h = max(1, round(size[0] * (right - left))), max(1, round(size[1] * (bottom - top)))
    if e.angle % 180:
        w, h = h, w
    degrees = straighten / 100 * config.STRAIGHTEN
    a, shrink = math.radians(degrees), level_shrink(w, h, degrees)
    room = seen_opening(QSize(max(1, int(w * shrink)), max(1, int(h * shrink))), e.sheet) if e.sheet else QRectF(0, 0, 1, 1)

    def move(box) -> list[float]:
        (x0, y0), (x1, y1) = e.ahead(box[0], box[1]), e.ahead(box[2], box[3])
        dx, dy = ((x0 + x1) / 2 - 0.5) * w, ((y0 + y1) / 2 - 0.5) * h
        x, y = (dx * math.cos(a) - dy * math.sin(a)) / (w * shrink) + 0.5, (dx * math.sin(a) + dy * math.cos(a)) / (h * shrink) + 0.5
        far, high = abs(x1 - x0) / shrink / 2, abs(y1 - y0) / shrink / 2
        return [room.x() + (x - far) * room.width(), room.y() + (y - high) * room.height(),
                room.x() + (x + far) * room.width(), room.y() + (y + high) * room.height()]
    return move


def _drawn(client, info: dict, edits: Edits, t: tone.Tone, ending: str = "") -> tuple[bytes, str]:
    """What is on screen in full size as a file, and its ending. ending: what it has to be, if that is given."""
    source, data = full_size(client, info)
    if ending and moves(data):
        raise ValueError(only_copy(True))
    if ending and not data.startswith(exif.PNG if ending == ".png" else b"\xff\xd8"):     # what the camera wrote would not follow
        raise ValueError(only_copy())
    image = edited(source, edits)
    image = finished(image, edits, measured(t, image))
    see_through = ending == ".png" if ending else image.hasAlphaChannel()
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG" if see_through else "JPG", -1 if see_through else config.COPY_QUALITY):
        raise ValueError(tr("Bildet kunne ikke lages."))
    made = bytes(out)
    return exif.carry(data, made, image.width(), image.height()) or made, ".png" if see_through else ".jpg"


def only_copy(moving: bool = False) -> str:
    return (tr("Bildet har bevegelse, og kan bare lagres som kopi.") if moving else
            tr("Denne filtypen kan bare lagres som kopi."))


def why_not_over(client, info: dict) -> str:
    """Why a picture with new light, colours or effects cannot take the place of this one. Nothing if it can."""
    ending = Path(info["originalFileName"]).suffix.lower()
    if info.get("livePhotoVideoId") or ending == ".gif":
        return only_copy(True)
    if ending not in config.REPLACED:           # what the camera wrote in the file cannot be carried over
        return only_copy()
    return ""


@dataclass(frozen=True)
class Over:
    """A picture that has been saved over. new: its id now, and what there is to know about it."""
    old: str
    new: str = ""                               # nothing if both are there still
    info: dict = field(default_factory=dict)
    preview: QImage | None = None
    text: str = ""


def _turned_over(client, info: dict, edits: Edits, t: tone.Tone, ending: str) -> bytes | None:
    """A pure quarter turn of a local JPEG needs no redrawn pixel: only the Exif orientation tag changes, so the picture keeps
    all its quality. None if anything else is to change, or the file is no JPEG, or has no orientation tag to set."""
    if (ending != ".jpg" or edits.mirrored or edits.crop != FULL or edits.mends or edits.texts or edits.strokes or
            edits.sheet or t != tone.Tone() or not edits.angle or edits.angle % 90):
        return None
    try:
        data = client.original(info["id"])
    except Exception:                              # no file to turn; the pixel way will say why
        return None
    if not data.startswith(b"\xff\xd8"):
        return None
    angle, mirror = TURNS[exif.orientation(data)]
    fresh = next((tag for tag, am in TURNS.items() if am == ((angle + edits.angle) % 360, mirror)), None)
    return exif.turned(data, fresh) if fresh is not None else None


def save_over(client, info: dict, edits: Edits, t: tone.Tone, show: bool = True) -> Over:
    """Save what is on screen in the place of the picture. On the PC the original is kept beside it, and in Immich it goes
    to the trash when the new one has got all that belongs to it. show: fetch the preview too."""
    if why := why_not_over(client, info):
        raise ValueError(why)
    old = info["id"]
    if client.is_local:
        name = info["originalFileName"]
        ending = ".png" if name.lower().endswith(".png") else ".jpg"
        data = _turned_over(client, info, edits, t, ending)
        if data is None:
            data = _drawn(client, info, edits, t, ending)[0]
        client.replace(old, data, mover(original_size(info), edits, t.straighten))
        now = preview = None
        with contextlib.suppress(Exception):    # it is saved. To say anything else would have it done twice
            now = client.asset(old)
            preview = decode(client.thumbnail(old, "preview")) if show else None
        return Over(old, old, now or info, preview, tr("Lagret. Originalen er tatt vare på."))
    if not client.features().get("trash"):
        raise ValueError(tr("Papirkurven er slått av i Immich, så det gamle bildet ville blitt slettet for godt. Lagre som kopi i stedet."))
    data, ending = _drawn(client, info, edits, t, ".png" if info["originalFileName"].lower().endswith(".png") else ".jpg")
    name = Path(info["originalFileName"]).stem + ending
    new, known = client.store_copy(info, name, data, "image/png" if ending == ".png" else "image/jpeg")
    try:
        if known and client.asset(new).get("isTrashed"):
            client.restore_assets([new])
        preview = _when_drawn(client, new) if show else None
        if new != old:
            _read(client, new)
            _hand_over(client, old, new)
        now = client.asset(new)
        if new != old:
            client.trash_assets([old])
    except ImmichError as exc:                  # nothing is lost: both are there
        return Over(old, text=tr("Lagret «{name}» som et nytt bilde, men det gamle er ikke byttet ut: {why}", name=name, why=explain(exc)))
    return Over(old, new, now, preview, tr("Lagret. Det gamle bildet ligger i papirkurven i Immich."))


def _hand_over(client, old: str, new: str) -> None:
    """All that Immich knows about the old picture, also what was said about it while the new one was on its way."""
    done, given = None, set()
    for _ in range(config.HAND_TRIES):
        info = client.asset(old)
        labels = {tag["value"] for tag in info.get("tags") or []}
        details = _details(info)
        details.setdefault("description", "")
        if info.get("visibility") == "archive":
            details["visibility"] = "archive"
        if (rating := (info.get("exifInfo") or {}).get("rating")) is not None:
            details["rating"] = rating
        if done == (state := (details, labels, info.get("isFavorite"))):
            break
        client.copy_details(old, new, instead=True)
        client.update_assets([new], **details)
        if labels or given:
            client.change_labels([new], sorted(labels), sorted(given - labels))
        done, given = state, labels
        _settled(client, new, info, labels)


def _read(client, asset_id: str) -> None:
    """Wait until Immich has read what is in the new file, or that would be written over what it is told here."""
    end = time.monotonic() + config.DRAWN_WAIT
    while time.monotonic() < end and not all(original_size(client.asset(asset_id))):
        time.sleep(config.DRAWN_ASK)


def _settled(client, asset_id: str, was: dict, labels: set[str]) -> None:
    """Immich puts the date in place a little later, and brings labels back from the file that had been taken off the picture."""
    end, calm = time.monotonic() + config.DRAWN_WAIT, 0
    while calm < 2 and time.monotonic() < end:
        now = client.asset(asset_id)
        if extra := {tag["value"] for tag in now.get("tags") or []} - labels:
            client.change_labels([asset_id], [], sorted(extra))
        calm = 0 if extra or now["localDateTime"][:19] != was["localDateTime"][:19] else calm + 1
        if calm < 2:
            time.sleep(config.DRAWN_ASK)


def _when_drawn(client, asset_id: str) -> QImage | None:
    end = time.monotonic() + config.DRAWN_WAIT
    while time.monotonic() < end:
        try:
            return decode(client.thumbnail(asset_id, "preview"))
        except (ImmichError, ValueError):
            time.sleep(config.DRAWN_ASK)
    return None                                 # it comes later


def _details(info: dict) -> dict:
    """What Immich knows that is not in the file. Date and place may have been corrected there."""
    x = info.get("exifInfo") or {}
    details = {"description": x["description"]} if x.get("description") else {}
    details["dateTimeOriginal"] = taken(info)
    if x.get("latitude") is not None and x.get("longitude") is not None:
        details |= {"latitude": x["latitude"], "longitude": x["longitude"]}
    return details


def save_copy(client, info: dict, edits: Edits, t: tone.Tone) -> Copy:
    """Upload what is on screen as a new picture beside the original."""
    copy, ending = _drawn(client, info, edits, t)
    name = Path(info["originalFileName"]).stem + (tr(" (redigert).png") if ending == ".png" else tr(" (redigert).jpg"))
    new, known = client.store_copy(info, name, copy, "image/png" if ending == ".png" else "image/jpeg")
    if known and client.asset(new).get("isTrashed"):
        client.restore_assets([new])
        return Copy(name, known=True, binned=True)
    if known:
        return Copy(name, known=True)
    try:
        client.copy_details(info["id"], new, **({"move": mover(original_size(info), edits, t.straighten)} if client.is_local else {}))
        client.update_assets([new], **_details(info))
    except ImmichError as exc:                  # the picture itself is safe, so this is not a failure
        return Copy(name, lacks=explain(exc))
    return Copy(name)
