"""Pictures made into another kind of file, in another size, and no larger than wanted."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageWriter, QPainter

from core import config, exif
from core.edits import original_size
from core.language import tr
from ui import render
from ui.batch import Room

JPEG, PNG, WEBP, TIFF = "jpg", "png", "webp", "tif"
LOSSY = (JPEG, WEBP)                            # those a quality and a largest file can be chosen for


@dataclass(frozen=True)
class Shape:
    kind: str = ""                              # as it is
    side: int = 0                               # pixels, the longest side at most. 0: as it is
    quality: int = config.EXPORT_QUALITY
    most: int = 0                               # bytes. 0: no limit
    told: bool = True                           # what the camera wrote, and the place, follow

    @classmethod
    def kept(cls, values: dict) -> Shape:
        """As it was the last time. Values that are damaged, or from another version, are left out."""
        plain = asdict(cls())
        return cls(**{k: v for k, v in values.items() if k in plain and type(v) is type(plain[k])})


def fitted(image: QImage, side: int) -> QImage:
    if not side or max(image.width(), image.height()) <= side:
        return image
    return image.scaled(QSize(side, side), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _plain(image: QImage, white: bool) -> QImage:
    """Without words that were in the file, and on white when the new kind cannot be seen through."""
    if white and image.hasAlphaChannel():
        flat = QImage(image.size(), QImage.Format.Format_RGB32)
        flat.fill(Qt.GlobalColor.white)
        p = QPainter(flat)
        p.drawImage(0, 0, image)
        p.end()
    elif image.textKeys():                      # the same pixels, with as many bits as they had
        flat = QImage(image.constBits(), image.width(), image.height(), image.bytesPerLine(), image.format()).copy()
        if image.colorCount():
            flat.setColorTable(image.colorTable())
    else:
        return image
    flat.setColorSpace(image.colorSpace())
    return flat


def _bytes(image: QImage, shape: Shape, quality: int, source: bytes) -> bytes:
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buffer, QByteArray(shape.kind.encode()))
    if shape.kind in LOSSY:
        writer.setQuality(quality)
    if shape.kind == TIFF:
        writer.setCompression(1)                # LZW: nothing is lost
    if not writer.write(image):
        raise ValueError(tr("Bildet kunne ikke lages."))
    made = bytes(out)
    return shape.told and source and exif.carry(source, made, image.width(), image.height()) or made


def encoded(image: QImage, shape: Shape, source: bytes = b"", stopped=lambda: False) -> bytes:
    """source: the file it came from, for what the camera wrote in it. InterruptedError when nobody wants it any more."""
    image = _plain(fitted(image, shape.side), shape.kind == JPEG)
    if shape.kind not in LOSSY or not shape.most:
        return _bytes(image, shape, shape.quality, source)

    def tried(quality: int) -> bytes:
        if stopped():
            raise InterruptedError
        return _bytes(image, shape, quality, source)
    if shape.told and source:
        words = len(tried(config.EXPORT_LEAST)) - len(_bytes(image, shape, config.EXPORT_LEAST, b""))
        if words > shape.most * config.EXPORT_WORDY:    # the picture matters more than a long history of edits
            source = b""
    while True:
        made = tried(config.EXPORT_BEST)
        if len(made) <= shape.most:
            return made
        low, high, found = config.EXPORT_LEAST, config.EXPORT_BEST, tried(config.EXPORT_LEAST)
        if len(found) <= shape.most:            # the best quality that is small enough
            while high - low > config.EXPORT_STEP:
                middle = (low + high) // 2
                made = tried(middle)
                if len(made) <= shape.most:
                    low, found = middle, made
                else:
                    high = middle
            return found
        smaller = int(max(image.width(), image.height()) * max(0.5, min(0.9, (shape.most / len(found)) ** 0.5)))
        if smaller < 1:
            return found
        image = fitted(image, smaller)          # fewer pixels look better than a poorer quality than this


def picture(client, info: dict, told: bool = True) -> tuple[QImage, bytes] | None:
    """The picture as it is shown, in full size, and the file it came from. None for what is copied as it is: something that moves."""
    if info.get("type") != "IMAGE":
        return None
    if info.get("isEdited"):
        return render.largest(client, info, True), client.original(info["id"]) if told else b""
    image, data = render.full_size(client, info)
    return None if render.moves(data) else (image, data)


class Maker:
    """Makes the files of an export. Several may be made at the same time."""

    def __init__(self, client, shape: Shape):
        self.client, self.shape, self._room = client, shape, Room(config.BATCH_PIXELS)
        self.stopped = lambda: False            # given by the export

    def __call__(self, info: dict) -> tuple[bytes, str] | None:
        """The new file and its ending, or None when the file itself is to be copied."""
        w, h = original_size(info)
        with self._room.of((w or 0) * (h or 0)):
            if self.stopped():                  # it may have waited long
                raise InterruptedError
            found = picture(self.client, info, self.shape.told)
            return found and (encoded(found[0], self.shape, found[1], self.stopped), "." + self.shape.kind)
