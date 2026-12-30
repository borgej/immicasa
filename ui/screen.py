"""What a video is shown on. The graphics card draws it, so light, zoom and turning can change while it plays. The file is never touched."""

from __future__ import annotations

import math
import random
import struct
import sys
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QMatrix4x4, QRhiBuffer, QRhiDepthStencilClearValue, QRhiGraphicsPipeline, QRhiSampler,
                           QRhiShaderResourceBinding, QRhiShaderStage, QRhiTexture, QRhiTextureSubresourceUploadDescription,
                           QRhiTextureUploadDescription, QRhiTextureUploadEntry, QRhiVertexInputLayout, QRhiViewport, QShader)
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat, QVideoSink
from PySide6.QtWidgets import QRhiWidget
from shiboken6 import getCppPointer

from core.config import GRAIN_ACROSS, MAX_ZOOM, WHEEL_ZOOM
from core.edits import Edits
from core.tone import Tone
from ui import effects
from ui.overview import FilmOverview
from ui.theme import theme

P, T, Space, Transfer = QVideoFrameFormat.PixelFormat, QRhiTexture.Format, QVideoFrameFormat.ColorSpace, QVideoFrameFormat.ColorTransfer
# The planes: texture format, and how much smaller than the picture. Then what the samples are multiplied by, and how many bits they have.
LAID = {P.Format_NV12: (((T.R8, 1, 1), (T.RG8, 2, 2)), 1.0, 8),
        P.Format_P010: (((T.R16, 1, 1), (T.RG16, 2, 2)), 65535 / 65472, 10),
        P.Format_P016: (((T.R16, 1, 1), (T.RG16, 2, 2)), 1.0, 16),
        P.Format_YUV420P: (((T.R8, 1, 1), (T.R8, 2, 2), (T.R8, 2, 2)), 1.0, 8),
        P.Format_YUV422P: (((T.R8, 1, 1), (T.R8, 2, 1), (T.R8, 2, 1)), 1.0, 8),
        P.Format_YUV420P10: (((T.R16, 1, 1), (T.R16, 2, 2), (T.R16, 2, 2)), 65535 / 1023, 10)}
PLAIN = ((T.RGBA8, 1, 1),), 1.0, 8              # everything else is made into an ordinary picture first
WEIGHTS = {Space.ColorSpace_BT601: (0.299, 0.114), Space.ColorSpace_BT2020: (0.2627, 0.0593)}      # of red and blue; BT.709 for the rest
BT2020_TO_709 = (1.6605, -0.5876, -0.0728, 0, -0.1246, 1.1329, -0.0083, 0, -0.0182, -0.1006, 1.1187, 0, 0, 0, 0, 1)
HDR = {Transfer.ColorTransfer_ST2084: 1.0, Transfer.ColorTransfer_STD_B67: 2.0}
UNIFORM = 3 * 64 + 6 * 16
SAME = (effects.UNCHANGED,) * 3
GRAIN = 256                                     # the side of the square of grains
GREY, GREEN = 1, 2                              # which grey
MIXED, SCREENED, OFF_BLURRED, OFF_GREY = 1, 2, 3, 4     # what is laid over the picture


@dataclass(frozen=True)
class Live:
    """One of ui.effects.EFFECTS, as the shader makes it. The others are only for pictures."""
    grey: int = 0
    curves: tuple = SAME
    over: int = 0
    much: float = 0.0
    blur: float = 0.0                           # part of the longest side
    corners: float = 0.0                        # how dark
    grain: float = 0.0


LIVE = {"sharpen": Live(over=OFF_BLURRED, blur=0.0012), "sepia": Live(GREY, effects.SEPIA), "bw": Live(GREY),
        "warm": Live(curves=effects.WARM), "grain": Live(grain=0.4), "saturate": Live(over=OFF_GREY),
        "soft": Live(over=MIXED, much=0.6, blur=0.01), "glow": Live(over=SCREENED, much=0.45, blur=0.012),
        "vignette": Live(corners=190 / 255), "lomo": Live(curves=effects.CROSS, corners=220 / 255),
        "sixties": Live(curves=effects.FADED), "infrared": Live(GREEN, effects.FILM, SCREENED, 0.35, 0.012),
        "duotone": Live(GREY, effects.DUO), "posterize": Live(curves=effects.STEPS), "invert": Live(curves=effects.INVERT),
        "hdr": Live(over=OFF_BLURRED, blur=0.02), "boost": Live(curves=effects.PUNCH, over=OFF_GREY), "cross": Live(curves=effects.DEVELOPED),
        "heat": Live(GREY, effects.HEAT), "soften": Live(over=MIXED, much=1.0, blur=0.003),
        "holga": Live(GREY, effects.TOY, corners=235 / 255, grain=0.4)}


