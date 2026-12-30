"""Pictures kept ready in exactly the size and shape they are shown in. Shrinking them anew for every step is what
makes scrolling heavy."""

from __future__ import annotations

import math
from collections import OrderedDict

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap

from core.config import TILES_BYTES


class Tiles:
    def __init__(self):
        self._made: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._bytes = 0

    def get(self, pm: QPixmap, size: QSize, source: QRectF, radius: float, scale: float) -> QPixmap:
        key = pm.cacheKey(), size.width(), size.height(), source.x(), source.y(), source.width(), source.height(), radius, scale
        tile = self._made.get(key)
        if tile is not None:
            self._made.move_to_end(key)
            return tile
        tile = QPixmap(max(1, math.ceil(size.width() * scale)), max(1, math.ceil(size.height() * scale)))
        tile.setDevicePixelRatio(scale)
        tile.fill(Qt.GlobalColor.transparent)
        box = QRectF(0, 0, size.width(), size.height())
        path = QPainterPath()
        path.addRoundedRect(box, radius, radius)
        p = QPainter(tile)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setClipPath(path)
        p.drawPixmap(box, pm, source)
        p.end()
        self._made[key] = tile
        self._bytes += _weight(tile)
        while self._bytes > TILES_BYTES and len(self._made) > 1:
            self._bytes -= _weight(self._made.popitem(last=False)[1])
        return tile

    def clear(self) -> None:
        self._made.clear()
        self._bytes = 0


def _weight(tile: QPixmap) -> int:
    return tile.width() * tile.height() * 4
