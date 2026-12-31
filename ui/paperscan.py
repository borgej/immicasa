"""Old paper photos on the scanner glass: find them all, straighten and cut each one out, and save every
picture as its own file. The scan itself is never changed; only copies are written."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QSplitter, QVBoxLayout, QWidget

from core import config, paperscan
from core.language import tr
from ui.day import DayField
from ui.dialogs import buttons
from ui.glass import Dialog, Message
from ui.tasks import Tasks
from ui.theme import Button, Check, theme


@dataclass
class Look:
    """What the whole batch should be like: where, what to call them, when, and how."""
    folder: str = ""                                        # where the copies go
    prefix: str = tr("Papirbilde")                          # every file name begins with it
    day: str = ""                                           # yyyy-MM-dd; empty means today
    frame: bool = False                                     # the white frame around the photo comes along
    revive: bool = False                                    # faded colors are brought back in the copy

    @classmethod
    def kept(cls, stored: dict) -> Look:
        """From the settings, where anything may stand."""
        usual, known = cls(), {f.name for f in fields(cls)}
        return replace(usual, **{k: v for k, v in stored.items() if k in known and type(v) is type(getattr(usual, k))})

    @property
    def stored(self) -> dict:
        return asdict(self)


class ScanView(QWidget):
    """The scan and its frames. Drag a corner to straighten, the handle above the top edge to turn,
    the middle to move, draw a new frame on the empty glass, Delete removes the selected one, Enter
    approves it, and the arrow keys page between them."""

    changed = Signal()

    HANDLE = 26          # pixels from the edge out to the turn handle
    HIT = 10             # pixels around a corner or the handle that still counts as a hit
    MIN_SIDE = 8         # image pixels, so a frame cannot be dragged into nothing

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QImage()
        self.frames: list[paperscan.Frame] = []
        self.selected = -1
        self._drag = None                     # what is being dragged now: corner, turn, move or draw
        self._from = (0.0, 0.0)               # where the drag started, in image coordinates
        self._shape = None                    # the frame as it was when the drag started
        self._draw = None                     # the rectangle being drawn, two corners
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 240)

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.selected = -1
        self.update()

    def set_frames(self, frames: list[paperscan.Frame]) -> None:
        self.frames = frames
        self.selected = 0 if frames else -1
        self.update()
        self.changed.emit()

    # ---- mapping between the widget and the scan
    def _fit(self) -> tuple[float, float, float]:
        """The scale of the scan in the widget, and where it lies."""
        if self.image.isNull():
            return 1.0, 0.0, 0.0
        s = min(self.width() / self.image.width(), self.height() / self.image.height())
        return s, (self.width() - self.image.width() * s) / 2, (self.height() - self.image.height() * s) / 2

    def _widget(self, x: float, y: float) -> QPointF:
        s, ox, oy = self._fit()
        return QPointF(ox + x * s, oy + y * s)

    def _image(self, pos: QPointF) -> tuple[float, float]:
        s, ox, oy = self._fit()
        return (pos.x() - ox) / s, (pos.y() - oy) / s

    @staticmethod
    def _unit(x: float, y: float) -> tuple[float, float]:
        length = math.hypot(x, y)
        return (x / length, y / length) if length > 1e-9 else (1.0, 0.0)

    @staticmethod
    def _round(pts) -> list[tuple[float, float]]:
        """The points in one round order, so that drawing them makes one simple shape."""
        cx = sum(x for x, _ in pts) / len(pts)
        cy = sum(y for _, y in pts) / len(pts)
        return sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))

    def _edge_mid(self, frame: paperscan.Frame) -> tuple[float, float]:
        """The middle of the edge that lies highest up, in image coordinates."""
        c = frame.corners
        best, spot = None, (0.0, 0.0)
        for i in range(len(c)):
            x0, y0 = c[i]
            x1, y1 = c[(i + 1) % len(c)]
            if best is None or (y0 + y1) / 2 < best:
                best, spot = (y0 + y1) / 2, ((x0 + x1) / 2, (y0 + y1) / 2)
        return spot

    def _turn_spot(self, frame: paperscan.Frame) -> QPointF:
        """The turn handle: above the highest edge, away from the centre of the frame."""
        mid, (cx, cy) = self._edge_mid(frame), frame.center
        dx, dy = mid[0] - cx, mid[1] - cy
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return self._widget(*mid)
        off = self.HANDLE / self._fit()[0]
        return self._widget(mid[0] + dx / length * off, mid[1] + dy / length * off)

    def _inside(self, frame: paperscan.Frame, ip) -> bool:
        path = QPainterPath()
        path.moveTo(*frame.corners[0])
        for x, y in frame.corners[1:]:
            path.lineTo(x, y)
        path.closeSubpath()
        return path.contains(QPointF(ip[0], ip[1]))

    # ---- drawing
    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.fillRect(self.rect(), t.panel)
        if self.image.isNull():
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        s, ox, oy = self._fit()
        p.drawImage(QRectF(ox, oy, self.image.width() * s, self.image.height() * s), self.image)
        for n, frame in enumerate(self.frames):
            chosen = n == self.selected
            colour = t.accent if frame.sure else t.yellow
            p.setPen(QPen(colour, 2.5 if chosen else 1.8,
                          Qt.PenStyle.SolidLine if frame.sure else Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(QPolygonF([self._widget(x, y) for x, y in frame.corners]))
            spot = self._widget(*frame.center)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawEllipse(spot, 9, 9)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(spot.x() - 9, spot.y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, str(n + 1))
            if chosen:
                self._handles(p, frame)
        if self._draw:
            (x0, y0), (x1, y1) = self._draw
            a, b = self._widget(x0, y0), self._widget(x1, y1)
            p.setPen(QPen(t.accent, 1.5, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(a, b).normalized())
        p.end()

    def _handles(self, p: QPainter, frame: paperscan.Frame) -> None:
        t = theme()
        for x, y in frame.corners:
            c = self._widget(x, y)
            p.setPen(QPen(t.accent, 1.5))
            p.setBrush(QColor("#ffffff"))
            p.drawRect(QRectF(c.x() - 4.5, c.y() - 4.5, 9, 9))
        mid, spot = self._widget(*self._edge_mid(frame)), self._turn_spot(frame)
        p.setPen(QPen(t.accent, 1.5))
        p.drawLine(mid, spot)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(spot, 6, 6)

    # ---- the mouse
    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        pos = e.position()
        ip = self._image(pos)
        hit = self.HIT / self._fit()[0]
        if 0 <= self.selected < len(self.frames):
            frame = self.frames[self.selected]
            if (pos - self._turn_spot(frame)).manhattanLength() <= self.HIT:
                cx, cy = frame.center
                self._drag, self._from = "turn", (cx, cy, math.atan2(ip[1] - cy, ip[0] - cx))
                self._shape = [tuple(c) for c in frame.corners]
                return
            for i, (x, y) in enumerate(frame.corners):
                if math.hypot(x - ip[0], y - ip[1]) <= hit:
                    a = frame.corners[(i + 2) % 4]
                    u = self._unit(frame.corners[i][0] - frame.corners[(i - 1) % 4][0],
                                   frame.corners[i][1] - frame.corners[(i - 1) % 4][1])
                    v = self._unit(frame.corners[(i + 1) % 4][0] - frame.corners[i][0],
                                   frame.corners[(i + 1) % 4][1] - frame.corners[i][1])
                    self._drag = "corner"
                    self._from = (a[0], a[1], u[0], u[1], v[0], v[1])
                    self._shape = [tuple(c) for c in frame.corners]
                    return
        for n, frame in enumerate(self.frames):        # another frame: select it and move it
            if self._inside(frame, ip):
                self.selected = n
                self._drag, self._from = "move", ip
                self._shape = [tuple(c) for c in frame.corners]
                self.changed.emit()
                self.update()
                return
        self._drag, self._draw = "draw", [ip, ip]     # the empty glass: a new frame
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._drag is None:
            return
        if self._drag == "draw":
            self._draw[1] = self._image(e.position())
            self.update()
            return
        if not (0 <= self.selected < len(self.frames)):
            return
        frame = self.frames[self.selected]
        ip = self._image(e.position())
        if self._drag == "turn":
            cx, cy, a0 = self._from
            d = math.atan2(ip[1] - cy, ip[0] - cx) - a0
            frame.corners = [(cx + (x - cx) * math.cos(d) - (y - cy) * math.sin(d),
                              cy + (x - cx) * math.sin(d) + (y - cy) * math.cos(d)) for x, y in self._shape]
            frame.angle = paperscan.tilt(frame.corners)
        elif self._drag == "corner":
            ax, ay, ux, uy, vx, vy = self._from
            s = (ip[0] - ax) * ux + (ip[1] - ay) * uy
            t = (ip[0] - ax) * vx + (ip[1] - ay) * vy
            s = max(self.MIN_SIDE, s) if s >= 0 else min(-self.MIN_SIDE, s)
            t = max(self.MIN_SIDE, t) if t >= 0 else min(-self.MIN_SIDE, t)
            frame.corners = self._round([(ax, ay), (ax + s * ux, ay + s * uy),
                                         (ax + s * ux + t * vx, ay + s * uy + t * vy), (ax + t * vx, ay + t * vy)])
            frame.angle = paperscan.tilt(frame.corners)
        elif self._drag == "move":
            dx, dy = ip[0] - self._from[0], ip[1] - self._from[1]
            frame.corners = [(x + dx, y + dy) for x, y in self._shape]
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._drag == "draw" and self._draw:
            (x0, y0), (x1, y1) = self._draw
            if abs(x1 - x0) >= self.MIN_SIDE and abs(y1 - y0) >= self.MIN_SIDE:
                corners = self._round([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
                self.frames.append(paperscan.Frame(corners, paperscan.tilt(corners)))
                self.selected = len(self.frames) - 1
                self.changed.emit()
        self._drag, self._draw = None, None
        self.update()

    def keyPressEvent(self, e) -> None:
        if not self.frames:
            return super().keyPressEvent(e)
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= self.selected < len(self.frames) and not self.frames[self.selected].sure:
                self.frames[self.selected].sure = True      # approved: it does not need a second look
                self.changed.emit()
                self.update()
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if 0 <= self.selected < len(self.frames):
                del self.frames[self.selected]
                self.selected = min(self.selected, len(self.frames) - 1)
                self.changed.emit()
                self.update()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self.selected = (self.selected - 1) % len(self.frames)
            self.changed.emit()
            self.update()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self.selected = (self.selected + 1) % len(self.frames)
            self.changed.emit()
            self.update()
        else:
            super().keyPressEvent(e)


class ScanDialog(Dialog):
    """All the paper photos on the scanner glass, each cut out and saved as its own file. The settings
    for the next batch are in `look`, and how many were saved in `saved`."""

    def __init__(self, parent, image: QImage, last: Look = Look()):
        super().__init__(parent)
        self.setWindowTitle(tr("Papirskanning"))
        self.image, self.look = image, replace(last)
        cap = 1600                                      # the preview never needs more than this
        if max(image.width(), image.height()) <= cap:
            self._small, self._scale = image, 1.0
        else:
            self._small = image.scaled(cap, cap, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.FastTransformation)
            self._scale = self._small.width() / image.width()
        self.saved = 0
        self._saving = False
        self.tasks = Tasks(self)
        self.frames = [paperscan.Frame(f.corners, f.angle, turn=2 if f.upright is False else 0, sure=f.sure)
                       for f in paperscan.find(image)]
        title = QLabel(tr("Papirskanning"))
        title.setProperty("title", True)
        hint = QLabel(tr("Dra i hjørnene for å rette, Enter godkjenner det valgte, Delete fjerner det. "
                         "Du kan også tegne en ny ramme."), wordWrap=True)
        hint.setProperty("muted", True)
        self.view = ScanView()
        self.view.set_image(image)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(240, 180)
        seen = QLabel(tr("Slik blir det lagret"))
        seen.setProperty("muted", True)
        self.count = QLabel()
        self.count.setProperty("muted", True)
        self.where = QLineEdit(self.look.folder)
        b_where = Button("folder", tip=tr("Velg mappe å lagre i"), slot=self._choose_folder, kind="plain")
        label_where = QLabel(tr("&Mappe"))
        label_where.setBuddy(self.where)
        self.name = QLineEdit(self.look.prefix)
        label_name = QLabel(tr("&Filnavn"))
        label_name.setBuddy(self.name)
        day = QDate.fromString(self.look.day, "yyyy-MM-dd")
        self.day = DayField(day if day.isValid() else QDate.currentDate())
        label_day = QLabel(tr("&Dato"))
        label_day.setBuddy(self.day)
        self.white = Check(tr("Ta med den &hvite rammen"))
        self.white.setChecked(self.look.frame)
        self.colours = Check(tr("&Gjenopprett farger"))
        self.colours.setChecked(self.look.revive)
        self.colours.setToolTip(tr("Farger som har bleket blir stronger i kopien. Originalen beholdt som den er."))
        self.yes, row = buttons(self, tr("&Lagre alle"), glyph="save")
        self.yes.setDefault(False)                # Enter approves the selected frame, it does not save
        self.yes.clicked.disconnect()
        self.yes.clicked.connect(self._save)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(8)
        whole.addWidget(title)
        whole.addWidget(hint)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.view)
        side = QWidget()
        sides = QVBoxLayout(side)
        sides.setContentsMargins(8, 0, 0, 0)
        sides.addWidget(seen)
        sides.addWidget(self.preview, 1)
        sides.addWidget(self.count)
        split.addWidget(side)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        whole.addWidget(split, 1)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label_where)
        top.addWidget(self.where, 2)
        top.addWidget(b_where)
        top.addSpacing(12)
        top.addWidget(label_name)
        top.addWidget(self.name, 1)
        top.addSpacing(12)
        top.addWidget(label_day)
        top.addWidget(self.day)
        whole.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        bottom.addWidget(self.white)
        bottom.addWidget(self.colours)
        bottom.addStretch()
        whole.addLayout(bottom)
        whole.addLayout(row)
        self.resize(980, 640)
        self.view.changed.connect(self._refresh)
        self.view.set_frames(self.frames)        # after the preview exists, so the first frame is shown
        self.view.setFocus()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "preview"):
            self._show_preview()

    def closeEvent(self, e) -> None:
        if self._saving:
            e.ignore()                       # the batch finishes first; the files are still written
            return
        super().closeEvent(e)

    def _refresh(self) -> None:
        n, unsure = len(self.frames), sum(1 for f in self.frames if not f.sure)
        if not n:
            self.count.setText(tr("Ingen bilder funnet — tegn en ramme rundt et bilde."))
        elif unsure:
            self.count.setText(tr("{n} bilder, {m} å se over", n=n, m=unsure))
        else:
            self.count.setText(tr("{n} bilder på flaten", n=n))
        self._show_preview()

    def _show_preview(self) -> None:
        if not (0 <= self.view.selected < len(self.frames)):
            self.preview.clear()
            return
        frame = self.frames[self.view.selected]
        corners = [(x * self._scale, y * self._scale) for x, y in frame.corners]
        piece = paperscan.cut(self._small, corners, frame.angle, frame.turn, frame.mirror)
        if piece is None:
            self.preview.clear()
            return
        room = self.preview.size()
        self.preview.setPixmap(QPixmap.fromImage(piece).scaled(room.width() - 8, room.height() - 8,
                                                               Qt.AspectRatioMode.KeepAspectRatio,
                                                               Qt.TransformationMode.SmoothTransformation))

    def _choose_folder(self) -> None:
        start = self.where.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, tr("Velg mappe å lagre i"), start)
        if folder:
            self.where.setText(folder)

    def _look(self) -> Look:
        return Look(folder=self.where.text().strip(), prefix=self.name.text().strip(),
                    day=self.day.date().toString("yyyy-MM-dd"), frame=self.white.isChecked(),
                    revive=self.colours.isChecked())

    def _save(self) -> None:
        if self._saving:
            return
        if not self.frames:
            return Message.warning(self, tr("Papirskanning"), tr("Ingen rammer å lagre."))
        if not self.where.text().strip():
            return Message.warning(self, tr("Papirskanning"), tr("Velg en mappe å lagre i."))
        self.look = self._look()
        moment = self.day.date().toString("yyyy-MM-dd") + "T12:00:00"     # ISO 8601, the way the rest of the app writes it
        frames = [paperscan.Frame(list(f.corners), f.angle, f.turn, f.mirror, f.sure) for f in self.frames]
        total = len(frames)
        self._saving = True
        self.yes.setEnabled(False)
        self.view.setEnabled(False)             # nothing is edited while the copies are being written

        def work():
            return paperscan.save_all(self.image, frames, Path(self.look.folder), self.look.prefix, moment,
                                      self.look.revive, config.SCAN_FRAME if self.look.frame else 0.0)

        def done(result):
            self._saving = False
            self.yes.setEnabled(True)
            self.view.setEnabled(True)
            self.saved, errors = result
            if not errors:
                return self.accept()
            text = (tr("{saved} av {total} ble lagret.", saved=self.saved, total=total) if self.saved
                    else tr("Ingen av bildene ble lagret."))
            return Message.warning(self, tr("Papirskanning"), text + "\n" + "\n".join(errors))

        def failed(exc):
            self._saving = False
            self.yes.setEnabled(True)
            self.view.setEnabled(True)
            Message.warning(self, tr("Papirskanning"), tr("Kunne ikke lagre: {why}", why=exc))

        self.tasks.run(work, done, failed)