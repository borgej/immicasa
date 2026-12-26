"""A picture laid on something larger, so that it gets another shape without being cropped."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from core import config
from core.edits import Sheet
from core.language import tr
from ui.effects import blurred


def opening(size: QSize, sheet: Sheet) -> tuple[QSize, QRect]:
    """How large the sheet is, and where on it the picture lies."""
    w, h = size.width(), size.height()
    if abs(w / h / sheet.shape - 1) < config.SHEET_SAME:        # it has that shape already
        return size, QRect(0, 0, w, h)
    whole = QSize(max(w, round(h * sheet.shape)), max(h, round(w / sheet.shape)))
    return whole, QRect((whole.width() - w) // 2, (whole.height() - h) // 2, w, h)


def seen_opening(size: QSize, sheet: Sheet) -> QRectF:
    whole, at = opening(size, sheet)
    return QRectF(at.x() / whole.width(), at.y() / whole.height(), at.width() / whole.width(), at.height() / whole.height())


def softened(image: QImage) -> QImage:
    """What lies behind when the background is the picture itself."""
    small = image.scaled(QSize(config.SHEET_SMALL, config.SHEET_SMALL), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return blurred(small.convertToFormat(QImage.Format.Format_RGB32), config.SHEET_BLUR)


def laid_on(image: QImage, sheet: Sheet | None) -> QImage:
    if sheet is None or image.isNull():
        return image
    whole, at = opening(image.size(), sheet)
    if whole == image.size():
        return image
    out = QImage(whole, QImage.Format.Format_RGB32) if whole.width() * whole.height() <= config.SHEET_MOST else QImage()
    if out.isNull():                            # better than a smaller picture that nobody asked for
        raise ValueError(tr("Bildet er for stort til dette lerretet. Velg et format som ligner mer på bildet."))
    out.fill(QColor("white" if sheet.paper == "blur" else sheet.paper))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if sheet.paper == "blur":
        small = softened(image)
        size = QSizeF(whole).scaled(QSizeF(small.size()), Qt.AspectRatioMode.KeepAspectRatio)       # the part of it that fills the sheet
        p.drawImage(QRectF(out.rect()), small, QRectF((small.width() - size.width()) / 2, (small.height() - size.height()) / 2, size.width(), size.height()))
        p.fillRect(out.rect(), QColor(0, 0, 0, config.SHEET_DARK))
    p.drawImage(at, image)
    p.end()
    out.setColorSpace(image.colorSpace())
    return out