def space_of(form: QVideoFrameFormat) -> Space:
    """What is not said is guessed from the size, as other players do."""
    said = form.colorSpace()
    return said if said != Space.ColorSpace_Undefined else Space.ColorSpace_BT709 if form.frameHeight() > 576 else Space.ColorSpace_BT601


def to_rgb(space: Space, full: bool, bits: int) -> QMatrix4x4:
    """From YUV samples between 0 and 1 to RGB."""
    red, blue = WEIGHTS.get(space, (0.2126, 0.0722))
    green, most, step = 1 - red - blue, 2 ** bits - 1, 2 ** (bits - 8)
    low, y, c = (0, 1, 1) if full else (16 * step / most, most / (219 * step), most / (224 * step))
    half = 128 * step / most
    rows = ((y, 0, 2 * (1 - red) * c), (y, -2 * blue * (1 - blue) / green * c, -2 * red * (1 - red) / green * c), (y, 2 * (1 - blue) * c, 0))
    return QMatrix4x4(*(v for a, u, w in rows for v in (a, u, w, -a * low - (u + w) * half)), 0, 0, 0, 1)


def _shader(name: str) -> QShader:
    return QShader.fromSerialized(QByteArray((Path(__file__).parent / "shaders" / name).read_bytes()))


def _rows(tables) -> bytes:
    return b"".join(bytes((r, g, b, 255)) for row in tables for r, g, b in zip(*row))


