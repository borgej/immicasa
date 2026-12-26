"""Drawing edits and light on pictures, and storing the result as a new picture in Immich."""

from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QTransform

from core.language import tr
from core import config, exif, tone
from core.api import ImmichError
from core.edits import FULL, Edits, original_size
from core.problems import explain
from ui.effects import mapped, pixel_format, pixels, with_effect


QImageReader.setAllocationLimit(config.DECODE_MB)
SOLID = QImage.Format.Format_RGB32, QImage.Format.Format_RGB888, QImage.Format.Format_Grayscale8      # drawn on as they are
TURNS = {1: (0, 1), 2: (0, -1), 3: (180, 1), 4: (180, -1), 5: (90, -1), 6: (90, 1), 7: (270, -1), 8: (270, 1)}


def decode(data: bytes) -> QImage:
    """The right way up. Raises ValueError for formats Qt cannot read."""
    image = unpacked(data)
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
    if cropped and e.crop != FULL:
        w, h = image.width(), image.height()
        x, y = round(e.crop[0] * w), round(e.crop[1] * h)
        image = image.copy(x, y, max(1, round(e.crop[2] * w) - x), max(1, round(e.crop[3] * h) - y))
    t = QTransform().rotate(e.angle)
    if e.mirrored:
        t = t * QTransform().scale(-1, 1)
    return turned(image, t)


def straightened(image: QImage, degrees: float) -> QImage:
    """Turned a little, and cropped to the largest frame of the same shape without empty corners."""
    w, h = image.width(), image.height()
    a = math.radians(abs(degrees))
    shrink = 1 / max(math.cos(a) + h / w * math.sin(a), math.cos(a) + w / h * math.sin(a))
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
        image = with_effect(image, t.look, t.strength)
    image.setColorSpace(space)
    return image


def small_pixels(image: QImage) -> bytes:
    """Enough of the picture to count its colours."""
    return pixels(image.scaled(config.SAMPLE, config.SAMPLE, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation))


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


def taken(info: dict) -> str:
    """When the picture was taken according to Immich, as local time with its distance from UTC."""
    utc = (info.get("exifInfo") or {}).get("dateTimeOriginal") or info["fileCreatedAt"]
    utc = datetime.fromisoformat(utc).replace(tzinfo=None)
    local = datetime.fromisoformat(info["localDateTime"]).replace(tzinfo=None)
    minutes = round((local - utc).total_seconds() / 60)
    if abs(minutes) > 14 * 60:                  # not a time zone
        local, minutes = utc, 0
    return local.replace(tzinfo=timezone(timedelta(minutes=minutes))).isoformat(timespec="milliseconds")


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


def save_copy(client, info: dict, edits: Edits, t: tone.Tone) -> Copy:
    """Upload what is on screen as a new picture beside the original."""
    source, data = full_size(client, info)
    image = edited(source, edits)
    image = toned(image, measured(t, image))
    see_through = image.hasAlphaChannel()
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG" if see_through else "JPG", -1 if see_through else config.COPY_QUALITY):
        raise ValueError(tr("Kopien kunne ikke lages."))
    copy = bytes(out)
    carried = exif.carry(data, copy, image.width(), image.height())
    copy = carried or copy
    name = Path(info["originalFileName"]).stem + (tr(" (redigert).png") if see_through else tr(" (redigert).jpg"))
    new, known = client.store_copy(info, name, copy, "image/png" if see_through else "image/jpeg")
    if known and client.asset(new).get("isTrashed"):
        client.restore_assets([new])
        return Copy(name, known=True, binned=True)
    if known:
        return Copy(name, known=True)
    x = info.get("exifInfo") or {}
    details = {"description": x["description"]} if x.get("description") else {}
    details["dateTimeOriginal"] = taken(info)    # date and place may have been corrected in Immich
    if x.get("latitude") is not None and x.get("longitude") is not None:
        details |= {"latitude": x["latitude"], "longitude": x["longitude"]}
    try:
        client.copy_details(info["id"], new)
        client.update_assets([new], **details)
    except ImmichError as exc:                  # the picture itself is safe, so this is not a failure
        return Copy(name, lacks=explain(exc))
    return Copy(name)
