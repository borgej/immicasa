"""Lines and shapes drawn on a picture. They belong to what they are drawn on, so they turn, tilt and are cropped with it."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform

from core import config
from core.edits import Edits, Stroke
from ui.effects import pixel_format


def corners(kind: str, a: QPointF, b: QPointF, size: tuple[int, int], even: bool) -> list[QPointF]:
    """What a shape dragged from a to b is made of. even: a square, a circle, or a line that is level, upright or halfway."""
    w, h = size
    if even:
        dx, dy = (b.x() - a.x()) * w, (b.y() - a.y()) * h
        if kind in ("box", "ring"):
            far = max(abs(dx), abs(dy))
            dx, dy = math.copysign(far, dx), math.copysign(far, dy)
        else:
            turn, far = round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4, math.hypot(dx, dy)
            dx, dy = far * math.cos(turn), far * math.sin(turn)
        b = QPointF(a.x() + dx / w, a.y() + dy / h)
    return [a, QPointF(b.x(), a.y()), b, QPointF(a.x(), b.y())] if kind in ("box", "ring") else [a, b]


def _path(s: Stroke, at: list[QPointF], wide: float) -> QPainterPath:
    path = QPainterPath(at[0])
    if s.kind == "ring":                        # a circle, put where the corners are
        a, b, _c, d = at
        path = QPainterPath()
        path.addEllipse(QPointF(0.5, 0.5), 0.5, 0.5)
        return QTransform(b.x() - a.x(), b.y() - a.y(), d.x() - a.x(), d.y() - a.y(), a.x(), a.y()).map(path)
    if s.kind == "box":
        path.addPolygon(QPolygonF(at))
        path.closeSubpath()
        return path
    if s.kind in ("line", "arrow"):
        path.lineTo(at[1])
        if s.kind == "arrow":
            back = at[0] - at[1]
            far = math.hypot(back.x(), back.y())
            head = min(config.ARROW_HEAD * wide, far * 0.6)
            for turn in (config.ARROW_ANGLE, -config.ARROW_ANGLE):
                a = math.atan2(back.y(), back.x()) + math.radians(turn)
                path.moveTo(at[1])
                path.lineTo(at[1] + QPointF(math.cos(a), math.sin(a)) * head)
        return path
    if len(at) == 1:
        path.lineTo(at[0] + QPointF(0.01, 0))   # a dot
    for p, q in zip(at[1:], at[2:]):            # round where the mouse only gave corners
        path.quadTo(p, (p + q) / 2)
    if at[1:]:
        path.lineTo(at[-1])
    return path


def drawn(image: QImage, e: Edits, size: tuple[int, int], degrees: float) -> QImage:
    """size: of the picture when it was cropped and turned. image: when it was levelled too."""
    if not e.strokes:
        return image
    left, top, right, bottom = e.shown_crop()
    unit, a = max(size[0] / (right - left), size[1] / (bottom - top)), math.radians(degrees)
    space, out = image.colorSpace(), image.convertToFormat(pixel_format(image))
    mid = QPointF(out.width() / 2, out.height() / 2)

    def place(x: float, y: float) -> QPointF:
        x, y = e.ahead(x, y)
        dx, dy = (x - 0.5) * size[0], (y - 0.5) * size[1]
        return mid + QPointF(dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a))

    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for s in e.strokes:
        colour, wide = QColor(s.colour), s.width * unit
        if s.kind == "marker":                  # one path, so it is as faint where it crosses itself
            colour.setAlphaF(config.MARKER)
            wide *= config.MARKER_WIDE
        join = Qt.PenJoinStyle.MiterJoin if s.kind == "box" else Qt.PenJoinStyle.RoundJoin
        p.setPen(QPen(colour, max(0.5, wide), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, join))
        p.drawPath(_path(s, [place(*at) for at in s.points], wide))
    p.end()
    out.setColorSpace(space)
    return out
