"""Draws the ImmiCasa logo: a house ("casa") whose wall is a picture with a sun and two hills.
Its own shape and colours, so that it is not taken for Immich or Picasa.

    python make_icon.py   ->  ImmiCasa.png, ImmiCasa.ico
"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPolygonF

HOUSE, SKY, SUN = "#5B3FD6", "#FFE9CF", "#FF7A45"        # violet, cream, coral
FAR, NEAR = "#9C86F2", "#3A2496"                         # the two hills
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int) -> QImage:
    big = size * 4                              # drawn larger and scaled down: cleaner small icons
    image = QImage(big, big, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(big / 100, big / 100)

    pen = QPen(QColor(HOUSE), 14)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QColor(HOUSE))
    p.drawPolygon(QPolygonF([QPointF(*q) for q in ((50, 11), (90, 45), (90, 88), (10, 88), (10, 45))]))

    small = size <= 24
    inner = QPainterPath()                      # the picture follows the roof
    gap = 5 if small else 3
    inner.addPolygon(QPolygonF([QPointF(*q) for q in (
        (50, 22), (86 - gap, 50), (86 - gap, 84), (14 + gap, 84), (14 + gap, 50))]))
    inner.closeSubpath()
    p.setClipPath(inner)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillRect(QRectF(0, 0, 100, 100), QColor(SKY))
    p.setBrush(QColor(SUN))
    r = 11 if small else 9.5
    p.drawEllipse(QPointF(50, 46), r, r)
    if not small:                               # one hill is enough when there are few pixels
        p.setBrush(QColor(FAR))
        p.drawPolygon(QPolygonF([QPointF(*q) for q in ((40, 90), (68, 56), (96, 90))]))
    p.setBrush(QColor(NEAR))
    p.drawPolygon(QPolygonF([QPointF(*q) for q in (((8, 90), (38, 58), (68, 90)) if not small else
                                                   ((10, 90), (50, 58), (90, 90)))]))
    p.end()
    return image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def main() -> None:
    _app = QGuiApplication(sys.argv)
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    draw(1024).save(str(root / "ImmiCasa.png"))
    blobs = []
    for size in SIZES:
        buffer = QBuffer()
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        draw(size).save(buffer, "PNG")
        blobs.append(bytes(buffer.data()))
    out, offset = struct.pack("<HHH", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for size, blob in zip(SIZES, blobs):
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    (root / "ImmiCasa.ico").write_bytes(out + b"".join(blobs))


if __name__ == "__main__":
    main()
