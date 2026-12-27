"""A small picture in the corner that shows where in the large one you are, when all of it cannot be seen."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from core import config
from core.language import tr


class Overview(QWidget):
    """Lies over a Canvas and is asked to follow it. Drag in it to go to another part of the picture."""

    def __init__(self, canvas: QWidget):
        super().__init__(canvas)
        self.canvas = canvas
        self._small: tuple[int, QPixmap] | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Dra for å flytte utsnittet"))
        self.setAccessibleName(tr("Oversikt over bildet"))
        self.hide()

    def follow(self) -> None:
        c = self.canvas
        room, whole = c.free(), c.target()
        wanted = (c.image is not None and not c.image.isNull() and c.crop is None
                  and not (c.marking or c.drawing or c.pointing or c.texts)     # the tools need all of the picture
                  and (whole.width() > room.width() + 1 or whole.height() > room.height() + 1)
                  and min(room.width(), room.height()) > config.OVERVIEW_ROOM)
        if not wanted:
            if not self.isHidden():
                self.hide()
            self._small = None
            return
        size = c.image.size().scaled(QSize(config.OVERVIEW_SIDE, config.OVERVIEW_SIDE), Qt.AspectRatioMode.KeepAspectRatio)
        size = size.expandedTo(QSize(config.OVERVIEW_LEAST, config.OVERVIEW_LEAST))
        below = config.OVERVIEW_BAR if c.dark else config.OVERVIEW_EDGE
        at = QPointF(room.left() + config.OVERVIEW_EDGE, room.bottom() - size.height() - below).toPoint()      # to the right is what is said about it
        if self.size() != size:
            self.resize(size)
        if self.pos() != at:
            self.move(at)
        if self.isHidden():
            self.show()
            self.raise_()
        self.update()

    def seen(self) -> QRectF:
        """The part of the picture that is on the screen, in fractions."""
        t = self.canvas.target()
        part = t.intersected(self.canvas.free())
        return QRectF((part.x() - t.x()) / t.width(), (part.y() - t.y()) / t.height(), part.width() / t.width(), part.height() / t.height())

    def _inside(self) -> QRectF:
        """Where the picture is in here. A very wide one has something above and below it, to be large enough to hit."""
        size = QSizeF(self.canvas.image.size()).scaled(QSizeF(self.size()), Qt.AspectRatioMode.KeepAspectRatio)
        r = QRectF(QPointF(), size)
        r.moveCenter(QRectF(self.rect()).center())
        return r

    def _picture(self) -> QPixmap:
        image = self.canvas.image
        key, size = image.cacheKey(), (self._inside().size() * self.devicePixelRatioF()).toSize().expandedTo(QSize(1, 1))
        if self._small is None or self._small[0] != key or self._small[1].size() != size:
            shown = QPixmap.fromImage(image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self._small = key, shown
        return self._small[1]

    def paintEvent(self, _e) -> None:
        if self.canvas.image is None or self.canvas.image.isNull():
            return
        p, r, part, inside = QPainter(self), QRectF(self.rect()), self.seen(), self._inside()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(r, 6, 6)
        p.setClipPath(shape)
        p.fillRect(r, QColor("black"))
        small = self._picture()
        p.drawPixmap(inside, small, QRectF(small.rect()))
        box = QRectF(inside.x() + part.x() * inside.width(), inside.y() + part.y() * inside.height(),
                     part.width() * inside.width(), part.height() * inside.height()).adjusted(1, 1, -1, -1)
        away = QPainterPath()
        away.addRect(r)
        hole = QPainterPath()
        hole.addRect(box)
        p.fillPath(away.subtracted(hole), QColor(0, 0, 0, 120))
        for pen in (QPen(QColor(0, 0, 0, 160), 4), QPen(QColor("white"), 2)):
            p.setPen(pen)
            p.drawRect(box)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 150), 1))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 6, 6)

    def _go(self, pos: QPointF) -> None:
        r = self._inside()
        self.canvas.look_at(QPointF((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._go(e.position())
        else:
            e.ignore()                          # such as the button that draws a frame to zoom to

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._go(e.position())
        else:
            e.ignore()

    def mouseReleaseEvent(self, e) -> None:
        e.setAccepted(e.button() == Qt.MouseButton.LeftButton)

    def mouseDoubleClickEvent(self, e) -> None:
        self.mousePressEvent(e)                 # not full screen
