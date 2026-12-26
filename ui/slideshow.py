"""Full-screen slideshow with a cross-fade. Videos are skipped."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget

from core.language import tr
from core.config import FADE_MS, SLIDE_S
from ui import prefs
from ui.render import decode


class Slideshow(QWidget):
    def __init__(self, client, tasks, box, pos):
        super().__init__(None, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("Lysbilder"))
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.client, self.tasks, self.box = client, tasks, box
        self.pos = pos
        self._waiting = 0                       # direction while a month loads
        self._old: QImage | None = None
        self._new: QImage | None = None
        self._ticket = 0
        self._fade = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=FADE_MS)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._fade.valueChanged.connect(lambda _v: self.update())
        self._timer = QTimer(self, singleShot=True, interval=SLIDE_S * 1000)
        self._timer.timeout.connect(lambda: self.go(1))
        self._paused = False
        box.section_ready.connect(self._resume)

    def start(self) -> None:
        self.showFullScreen()
        self._load(1)                           # closes at once if there is nothing to show

    def go(self, n: int) -> None:
        pos = self.box.step(self.pos, n)
        if pos is None:
            if n > 0:
                self.close()
            return
        self.pos = pos
        self._load(n)

    def _resume(self) -> None:
        if self._waiting:
            self._load(self._waiting)

    def _load(self, direction: int) -> None:
        self._timer.stop()
        a = self.box.asset_at(self.pos)
        while a is not None and not a.is_image:
            pos = self.box.step(self.pos, direction)
            if pos is None:
                if direction > 0:
                    self.close()
                return
            self.pos = pos
            a = self.box.asset_at(pos)
        self._waiting = direction if a is None else 0
        if a is None:
            return
        self._ticket += 1
        ticket, c = self._ticket, self.client

        def done(image):
            if ticket == self._ticket:
                self._old, self._new = self._new, image
                self._fade.stop()
                self._fade.start()
                self._next()
        self.tasks.run(lambda: prefs.shown(decode(c.thumbnail(a.id, "preview"))), done,
                       lambda _e: ticket == self._ticket and self._next(), quiet=True)

    def _next(self) -> None:
        if not self._paused:
            self._timer.start()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.black)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        part = self._fade.currentValue() or 0.0
        for image, opacity in ((self._old, 1 - part), (self._new, part)):
            if image is not None and opacity > 0:
                s = image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
                p.setOpacity(opacity)
                p.drawImage(QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2,
                                   s.width(), s.height()), image)
        if self._paused:
            p.setOpacity(1)
            p.setPen(Qt.GlobalColor.white)
            p.drawText(self.rect().adjusted(0, 0, -24, -20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, tr("Pause"))

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        if e.key() == K.Key_Escape:
            self.close()
        elif prefs.step_for(e):
            self.go(prefs.step_for(e))
        elif e.key() == K.Key_Space:
            self._paused = not self._paused
            self._timer.stop() if self._paused else self._timer.start()
            self.update()

    def mousePressEvent(self, e) -> None:
        self.close() if e.button() == Qt.MouseButton.BackButton else self.go(1)

    def closeEvent(self, e) -> None:
        self._ticket += 1
        self._waiting = 0
        self._timer.stop()
        self.box.section_ready.disconnect(self._resume)
        super().closeEvent(e)
