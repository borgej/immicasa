"""Progress dialogs with a little moving picture on top, for the jobs that run behind a dialog:
downloading, turning many pictures, taking them back, exporting, printing, collages and movies.
The trash bin (ui/trashbin.py) is the same idea for its own job.
QProgressDialog places its own pieces by hand and takes no other widget, so the dialog is built here."""

from __future__ import annotations

import math
import random

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QVBoxLayout, QWidget

from ui.theme import theme
from ui.trashbin import STEP_MS, animations          # the Windows setting for showing animations

SPAWN_MS = 320          # how often a new picture starts to move
FALL_MS = 600           # from above the widget and down into the folder
WIDE, TALL = 64, 84     # the widget
PHOTO_W, PHOTO_H = 20, 15
FLAP = QRectF(12, 42, 18, 8)          # the little flap on top: the pictures fall in front of it
BACK = QRectF(12, 46, 40, 34)         # the back of the folder
FRONT_TOP = 56                        # top of the front: the pictures go behind it here
FRONT = QRectF(12, FRONT_TOP, 40, 80 - FRONT_TOP)   # the front, drawn over the pictures
X_LO, X_HI = 16, 27     # inside the folder, so every picture falls into it and not past it
PASS_MS = 1600          # one line of writing: from the top of the card to the bottom
WRITE_TOP = 52          # the first line the pencil writes, over the card
WRITE_STEP = 7          # and the space to the next line below it
CARD = QRectF(14, 28, 36, 44)        # the card the pencil writes on
INK_LEFT, INK_RIGHT = 20, 44         # where the writing goes, inside the card
CARD_TOP = 32                        # the card is clear above this, for the picture
CLEAR_MS = 900                       # after the last line, the card is wiped clean before the next pass
SCRIBBLE_STEP = 1.5       # how close together the points of a squiggly line are


