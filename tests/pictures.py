"""A solid-colour picture to draw on: one helper shared by the tests that only need a canvas."""

from PySide6.QtGui import QColor, QImage


def picture(colour="#406080", w=600, h=400):
    out = QImage(w, h, QImage.Format.Format_RGB32)
    out.fill(QColor(colour))
    return out