class Screen(QRhiWidget):
    broken = Signal()                           # the graphics card cannot be used
    _settled = Signal()
    began = Signal()                            # the first picture of a film is here
    stepped = Signal(int)
    rescaled = Signal()                         # nearer or further away

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setApi(QRhiWidget.Api.Direct3D11)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._came)
        self.renderFailed.connect(self.broken)
        self._settled.connect(self._listen, Qt.ConnectionType.QueuedConnection)
        self._waiting = 0                       # until the last pictures of the film before have come and gone
        self._image: QImage | None = None       # of a frame the shader cannot read as it is
        self._card = 0
        self._parts: list = []
        self.edits = Edits()                    # turned and mirrored by the user
        self.dark = False                       # in full screen
        self.zoomed = 1.0                       # 1 is all of it, as large as there is room for
        self.offset = QPointF()                 # from the middle, in pixels of the widget
        self._from: QPointF | None = None       # where the mouse holds it
        self._plain = self._bare = False        # nothing changed; nothing changed but the turning
        self._curves: bytes | None = None       # the light, the effect and the screen, one row each
        self._screen = b""
        self._look, self._strength = Live(), 0.0
        self._grain_at = 0.0, 0.0
        self._frame: QVideoFrame | None = None
        self._new = self._light = False         # not on the graphics card yet
        self._laid = None                       # what the textures were made for
        self._planes: list[QRhiTexture] = []
        self._pipe = None
        self.overview = FilmOverview(self)

    # ---- what is shown
    def _came(self, frame: QVideoFrame) -> None:
        if self._waiting:
            return
        if frame.isValid():
            self._image = None if frame.pixelFormat() in LAID else frame.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            first, self._frame, self._new = self._frame is None, frame, True
            self._grain_at = random.random(), random.random()
            if first:
                self.overview.follow()
                self.began.emit()
        self.update()

    def clear(self) -> None:
        self._frame, self._image, self._new, self._from = None, None, False, None
        self._waiting += 1
        self._settled.emit()                    # comes after those that are on their way from the thread of the player
        self.zoomed, self.offset = 1.0, QPointF()
        self.overview.follow()
        self.update()

    def _listen(self) -> None:
        self._waiting -= 1

    @property
    def ready(self) -> bool:
        return self._frame is not None

    def set_look(self, tone: Tone, screen: tuple[bytes, bytes, bytes] | None = None) -> None:
        """The light, colours and effect. screen: the display gamma, or None."""
        self._look, self._strength = LIVE.get(tone.look, Live()), tone.strength / 100 if tone.look else 0.0
        rows = tone.tables(), self._look.curves, screen or SAME
        self._curves = None if not tone.look and all(row == SAME for row in rows) else _rows(rows)
        self._screen = _rows((SAME, SAME, screen or SAME))
        self._new = self._light = True          # the small copies for the blur are made when the picture is sent
        self.update()

    def show_edits(self, edits: Edits) -> None:
        with self._same_place():
            self.edits = edits

    def film(self) -> QSizeF:
        """The size of the film as it is meant to be seen."""
        if self._frame is None:
            return QSizeF()
        size = QSizeF(self._frame.surfaceFormat().viewport().size())
        turned = (self._turn() + self._edits().angle) % 180
        return size.transposed() if turned else size

    def _edits(self) -> Edits:
        return Edits() if self._plain else self.edits

    def _turn(self) -> int:
        """How the film lies in the file, as with a telephone held upright."""
        return self._frame.surfaceFormat().rotation().value if self._frame else 0

    def scale(self) -> float:
        """Pixels of the widget for each pixel of the film."""
        film = self.film()
        if film.isEmpty():
            return 1.0
        return self.zoomed * min(self.width() / film.width(), self.height() / film.height())

    def target(self) -> QRectF:
        size = self.film() * self.scale()
        return QRectF(QPointF(self.width() - size.width(), self.height() - size.height()) / 2 + self.offset, size)

    def _held(self, offset: QPointF) -> QPointF:
        """No further than to the edge of the film."""
        size = self.film() * self.scale()
        x, y = max(0.0, size.width() - self.width()) / 2, max(0.0, size.height() - self.height()) / 2
        return QPointF(min(x, max(-x, offset.x())), min(y, max(-y, offset.y())))

    def drag(self, by: QPointF) -> None:
        self.offset = self._held(self.offset + by)
        self._moved()

    def _moved(self) -> None:
        self.overview.follow()
        self.update()

    def free(self) -> QRectF:
        return QRectF(self.rect())

    @contextmanager
    def _same_place(self):
        """What is in the middle stays there when the film is turned or mirrored."""
        size, before = self.film() * self.scale(), self._edits()
        at = (.5 - self.offset.x() / size.width(), .5 - self.offset.y() / size.height()) if self.zoomed > 1 and not size.isEmpty() else None
        yield
        if at is None:
            self.offset = self._held(self.offset)
            return self._moved()
        self.look_at(QPointF(*self._edits().ahead(*before.behind(*at))))

    def look_at(self, place: QPointF) -> None:
        """A place in the film, in fractions, comes to the middle."""
        size = self.film() * self.scale()
        self.offset = self._held(QPointF((.5 - place.x()) * size.width(), (.5 - place.y()) * size.height()))
        self._moved()

    def zoom(self, factor: float, at: QPointF | None = None) -> None:
        """What is under `at` stays there. 0: all of it."""
        middle = QPointF(self.width(), self.height()) / 2
        away, before = (at or middle) - middle, self.zoomed
        self.zoomed = min(MAX_ZOOM, max(1.0, before * factor)) if factor else 1.0
        self.offset = self._held(away - (away - self.offset) * (self.zoomed / before))
        self._moved()
        self.rescaled.emit()

    def compare(self, on: bool) -> None:
        """The film as it is in the file, for as long as the button is held."""
        with self._same_place():
            self._plain = on

    def still(self) -> QImage:
        """What is shown now, all of it, turned but in its own light. For the automatic fixes and the small effects."""
        if self._frame is None or self.size().isEmpty():
            return QImage()
        was, self.zoomed, self.offset, self._bare = (self.zoomed, self.offset), 1.0, QPointF(), True
        try:
            image, seen, dpr = self.grabFramebuffer(), self.target(), self.devicePixelRatioF()
        finally:
            (self.zoomed, self.offset), self._bare = was, False
            self.update()                       # it was drawn on the same surface as the one that is seen
        image.setDevicePixelRatio(1)
        return image.copy(QRectF(seen.topLeft() * dpr, seen.size() * dpr).toRect().intersected(image.rect()))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.offset = self._held(self.offset)
        self.overview.follow()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        self.update()                           # the theme may be another

    # ---- the mouse, as over a picture
    def wheelEvent(self, e) -> None:
        up = e.angleDelta().y() > 0
        if not e.angleDelta().y():
            return
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(WHEEL_ZOOM if up else 1 / WHEEL_ZOOM, e.position())
        else:
            self.stepped.emit(-1 if up else 1)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._from = e.position()

    def mouseMoveEvent(self, e) -> None:
        if self._from is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.drag(e.position() - self._from)
            self._from = e.position()

    def mouseReleaseEvent(self, e) -> None:
        self._from = None

    def _place(self, target: QRectF) -> QMatrix4x4:
        form, edits = self._frame.surfaceFormat(), self._edits()
        w, h = target.width(), target.height()
        if (self._turn() + edits.angle) % 180:
            w, h = h, w
        m = QMatrix4x4(self.rhi().clipSpaceCorrMatrix())
        m.ortho(0, self.width(), self.height(), 0, -1, 1)
        m.translate(target.center().x(), target.center().y())
        if edits.mirrored:                 # turned first, as with pictures
            m.scale(-1, 1)
        m.rotate(edits.angle, 0, 0, 1)
        if self._image is not None:             # that one is the right way up already
            w, h = (h, w) if self._turn() % 180 else (w, h)
        else:
            if form.isMirrored():
                m.scale(-1, 1)
            m.rotate(self._turn(), 0, 0, 1)
        m.scale(w, h)
        m.translate(-0.5, -0.5)
        return m

    # ---- the graphics card. An error in here would be swallowed by Qt, and nothing drawn ever after
    def initialize(self, _cb) -> None:
        """Also called for every new size, and then what is on the card can still be used."""
        try:
            card = getCppPointer(self.rhi())[0]
            if card != self._card:
                self._pipe = self._laid = None
                self._planes, self._parts, self._card = [], [], card
            self._new = self._light = True
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self._frame = None
            self.broken.emit()

    def releaseResources(self) -> None:
        self._let_go()
        self._card = 0

    def _let_go(self) -> None:
        """Python forgets them, but the card would not."""
        for part in self._parts:
            part.destroy()
        self._pipe = self._laid = None
        self._planes, self._parts = [], []

    def render(self, cb) -> None:
        try:
            self._draw(cb)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self._frame = None
            self.broken.emit()

    def _made(self, laid: tuple, size: QSize) -> None:
        self._let_go()
        rhi, B, stage = self.rhi(), QRhiShaderResourceBinding, QRhiShaderResourceBinding.StageFlag
        self._laid = laid, size
        small = QRhiTexture.Flag.MipMapped | QRhiTexture.Flag.UsedWithGenerateMips      # smaller copies, for what is blurred
        self._planes = [rhi.newTexture(kind, QSize((size.width() + x - 1) // x, (size.height() + y - 1) // y), 1, small) for kind, x, y in laid[0]]
        self._table, self._noise = rhi.newTexture(T.RGBA8, QSize(256, 3)), rhi.newTexture(T.R8, QSize(GRAIN, GRAIN))
        self._values = rhi.newBuffer(QRhiBuffer.Type.Dynamic, QRhiBuffer.UsageFlag.UniformBuffer, UNIFORM)
        smooth, edge = QRhiSampler.Filter.Linear, QRhiSampler.AddressMode.ClampToEdge
        again = QRhiSampler.AddressMode.Repeat
        self._sampler, self._tiled = rhi.newSampler(smooth, smooth, smooth, edge, edge), rhi.newSampler(smooth, smooth, QRhiSampler.Filter.None_, again, again)
        self._small_values = rhi.newBuffer(QRhiBuffer.Type.Dynamic, QRhiBuffer.UsageFlag.UniformBuffer, UNIFORM)        # for the overview
        for part in (*self._planes, self._table, self._noise, self._values, self._small_values, self._sampler, self._tiled):
            self._parts.append(part)
            if not part.create():
                raise RuntimeError(f"{type(part).__name__} {size.width()} x {size.height()}")
        shown = (self._planes + self._planes[-1:] * 2)[:3]
        self._bound, self._small_bound = rhi.newShaderResourceBindings(), rhi.newShaderResourceBindings()
        for bound, values in ((self._bound, self._values), (self._small_bound, self._small_values)):
            bound.setBindings([B.uniformBuffer(0, stage.VertexStage | stage.FragmentStage, values),
                               *(B.sampledTexture(n + 1, stage.FragmentStage, t, self._sampler) for n, t in enumerate((*shown, self._table))),
                               B.sampledTexture(5, stage.FragmentStage, self._noise, self._tiled)])
            bound.create()
        pipe = rhi.newGraphicsPipeline()
        self._parts += [self._bound, self._small_bound, pipe]
        pipe.setTopology(QRhiGraphicsPipeline.Topology.TriangleStrip)
        pipe.setShaderStages([QRhiShaderStage(QRhiShaderStage.Type.Vertex, _shader("film.vert.qsb")),
                              QRhiShaderStage(QRhiShaderStage.Type.Fragment, _shader("film.frag.qsb"))])
        pipe.setVertexInputLayout(QRhiVertexInputLayout())
        pipe.setShaderResourceBindings(self._bound)
        pipe.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        if not pipe.create():
            raise RuntimeError("pipeline")
        self._pipe, self._new, self._light, self._speckled = pipe, True, True, False

    def _upload(self, batch, laid: tuple) -> bool:
        """The planes of the frame. False when it could not be read; the last one then stays."""
        frame, planes = self._frame, []
        if laid is PLAIN:
            image = self._image
            planes = [(bytes(image.constBits()), image.bytesPerLine())]
        elif frame.map(QVideoFrame.MapMode.ReadOnly):
            planes = [(bytes(frame.bits(n)), frame.bytesPerLine(n)) for n in range(len(laid[0]))]
            frame.unmap()
        for texture, (data, stride) in zip(self._planes, planes):
            part = QRhiTextureSubresourceUploadDescription(data)
            part.setDataStride(stride)
            batch.uploadTexture(texture, QRhiTextureUploadDescription(QRhiTextureUploadEntry(0, 0, part)))
            if self._look.blur and self._strength:
                batch.generateMips(texture)
        return bool(planes)

    def _send(self, batch, texture: QRhiTexture, data: bytes) -> None:
        batch.uploadTexture(texture, QRhiTextureUploadDescription(QRhiTextureUploadEntry(0, 0, QRhiTextureSubresourceUploadDescription(data))))

    def _draw(self, cb) -> None:
        batch, frame = self.rhi().nextResourceUpdateBatch(), self._frame
        small = None if self._bare or frame is None else self.overview.film_at()
        if frame is not None:
            form = frame.surfaceFormat()
            laid = LAID.get(frame.pixelFormat(), PLAIN)
            size = frame.size() if self._image is None else self._image.size()
            if size.isEmpty():
                raise RuntimeError("an empty picture")
            if self._pipe is None or self._laid != (laid, size):
                self._made(laid, size)
            if self._new and self._upload(batch, laid):
                self._new = False
            as_it_is = self._plain or self._bare
            curves = (self._screen if self._plain else None) if as_it_is else self._curves
            if curves and (self._light or as_it_is):
                self._send(batch, self._table, curves)
            self._light = as_it_is              # its own come back afterwards
            if self._look.grain and not self._speckled:
                self._send(batch, self._noise, random.Random(1).randbytes(GRAIN * GRAIN))
                self._speckled = True
            batch.updateDynamicBuffer(self._values, 0, UNIFORM, self._uniforms(form, laid, bool(curves), self.target()))
            if small:
                batch.updateDynamicBuffer(self._small_values, 0, UNIFORM, self._uniforms(form, laid, bool(curves), small))
        cb.beginPass(self.renderTarget(), QColor(Qt.GlobalColor.black) if self.dark else QColor(theme().canvas), QRhiDepthStencilClearValue(1.0, 0), batch)
        if frame is not None:
            size = self.renderTarget().pixelSize()
            cb.setGraphicsPipeline(self._pipe)
            cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
            cb.setShaderResources()
            cb.draw(4)
            if small:                           # it goes on in there as well
                cb.setShaderResources(self._small_bound)
                cb.draw(4)
        cb.endPass()

    def _uniforms(self, form: QVideoFrameFormat, laid: tuple, curved: bool, target: QRectF) -> bytes:
        planes, scale, bits = laid
        full = form.colorRange() == QVideoFrameFormat.ColorRange.ColorRange_Full
        seen, size = (form.viewport(), form.frameSize()) if self._image is None else (self._image.rect(), self._image.size())
        light = HDR.get(form.colorTransfer(), 0.0) if laid is not PLAIN else 0.0
        k, strength = self._look, 0.0 if self._plain or self._bare else self._strength
        long = max(seen.width(), seen.height())
        radius, grain = max(1.0, k.blur * long), long / GRAIN_ACROSS * GRAIN
        return struct.pack("72f", *self._place(target).data(), *to_rgb(space_of(form), full, bits).data(), *QMatrix4x4(*BT2020_TO_709).data(),
                           seen.x() / size.width(), seen.y() / size.height(), seen.width() / size.width(), seen.height() / size.height(),
                           len(planes), light, scale, float(curved),
                           k.grey, k.over, k.much, strength,
                           k.corners, k.grain, *self._grain_at,
                           max(0.0, math.log2(radius) - 1), radius / 2 / size.width(), radius / 2 / size.height(), 0.0,
                           seen.width() / grain, seen.height() / grain, 0.0, 0.0)
