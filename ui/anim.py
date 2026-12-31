"""A GIF or MP4 of several pictures: each picture stands still for a while, then the next one comes, and the whole loops.
The GIF is written by core.gif (median cut and LZW, no Pillow needed); the MP4 with the same writer as the face films."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QLabel, QVBoxLayout

from core import config, gif
from core.api import ImmichError
from core.language import decimal, number, tr
from core.library import Asset
from ui import facefilm, render
from ui.glass import Dialog
from ui.theme import Button, Choice, Slider


@dataclass
class Look:
    """What the film should be like."""
    gif: bool = True                                       # GIF or MP4
    each: float = config.ANIM_EACH / 10                   # seconds each picture stands still
    size: int = config.ANIM_SIZES[len(config.ANIM_SIZES) // 2]    # longest side of the sheet, in pixels

    @classmethod
    def kept(cls, stored: dict) -> Look:
        """From the settings, where anything may stand."""
        usual, known = cls(), {f.name for f in fields(cls)}
        out = replace(usual, **{k: v for k, v in stored.items() if k in known and type(v) is type(getattr(usual, k))})
        good = out.size in config.ANIM_SIZES and config.ANIM_EACH_RANGE[0] <= round(out.each * 10) <= config.ANIM_EACH_RANGE[1]
        return out if good else usual

    @property
    def stored(self) -> dict:
        return asdict(self)


def canvas(width: int, height: int, longest: int) -> tuple[int, int]:
    """The sheet for the longest side, with the ratio of the first picture."""
    if width >= height:
        return longest, max(2, round(longest * height / width))
    return max(2, round(longest * width / height)), longest


def placed(image: QImage, box: tuple[int, int]) -> QImage:
    """The picture on a white sheet, as big as it fits. A picture that cannot be had leaves the sheet white."""
    w, h = box
    out = QImage(w, h, QImage.Format.Format_RGB32)
    out.fill(QColor("white"))
    if not image.isNull():
        p = QPainter(out)
        try:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            small = image.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawImage((w - small.width()) // 2, (h - small.height()) // 2, small)
        finally:
            p.end()
    return out


def made(client, assets: list[Asset], look: Look, path: Path, progress=None, cancel=None) -> tuple[Path | None, int]:
    """The GIF or MP4, and where it is. None if it was stopped. Also how many could not be had at all."""
    order = list(assets)
    had: dict[int, QImage] = {}
    for n, a in enumerate(order):
        if cancel and cancel.is_set():
            return None, 0
        try:
            had[n] = render.decode(client.thumbnail(a.id, "preview"))    # the first one decides the sheet
            break
        except (ImmichError, ValueError, OSError):      # gone since the window was open
            continue
    if not had:
        raise ValueError(tr("Ingen av bildene kunne leses."))
    first = next(iter(had.values()))
    box = canvas(first.width(), first.height(), look.size)
    poor = 0

    def picture(n: int) -> QImage:
        """The nth picture on its sheet, in full size when the server has one and the preview is too small."""
        nonlocal poor
        if cancel and cancel.is_set():
            return placed(QImage(), box)
        if progress:
            progress(n, len(order), "")
        image = had.get(n)
        if image is None:
            try:
                image = render.decode(client.thumbnail(order[n].id, "preview"))
            except (ImmichError, ValueError, OSError):      # gone since the window was open
                poor += 1
                return placed(QImage(), box)
        need = QSizeF(image.size()).scaled(box[0], box[1], Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        if image.width() < need.width():
            try:
                info = client.asset(order[n].id)
                if not info.get("isEdited"):    # the full one is without the edits
                    image = render.full_size(client, info)[0]
            except (ImmichError, ValueError, OSError):      # only the preview can be had
                pass
        return placed(image, box)

    if look.gif:
        return gif.write(path, [picture(n) for n in range(len(order))], round(look.each * 100), cancel), poor
    each = max(1, round(look.each * config.FACEFILM_RATE))     # video frames for one picture
    ready: dict[int, QImage] = {}

    def sheet(n: int) -> QImage:
        if n not in ready:
            for old in [k for k in ready if k < n - 1]:
                del ready[old]
            ready[n] = picture(n)
        return ready[n]

    def frame(k: int) -> QImage:
        return sheet(min(len(order) - 1, k // each))
    return facefilm.write(path, box, len(order) * each, frame, cancel), poor


class AnimDialog(Dialog):
    """The answer is in `look`."""

    def __init__(self, parent, assets: list[Asset], last: Look = Look()):
        super().__init__(parent)
        self.setWindowTitle(tr("Lag bildefilm"))
        self.assets, self.look = list(assets), replace(last)
        title = QLabel(tr("Lag bildefilm"))
        title.setProperty("title", True)
        self.format = Choice()
        for label, value in ((tr("GIF"), True), (tr("MP4"), False)):
            self.format.addItem(label, value)
        self.format.setCurrentIndex(0 if self.look.gif else 1)
        self.each = Slider(Qt.Orientation.Horizontal, minimum=config.ANIM_EACH_RANGE[0], maximum=config.ANIM_EACH_RANGE[1], value=round(self.look.each * 10))
        self.size_ = Choice()
        for side in config.ANIM_SIZES:
            self.size_.addItem(tr("Høyst {n} piksler på lengste side", n=number(side)), side)
        if self.look.size in config.ANIM_SIZES:
            self.size_.setCurrentIndex(config.ANIM_SIZES.index(self.look.size))
        self.pace = QLabel()
        self.facts = QLabel(wordWrap=True)
        self.facts.setProperty("muted", True)
        self.b_save = Button("save", tr("&Lagre …"), "", self.accept, "primary")
        self.b_save.setDefault(True)
        b_no = Button("close", tr("&Avbryt"), "", self.reject, "plain")
        whole = QVBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(8)
        whole.addWidget(title)
        for text, box in ((tr("Format"), self.format), (tr("Tid for hvert bilde"), self.each), (tr("Størrelse"), self.size_), (None, self.facts)):
            whole.addSpacing(4)
            if text:
                whole.addWidget(self.pace if box is self.each else QLabel(text))    # the pace label stands above the slider and follows it
                box.setAccessibleName(text)
            whole.addWidget(box)
        whole.addStretch()
        for b in (self.b_save, b_no):
            whole.addWidget(b)
        self.format.currentIndexChanged.connect(lambda _n: self._change())
        self.each.valueChanged.connect(lambda _v: self._change())
        self.size_.currentIndexChanged.connect(lambda _n: self._change())
        self._change()
        self.resize(380, 460)

    def _change(self) -> None:
        self.look = Look(gif=bool(self.format.currentData()), each=self.each.value() / 10, size=self.size_.currentData())
        self.pace.setText(tr("Tid for hvert bilde: {s} s", s=decimal(f"{self.look.each:.1f}")))
        seconds = round(len(self.assets) * self.look.each)
        self.facts.setText(tr("Filmen blir {time} lang.", time=f"{seconds // 60}:{seconds % 60:02}"))