def _photo(p: QPainter, now, x: float, y: float, turn: float) -> None:
    """A little picture: a card with a sun over two mountains."""
    p.save()
    p.translate(x, y)
    p.rotate(turn)
    p.setPen(now.muted)
    p.setBrush(now.raised)
    p.drawRoundedRect(-PHOTO_W / 2, -PHOTO_H / 2, PHOTO_W, PHOTO_H, 2, 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(now.text)
    p.drawEllipse(QPointF(-5, -3.5), 1.8, 1.8)
    p.drawPolygon(QPolygonF([QPointF(-8, 5.5), QPointF(-2.5, -1), QPointF(1, 3.5),
                             QPointF(3.5, 0.5), QPointF(8, 5.5)]))
    p.restore()


def _squiggle(x: float, line: int) -> float:
    """The height of the squiggly line at x: writing that wobbles, never a ruler's line."""
    return 1.1 * math.sin(x * 0.9 + line * 2.0) + 0.6 * math.sin(x * 2.1 + line)


INKS = None             # the lines that have been written: built once, and never redrawn differently


def _inked() -> list[list[QPointF]]:
    """The three squiggly lines, built once and kept: a line that has been written stays written,
    exactly as it is. The points are deterministic, so every line looks the same every pass."""
    global INKS
    if INKS is None:
        INKS = []
        for line in range(3):
            points, x = [], INK_LEFT
            while x <= INK_RIGHT + SCRIBBLE_STEP:
                points.append(QPointF(x, WRITE_TOP + line * WRITE_STEP + _squiggle(x, line)))
                x += SCRIBBLE_STEP
            INKS.append(points)
    return INKS


def _ink(p: QPainter, now, line: int, upto: float) -> None:
    """The squiggly line the pencil has written: from the left of the card to upto."""
    pen = QPen(now.text)
    pen.setWidthF(1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    points = _inked()[line]
    first = True
    for point in points:
        if point.x() > upto:
            break
        if first:
            path.moveTo(point)
            first = False
        else:
            path.lineTo(point)
    p.drawPath(path)


class JobWidget(QWidget):
    """A little picture on top of the dialog, while the job runs: pictures fall into a folder
    (folder=True), or a pencil writes on a little card (folder=False). It moves while the widget
    is shown, and stops when it is hidden."""

    def __init__(self, folder: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(WIDE, TALL)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._folder = folder
        self._falling: list[dict] = []
        self._riders: list[dict] = []
        self._write = 0.0                   # the pencil's place in the pass: 0 at the top, 1 at the bottom
        self._since = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(STEP_MS)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        if not animations():                      # the user asked Windows for less motion: it stands still
            if self._falling or self._riders:
                self._falling, self._riders = [], []
            self.update()
            return
        self._since += STEP_MS
        if self._folder:
            if self._since >= SPAWN_MS:
                self._since -= SPAWN_MS
                self._falling.append({"x": random.uniform(X_LO, X_HI), "y": -PHOTO_H, "turn": random.uniform(-8, 8)})
            step = (FRONT_TOP + PHOTO_H) * STEP_MS / FALL_MS
            for photo in self._falling:
                photo["y"] += step
            self._falling = [p for p in self._falling if p["y"] < FRONT_TOP]   # gone behind the front when it reaches it
        else:
            self._write = (self._write + STEP_MS / PASS_MS) % 1.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = theme()
        if self._folder:
            self._paint_folder(p, now)
        else:
            self._paint_write(p, now)
        p.end()

    def _paint_folder(self, p: QPainter, now) -> None:
        p.setPen(now.muted)
        p.setBrush(now.raised)
        p.drawRoundedRect(FLAP, 2, 2)                # the flap: the pictures fall in front of it
        p.drawRoundedRect(BACK, 3, 3)               # the back of the folder
        for photo in self._falling:
            _photo(p, now, photo["x"] + PHOTO_W / 2, photo["y"] + PHOTO_H / 2, photo["turn"])
        p.setPen(now.muted)
        p.setBrush(now.raised)
        p.drawRoundedRect(FRONT, 3, 3)              # the front, over the pictures: they are inside the folder

    def _paint_write(self, p: QPainter, now) -> None:
        p.setPen(now.muted)
        p.setBrush(now.raised)
        p.drawRoundedRect(CARD, 3, 3)              # the card it writes on
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(now.text)                       # the picture on the card: a sun over two mountains
        p.drawEllipse(QPointF(21, 36.5), 1.8, 1.8)
        p.drawPolygon(QPolygonF([QPointF(16, 44), QPointF(22.5, 38.5), QPointF(26, 42.5),
                                 QPointF(29, 40.5), QPointF(34, 44)]))
        step = self._write * (3 + CLEAR_MS / PASS_MS)   # three lines, then a short pause with a clean card
        if step >= 3:                             # the third line is done: the card is wiped clean
            upto = INK_LEFT                      # nothing is written, and the pencil lifts away
            line = 0
            part = 0.0
            tip = QPointF((INK_LEFT + INK_RIGHT) / 2, CARD.top() - 6)
        else:
            line = min(2, int(step))             # which line it is on now: 0, 1 or 2
            part = step - line                   # how far along this line it has come
            upto = INK_LEFT + (INK_RIGHT - INK_LEFT) * part
            for done in range(line):              # the lines before this one, all the way across
                _ink(p, now, done, INK_RIGHT)
            _ink(p, now, line, upto)
            # the pencil sits on the last point it has written, so it never floats off the line
            points = _inked()[line]
            written = [pt for pt in points if pt.x() <= upto] or [points[0]]
            tip = written[-1]
        # the pencil itself: leaning over the card, its tip at the end of the line
        p.save()
        p.translate(tip.x() + 1, tip.y() - 1)
        p.rotate(38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(now.text)                       # the lead
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(-2.2, -5), QPointF(2.2, -5)]))
        p.setBrush(now.yellow)                    # the wood around the lead
        p.drawPolygon(QPolygonF([QPointF(-2.2, -5), QPointF(2.2, -5), QPointF(3, -9), QPointF(-3, -9)]))
        p.setBrush(now.red)                       # the body
        p.drawRoundedRect(QRectF(-3, -21, 6, 12), 1, 1)
        p.restore()


class JobDialog(QDialog):
    """The same job as QProgressDialog — a text, how far it has come, and a way to stop — with the
    moving picture on top of it. The methods that _transfer and _show_progress use have the same
    names as in QProgressDialog."""

    canceled = Signal()

    def __init__(self, title: str, folder: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self._job = JobWidget(folder, self)
        self._label = QLabel(title)
        self._label.setWordWrap(True)
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=self)
        self._box.rejected.connect(self._stop)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)                         # room between the icon and the words, and between the rest
        lay.addWidget(self._job, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self._label)
        lay.addWidget(self._bar)
        lay.addWidget(self._box)

    def _stop(self) -> None:
        self.canceled.emit()
        self.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._stop()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self._stop()                     # the same as pressing «Avbryt»: the work stops where it is
        event.accept()

    def setMaximum(self, value: int) -> None:
        self._bar.setMaximum(value)

    def setValue(self, value: int) -> None:
        self._bar.setValue(value)

    def setLabelText(self, text: str) -> None:
        self._label.setText(text)