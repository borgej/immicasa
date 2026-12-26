"""Text on a picture. The size follows the original picture, so that it looks the same on the small one on the screen and on the
full one that is saved, and it stands upright on the same place when the picture is cropped, turned or levelled."""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QTextLayout, QTextOption

from core import config
from core.edits import Edits, Text
from ui.effects import pixel_format

EM = 100                                        # letters are laid out in this size, and then scaled
SHADOW = ((15, 45), (10, 55), (5, 70))          # width and strength, from the outside


@dataclass(frozen=True)
class Laid:
    text: Text
    scale: float
    middle: QPointF
    lines: tuple[str, ...]
    box: QRectF                                 # in the picture


def _font(t: Text) -> QFont:
    font = QFont(t.font)
    font.setPixelSize(EM)
    font.setBold(t.bold)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def _lines(words: str, font: QFont, room: float) -> Iterator[str]:
    how = QTextOption()
    how.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    for part in words.split("\n"):
        if not part:
            yield ""
            continue
        units = part.encode("utf-16-le")        # what Qt counts in
        layout = QTextLayout(part, font)
        layout.setTextOption(how)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(room)
            start = 2 * line.textStart()
            yield units[start:start + 2 * line.textLength()].decode("utf-16-le", "ignore").rstrip()
        layout.endLayout()


def laid(e: Edits, size: tuple[int, int], degrees: float, out: tuple[int, int]) -> list[Laid]:
    """size: of the picture when it was cropped and turned, out: when it was levelled too."""
    left, top, right, bottom = e.shown_crop()
    unit = max(size[0] / (right - left), size[1] / (bottom - top))
    a, found = math.radians(degrees), []
    for t in e.texts:
        x, y = e.ahead(t.x, t.y)
        dx, dy, scale = (x - 0.5) * size[0], (y - 0.5) * size[1], t.size * unit / EM
        middle = QPointF(out[0] / 2 + dx * math.cos(a) - dy * math.sin(a), out[1] / 2 + dx * math.sin(a) + dy * math.cos(a))
        font = _font(t)
        measure = QFontMetricsF(font)
        lines = tuple(_lines(t.words, font, max(EM, config.TEXT_ROOM * out[0] / scale)))
        wide, high = max(map(measure.horizontalAdvance, lines)), measure.lineSpacing() * len(lines)
        air = config.TEXT_AIR * EM
        w, h = (wide + 2 * air) * scale, (high + air) * scale
        if not (0 <= middle.x() <= out[0] and 0 <= middle.y() <= out[1]):      # its place was cropped away: just inside, not gone
            middle = QPointF(min(max(middle.x(), w / 2), max(out[0] / 2, out[0] - w / 2)), min(max(middle.y(), h / 2), max(out[1] / 2, out[1] - h / 2)))
        found.append(Laid(t, scale, middle, lines, QRectF(middle.x() - w / 2, middle.y() - h / 2, w, h)))
    return found


def lettered(image: QImage, texts: list[Laid]) -> QImage:
    if not texts:
        return image
    space, out = image.colorSpace(), image.convertToFormat(pixel_format(image))
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    for one in texts:
        if one.text.strength < 100:             # as one thing: the shadow must not show through the letters
            at = one.box.toAlignedRect().adjusted(-2, -2, 2, 2).intersected(out.rect())
            if at.isEmpty():
                continue
            layer = QImage(at.size(), QImage.Format.Format_ARGB32_Premultiplied)
            layer.fill(Qt.GlobalColor.transparent)
            q = QPainter(layer)
            q.setRenderHints(p.renderHints())
            q.translate(-at.topLeft())
            _place(q, one)
            q.end()
            p.setOpacity(one.text.strength / 100)
            p.drawImage(at.topLeft(), layer)
            p.setOpacity(1)
        else:
            _place(p, one)
    p.end()
    out.setColorSpace(space)
    return out


def _place(p: QPainter, one: Laid) -> None:
    p.save()
    p.translate(one.middle)
    p.scale(one.scale, one.scale)
    _draw(p, one)
    p.restore()


def _draw(p: QPainter, one: Laid) -> None:
    t, font = one.text, _font(one.text)
    measure, ink = QFontMetricsF(font), QColor(t.colour)
    behind = QColor("black" if ink.lightnessF() > 0.45 else "white")
    top = -measure.lineSpacing() * len(one.lines) / 2 + measure.ascent()
    places = [(QPointF(-measure.horizontalAdvance(line) / 2, top + n * measure.lineSpacing()), line) for n, line in enumerate(one.lines)]
    if t.style == "box":
        behind.setAlphaF(config.TEXT_BOX)
        w, h = one.box.width() / one.scale, one.box.height() / one.scale
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(behind)
        p.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), EM * 0.15, EM * 0.15)
    elif t.style in ("shadow", "outline"):
        path = QPainterPath()
        for at, line in places:
            path.addText(at, font, line)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for wide, strength in SHADOW if t.style == "shadow" else ((config.TEXT_LINE * EM, 255),):
            behind.setAlpha(strength)
            p.setPen(QPen(behind, wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
    p.setFont(font)
    p.setPen(ink)
    for at, line in places:                     # not the path: that has no colours for emoji
        p.drawText(at, line)
