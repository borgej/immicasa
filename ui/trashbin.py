"""The dialog for many files on their way to the Recycle Bin: a little bin where pictures fall into it,
the text of what is going on, and how far it has come. QProgressDialog places its own pieces by hand and takes
no other widget, so the dialog is built here instead."""

from __future__ import annotations

import ctypes
import random

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter, QPolygonF
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QVBoxLayout, QWidget

from ui.theme import paint_icon, theme

SPAWN_MS = 300          # how often a new picture starts to fall
FALL_MS = 700           # from above the widget and down into the bin
STEP_MS = 33            # about thirty times a second: enough for a slow fall
WIDE, TALL = 64, 84     # the widget
PHOTO_W, PHOTO_H = 20, 15
BIN_RECT = QRectF(14, 44, 36, 34)   # the bin glyph: the handle at 44-47, the wide lid at 48-49
LID = 48                # top of the lid: the pictures go behind it here, and the lid line hides the cut
X_LO, X_HI = 16, 27     # inside the lid, so every picture falls into the bin and not past it


def animations() -> bool:
    """Windows' own setting for showing animations. Off, the bin stands still and the words and the bar say everything."""
    try:
        class Info(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("iMinAnimate", ctypes.c_int)]

        info = Info(ctypes.sizeof(Info), 1)
        return bool(ctypes.windll.user32.SystemParametersInfoW(0x0048, ctypes.sizeof(info), ctypes.byref(info), 0)) and info.iMinAnimate != 0
    except (AttributeError, OSError):
        return True


class TrashBin(QWidget):
    """Pictures fall into the bin while the files are on their way. It falls while the widget is shown, and stops when it is hidden."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(WIDE, TALL)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._falling: list[dict] = []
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
        if not animations():                      # the user asked Windows for less motion: the bin stands still
            if self._falling:
                self._falling = []
                self.update()
            return
        self._since += STEP_MS
        if self._since >= SPAWN_MS:
            self._since -= SPAWN_MS
            self._falling.append({"x": random.uniform(X_LO, X_HI), "y": -PHOTO_H, "turn": random.uniform(-8, 8)})
        step = (LID + PHOTO_H) * STEP_MS / FALL_MS
        for photo in self._falling:
            photo["y"] += step
        self._falling = [p for p in self._falling if p["y"] < LID]
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = theme()
        p.save()
        p.setClipRect(0, 0, WIDE, LID)              # the pictures stop at the lid, so they go behind the bin
        for photo in self._falling:
            p.save()
            p.translate(photo["x"] + PHOTO_W / 2, photo["y"] + PHOTO_H / 2)
            p.rotate(photo["turn"])
            p.setPen(now.muted)
            p.setBrush(now.raised)
            p.drawRoundedRect(-PHOTO_W / 2, -PHOTO_H / 2, PHOTO_W, PHOTO_H, 2, 2)
            p.setPen(Qt.PenStyle.NoPen)             # the picture itself: a sun over two mountains
            p.setBrush(now.text)
            p.drawEllipse(QPointF(-5, -3.5), 1.8, 1.8)
            p.drawPolygon(QPolygonF([QPointF(-8, 5.5), QPointF(-2.5, -1), QPointF(1, 3.5),
                                     QPointF(3.5, 0.5), QPointF(8, 5.5)]))
            p.restore()
        p.restore()
        paint_icon(p, "trash", BIN_RECT, now.text)
        p.end()


class TrashDialog(QDialog):
    """The same job as QProgressDialog — a text, how far it has come, and a way to stop — with the bin on top of it.
    The methods that _transfer and _show_progress use have the same names as in QProgressDialog."""

    canceled = Signal()

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._bin = TrashBin(self)
        self._label = QLabel(title)
        self._label.setWordWrap(True)
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=self)
        self._box.rejected.connect(self._stop)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)                         # room between the icon and the words, and between the rest
        lay.addWidget(self._bin, 0, Qt.AlignmentFlag.AlignHCenter)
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