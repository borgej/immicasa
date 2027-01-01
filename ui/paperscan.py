"""Old paper photos on the scanner glass: choose the scanner and its settings, scan, then find them all,
straighten and cut each one out, and save every picture as its own file. The scan itself is never changed;
only copies are written."""

from __future__ import annotations

import math
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import config, flatbed, paperscan
from core.language import many, tr
from ui import render
from ui.day import DayField
from ui.dialogs import buttons
from ui.glass import Dialog, Message
from ui.tasks import Tasks
from ui.theme import Button, Check, Choice, signed, theme


@dataclass
class Look:
    """What the whole batch should be like: where, what to call them, when, and how. The scanner and its
    settings for the next scan are kept here too."""
    folder: str = ""                                        # where the copies go
    prefix: str = tr("Papirbilde")                          # every file name begins with it
    day: str = ""                                           # yyyy-MM-dd; empty means today
    frame: bool = False                                     # the white frame around the photo comes along
    revive: bool = False                                    # faded colors are brought back in the copy
    scanner: str = ""                                       # which scanner was chosen
    dpi: int = config.SCAN_DPI_USUAL                        # how finely it scans
    colour: str = config.SCAN_COLOUR_USUAL                  # "color", "gray" or "bw"

    @classmethod
    def kept(cls, stored: dict) -> Look:
        """From the settings, where anything may stand."""
        usual, known = cls(), {f.name for f in fields(cls)}
        out = replace(usual, **{k: v for k, v in stored.items() if k in known and type(v) is type(getattr(usual, k))})
        if out.dpi not in config.SCAN_DPI:
            out.dpi = config.SCAN_DPI_USUAL
        if out.colour not in flatbed.COLOURS:
            out.colour = config.SCAN_COLOUR_USUAL
        return out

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

    def turn_selected(self, step: int) -> None:
        """A quarter turn clockwise (1) or counter-clockwise (-1) on the selected picture."""
        if 0 <= self.selected < len(self.frames):
            self.frames[self.selected].turn = (self.frames[self.selected].turn + step) % 4
            self.changed.emit()
            self.update()

    def flip_selected(self) -> None:
        """Mirror the selected picture left to right."""
        if 0 <= self.selected < len(self.frames):
            frame = self.frames[self.selected]
            frame.mirror = (not frame.mirror[0], frame.mirror[1])
            self.changed.emit()
            self.update()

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
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.turn_selected(-1 if key == Qt.Key.Key_Left else 1)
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
    """The wizard for paper photos: choose the scanner and its settings, scan the glass, review the
    pictures (starting with the ones ImmiCasa is unsure about), and save each as its own file.
    With an `image` already at hand the review and save page is shown straight away. A saved batch
    is followed by the next: the wizard stays open and goes back to the glass, so batch after batch
    can be scanned. The settings for the next batch are in `look`, and the running total of the
    copies saved in `saved`."""

    STEPS = 4

    def __init__(self, parent, image: QImage | None = None, last: Look | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Fotoskanning"))
        self.look = replace(last) if last is not None else Look()
        self.image = QImage()
        self._small = QImage()
        self._scale = 1.0
        self.frames: list[paperscan.Frame] = []
        self.saved = 0
        self._saving = False
        self._scanning = False
        self._listing = False
        self._started = False
        self._closed = False
        self._closing = False
        self._stop = None
        self._list_stop = threading.Event()
        stops = [self._list_stop, None]             # the background work hears about it if the dialog is destroyed
        self._stops = stops
        self.destroyed.connect(lambda *_: [e.set() for e in stops if e is not None])
        self._temp_dir: Path | None = None
        self.device: flatbed.Device | None = None
        self._scanned = False                     # the batch came from the glass, so the next one follows
        self.tasks = Tasks(self)

        self._wizard = image is None
        whole = QVBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(8)
        self.steps = self._make_steps()
        self.steps.setVisible(self._wizard)
        whole.addWidget(self.steps)
        self.pages = QStackedWidget()
        whole.addWidget(self.pages, 1)
        self.pages.addWidget(self._make_pick_page())
        self.pages.addWidget(self._make_settings_page())
        self.pages.addWidget(self._make_scan_page())
        self.pages.addWidget(self._make_sheet_page())
        self.resize(980, 640)

        if image is not None:
            self._set_image(image)
            self._go(3)
        else:
            self._go(0)

    # ---- the step line across the top
    def _make_steps(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 4)
        row.setSpacing(8)
        self._step_labels: list[QLabel] = []
        names = (tr("Skanner"), tr("Innstillinger"), tr("Skann"), tr("Se over og lagre"))
        for i, name in enumerate(names):
            if i:
                arrow = QLabel("›")
                arrow.setProperty("muted", True)
                row.addWidget(arrow)
            label = QLabel(f"{i + 1}  {name}")
            label.setProperty("muted", True)
            row.addWidget(label)
            self._step_labels.append(label)
        row.addStretch()
        return bar

    def _go(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, label in enumerate(self._step_labels):
            label.setProperty("heading" if i == index else "muted", i == index)
            label.setProperty("muted", i != index)
            label.style().unpolish(label)
            label.style().polish(label)
        defaults = [(self.pick_next, 0), (self.settings_next, 1), (self.scan_go, 2)]
        for button, page in defaults:
            button.setDefault(page == index)
        if index == 2:
            self._show_summary()
        if index == 3:
            self.view.setFocus()
        elif index == 0:
            (self.pick_next if self.pick_next.isEnabled() else self.open_file).setFocus()
        elif index == 1:
            self.dpi.setFocus()
        else:
            (self.scan_go if self.scan_go.isEnabled() else self.scan_back).setFocus()

    # ---- page 1: which scanner
    def _make_pick_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        card = QWidget()
        card.setFixedWidth(620)
        body = QVBoxLayout(card)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        title = QLabel(tr("Velg skanner"))
        title.setProperty("title", True)
        intro = QLabel(tr("ImmiCasa bruker skanneren du velger her. Den må være slått på og koblet til PC-en."), wordWrap=True)
        intro.setProperty("muted", True)
        label = QLabel(tr("S&kanner"))
        self.scanner_choice = Choice()
        label.setBuddy(self.scanner_choice)
        self.refresh = Button("refresh", tr("Finn skanne&re"), tip=tr("Finn skannere på nytt"),
                              slot=lambda: self._find_scanners(again=True), kind="plain")
        self.refresh.setAutoDefault(False)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label)
        row.addWidget(self.scanner_choice, 1)
        row.addWidget(self.refresh)
        self.scanner_note = QLabel()
        self.scanner_note.setProperty("muted", True)
        self.scanner_note.setWordWrap(True)
        body.addWidget(title)
        body.addWidget(intro)
        body.addSpacing(6)
        body.addLayout(row)
        body.addWidget(self.scanner_note)
        body.addStretch()
        self.open_file = QPushButton(tr("&Åpne en ferdig skannet fil …"))
        self.open_file.setAutoDefault(False)
        signed(self.open_file, "folder")
        self.open_file.clicked.connect(self._choose_file)
        cancel = QPushButton(tr("&Avbryt"))
        cancel.setAutoDefault(False)
        signed(cancel, "close")
        cancel.clicked.connect(self.reject)
        self.pick_next = QPushButton(tr("&Neste"))
        self.pick_next.setProperty("kind", "primary")
        self.pick_next.setAutoDefault(False)
        signed(self.pick_next, "right")
        self.pick_next.clicked.connect(self._next_from_scanner)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(self.open_file)
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(self.pick_next)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        outer.addLayout(foot)
        return page

    def _find_scanners(self, again: bool = False) -> None:
        if self._closed or self._listing:
            return
        self._listing = True
        self.scanner_note.setText(tr("Leter etter skannere …"))
        self.refresh.setEnabled(False)
        self.pick_next.setEnabled(False)
        if again:
            self.scanner_choice.clear()
        self._list_stop = threading.Event()
        self._stops[0] = self._list_stop
        stop = self._list_stop
        self.tasks.run(lambda: flatbed.available(stop=stop), self._found_scanners, self._scanners_failed)

    def _found_scanners(self, devices) -> None:
        self._listing = False
        if self._closed:
            return
        self.refresh.setEnabled(True)
        self.scanner_choice.clear()
        for device in devices:
            self.scanner_choice.addItem(device.name, device.id)
        if not devices:
            self.scanner_note.setText(tr("Fant ingen skanner. Kontroller at den er slått på og tilkoblet."))
            self.pick_next.setEnabled(False)
            if self.pages.currentIndex() == 0 and self.isVisible():
                self.open_file.setFocus()
            return
        wanted = self.look.scanner
        at = self.scanner_choice.findData(wanted)
        self.scanner_choice.setCurrentIndex(at if at >= 0 else 0)
        self.scanner_note.setText("")
        self.pick_next.setEnabled(True)
        if self.pages.currentIndex() == 0 and self.isVisible():
            self.pick_next.setFocus()

    def _scanners_failed(self, exc) -> None:
        self._listing = False
        if self._closed:
            return
        self.refresh.setEnabled(True)
        self.scanner_choice.clear()
        self.scanner_note.setText(str(exc))
        self.pick_next.setEnabled(False)

    def _next_from_scanner(self) -> None:
        if not self.scanner_choice.count():
            return
        self.look.scanner = self.scanner_choice.currentData()
        self.device = flatbed.Device(self.look.scanner, self.scanner_choice.currentText())
        at = self.dpi.findData(self.look.dpi)
        self.dpi.setCurrentIndex(at if at >= 0 else 0)
        at = self.colour.findData(self.look.colour)
        self.colour.setCurrentIndex(at if at >= 0 else 0)
        self._go(1)

    def _choose_file(self) -> None:
        where = QFileDialog.getOpenFileName(self, tr("Velg et skannet ark"), "",
                                            tr("Bilder (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp)"))[0]
        if not where:
            return
        image = render.in_file(where)
        if image.isNull():
            return Message.warning(self, tr("Fotoskanning"), tr("Det skannede arket kunne ikke leses."))
        self._set_image(image)
        self._go(3)

    # ---- page 2: scanner settings
    def _make_settings_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        card = QWidget()
        card.setFixedWidth(620)
        body = QVBoxLayout(card)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        title = QLabel(tr("Skanninnstillinger"))
        title.setProperty("title", True)
        self.dpi = Choice()
        for value in config.SCAN_DPI:
            self.dpi.addItem(f"{value} dpi", value)
        self.dpi.setCurrentIndex(max(0, self.dpi.findData(self.look.dpi)))
        label_dpi = QLabel(tr("&Oppløsning"))
        label_dpi.setBuddy(self.dpi)
        dpi_hint = QLabel(tr("300 dpi passer til de fleste papirbilder."))
        dpi_hint.setProperty("muted", True)
        self.colour = Choice()
        for text, value in ((tr("Farger"), "color"), (tr("Gråtoner"), "gray"), (tr("Svart-hvitt"), "bw")):
            self.colour.addItem(text, value)
        self.colour.setCurrentIndex(max(0, self.colour.findData(self.look.colour)))
        label_colour = QLabel(tr("Farge&valg"))
        label_colour.setBuddy(self.colour)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.addWidget(label_dpi, 0, 0)
        grid.addWidget(label_colour, 0, 1)
        grid.addWidget(self.dpi, 1, 0)
        grid.addWidget(self.colour, 1, 1)
        grid.addWidget(dpi_hint, 2, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        body.addWidget(title)
        body.addSpacing(6)
        body.addLayout(grid)
        body.addStretch()
        back = QPushButton(tr("&Tilbake"))
        back.setAutoDefault(False)
        signed(back, "back")
        back.clicked.connect(lambda: self._go(0))
        cancel = QPushButton(tr("&Avbryt"))
        cancel.setAutoDefault(False)
        signed(cancel, "close")
        cancel.clicked.connect(self.reject)
        self.settings_next = QPushButton(tr("&Neste"))
        self.settings_next.setProperty("kind", "primary")
        self.settings_next.setAutoDefault(False)
        signed(self.settings_next, "right")
        self.settings_next.clicked.connect(self._next_from_settings)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(back)
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(self.settings_next)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        outer.addLayout(foot)
        return page

    def _next_from_settings(self) -> None:
        self.look.dpi = int(self.dpi.currentData())
        self.look.colour = self.colour.currentData()
        self._go(2)

    # ---- page 3: put the photos on the glass and scan
    def _make_scan_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        card = QWidget()
        card.setFixedWidth(620)
        body = QVBoxLayout(card)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        title = QLabel(tr("Legg bildene på glasset"))
        title.setProperty("title", True)
        how = QLabel(tr("Legg papirbildene på glasset med litt luft mellom seg, og lukk lokket. Trykk Skann."), wordWrap=True)
        how.setProperty("muted", True)
        self.scan_summary = QLabel()
        self.scan_summary.setProperty("muted", True)
        self.scan_go = QPushButton(tr("&Skann"))
        self.scan_go.setProperty("kind", "primary")
        self.scan_go.setAutoDefault(False)
        self.scan_go.setMinimumWidth(180)
        self.scan_go.setMinimumHeight(38)
        signed(self.scan_go, "crop")
        self.scan_go.clicked.connect(self._start_scan)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedWidth(220)
        self.busy.hide()
        self.scan_note = QLabel()
        self.scan_note.setProperty("muted", True)
        self.scan_note.setWordWrap(True)
        go_row = QHBoxLayout()
        go_row.addWidget(self.scan_go)
        go_row.addWidget(self.busy)
        go_row.addStretch()
        body.addWidget(title)
        body.addWidget(how)
        body.addWidget(self.scan_summary)
        body.addSpacing(8)
        body.addLayout(go_row)
        body.addWidget(self.scan_note)
        body.addStretch()
        self.scan_back = QPushButton(tr("&Tilbake"))
        self.scan_back.setAutoDefault(False)
        signed(self.scan_back, "back")
        self.scan_back.clicked.connect(lambda: self._go(1))
        self.scan_cancel = QPushButton(tr("&Avbryt"))
        self.scan_cancel.setAutoDefault(False)
        signed(self.scan_cancel, "close")
        self.scan_cancel.clicked.connect(self._cancel_pressed)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(self.scan_back)
        foot.addStretch()
        foot.addWidget(self.scan_cancel)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        outer.addLayout(foot)
        return page

    def _show_summary(self) -> None:
        colour = self.colour.currentText() if hasattr(self, "colour") else ""
        self.scan_summary.setText(f"{self.look.dpi} dpi · {colour}")
        self.scan_note.setText("")

    def _cancel_pressed(self) -> None:
        if self._scanning:
            if self._stop is not None:
                self._stop.set()
            self.scan_cancel.setEnabled(False)
            return
        self.reject()

    def _start_scan(self) -> None:
        if self._scanning or self.device is None:
            return
        self._clean_temp()
        try:
            self._temp_dir = Path(tempfile.mkdtemp(prefix="immicasa-scan-"))
        except OSError as exc:
            self.scan_note.setText(tr("Kunne ikke skanne: {why}", why=exc))
            return
        self._scanning = True
        self._stop = threading.Event()
        self._stops[1] = self._stop
        target = self._temp_dir / "sheet.png"
        self._show_scanning(True)
        self.scan_note.setText(tr("Skanner …"))
        device, look, stop = self.device, replace(self.look), self._stop
        self._scanned = True

        def work():
            path = flatbed.acquire(device, look.dpi, look.colour, target, stop=stop)
            if stop.is_set():
                raise flatbed.Cancelled(tr("Skanningen ble avbrutt."))
            image = render.in_file(str(path))
            if stop.is_set():
                raise flatbed.Cancelled(tr("Skanningen ble avbrutt."))
            finds = paperscan.find(image) if not image.isNull() else []
            if stop.is_set():
                raise flatbed.Cancelled(tr("Skanningen ble avbrutt."))
            return image, finds

        self.tasks.run(work, self._scan_done, self._scan_failed)

    def _show_scanning(self, on: bool) -> None:
        self.scan_go.setEnabled(not on)
        self.scan_go.setVisible(not on)
        self.busy.setVisible(on)
        self.scan_back.setEnabled(not on)
        self.scan_cancel.setEnabled(True)

    def _scan_done(self, result) -> None:
        self._scanning = False
        self._stop = None
        self._show_scanning(False)
        image, finds = result
        self._clean_temp()
        if self._closing:
            self._closing = False
            self._shutdown()
            return super().reject()
        if image.isNull():
            self.scan_note.setText(tr("Det skannede arket kunne ikke leses."))
            return
        if not finds:
            self.scan_note.setText(tr("Fant ingen bilder på glasset. Legg bildene på glasset og prøv igjen."))
            return
        self.scan_note.setText("")
        self._set_image(image, finds)
        self._go(3)

    def _scan_failed(self, exc) -> None:
        self._scanning = False
        self._stop = None
        self._show_scanning(False)
        self._clean_temp()
        if self._closing:
            self._closing = False
            self._shutdown()
            return super().reject()
        if isinstance(exc, flatbed.Cancelled):
            self.scan_note.setText(str(exc))
        elif isinstance(exc, flatbed.ScannerError):
            self.scan_note.setText(str(exc))
        else:
            self.scan_note.setText(tr("Kunne ikke skanne: {why}", why=exc))

    def _clean_temp(self) -> None:
        if self._temp_dir is not None:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None

    # ---- page 4: review and save
    def _make_sheet_page(self) -> QWidget:
        page = QWidget()
        whole = QVBoxLayout(page)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(8)
        title = QLabel(tr("Se over og lagre"))
        title.setProperty("title", True)
        hint = QLabel(tr("Dra i hjørnene for å rette, Enter godkjenner det valgte, Delete fjerner det. Du kan også tegne "
                         "en ny ramme. Roter og speilvend med knappene under forhåndsvisningen."), wordWrap=True)
        hint.setProperty("muted", True)
        self.view = ScanView()
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(240, 180)
        seen = QLabel(tr("Slik blir det lagret"))
        seen.setProperty("muted", True)
        self.count = QLabel()
        self.count.setProperty("muted", True)
        self.turn_left = Button("turn_left", tr("Snu venstre"), tip=tr("Snu det valgte bildet 90° mot klokka (Ctrl+venstre)"),
                                slot=lambda: self._turn(-1), kind="plain")
        self.turn_right = Button("turn", tr("Snu høyre"), tip=tr("Snu det valgte bildet 90° med klokka (Ctrl+høyre)"),
                                 slot=lambda: self._turn(1), kind="plain")
        self.mirror = Button("flip_h", tr("Speilvend"), tip=tr("Speilvend det valgte bildet"),
                             slot=self._flip, kind="plain")
        turns = QHBoxLayout()
        turns.setSpacing(4)
        for b in (self.turn_left, self.turn_right, self.mirror):
            b.setAutoDefault(False)
            turns.addWidget(b)
        turns.addStretch()
        self.where = QLineEdit(self.look.folder)
        b_where = Button("folder", tip=tr("Velg mappe å lagre i"), slot=self._choose_folder, kind="plain")
        b_where.setAutoDefault(False)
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
        self.colours.setToolTip(tr("Farger som har bleket blir sterkere i kopien. Originalen beholdes som den er."))
        self.yes, row = buttons(self, tr("&Lagre alle"), glyph="save", cancel_auto=False)
        self.yes.setDefault(False)                # Enter approves the selected frame, it does not save
        self.yes.clicked.disconnect()
        self.yes.clicked.connect(self._save)
        whole.addWidget(title)
        whole.addWidget(hint)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.view)
        side = QWidget()
        sides = QVBoxLayout(side)
        sides.setContentsMargins(8, 0, 0, 0)
        sides.addWidget(seen)
        sides.addWidget(self.preview, 1)
        sides.addLayout(turns)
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
        self.view.changed.connect(self._refresh)
        self.white.toggled.connect(self._show_preview)
        self.colours.toggled.connect(self._show_preview)
        return page

    def _set_image(self, image: QImage, finds=None) -> None:
        self.image = image
        cap = 1600                                      # the preview never needs more than this
        if max(image.width(), image.height()) <= cap:
            self._small, self._scale = image, 1.0
        else:
            self._small = image.scaled(cap, cap, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.FastTransformation)
            self._scale = self._small.width() / image.width()
        if finds is None:
            finds = paperscan.find(image)
        self.frames = [paperscan.Frame(f.corners, f.angle, turn=2 if f.upright is False else 0, sure=f.sure)
                       for f in finds]
        self.view.set_image(image)
        self.view.set_frames(self.frames)
        unsure = next((i for i, f in enumerate(self.frames) if not f.sure), 0)
        if self.frames:
            self.view.selected = unsure
        self._refresh()
        self.view.update()

    def _turn(self, step: int) -> None:
        self.view.turn_selected(step)
        self.view.setFocus()

    def _flip(self) -> None:
        self.view.flip_selected()
        self.view.setFocus()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._wizard and not self._started:
            self._started = True
            QTimer.singleShot(0, self._find_scanners)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "preview"):
            self._show_preview()

    def reject(self) -> None:
        if self._saving:
            return
        if self._scanning:
            self._closing = True
            if self._stop is not None:
                self._stop.set()
            return
        self._shutdown()
        super().reject()

    def closeEvent(self, e) -> None:
        if self._saving:
            e.ignore()                       # the batch finishes first; the files are still written
            return
        if self._scanning:
            self._closing = True
            if self._stop is not None:
                self._stop.set()
            e.ignore()                       # closes when the scan has stopped
            return
        self._shutdown()
        super().closeEvent(e)

    def _shutdown(self) -> None:
        self._closed = True
        self._list_stop.set()
        self._clean_temp()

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
        if self.white.isChecked():
            corners = paperscan.share_grown(corners, config.SCAN_FRAME)
        piece = paperscan.cut(self._small, corners, frame.angle, frame.turn, frame.mirror)
        if piece is None:
            self.preview.clear()
            return
        if self.colours.isChecked():
            piece = paperscan.revive(piece)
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
                    revive=self.colours.isChecked(), scanner=self.look.scanner, dpi=self.look.dpi,
                    colour=self.look.colour)

    def _save(self) -> None:
        if self._saving:
            return
        if not self.frames:
            return Message.warning(self, tr("Fotoskanning"), tr("Ingen rammer å lagre."))
        if not self.where.text().strip():
            return Message.warning(self, tr("Fotoskanning"), tr("Velg en mappe å lagre i."))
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
            saved, errors = result
            self.saved += saved
            if not errors:
                if self._scanned:
                    return self._next_batch()        # the glass is ready for the next batch
                return self.accept()                 # a sheet reviewed on its own: one and done
            text = (tr("{saved} av {total} ble lagret.", saved=saved, total=total) if saved
                    else tr("Ingen av bildene ble lagret."))
            return Message.warning(self, tr("Fotoskanning"), text + "\n" + "\n".join(errors))

        def failed(exc):
            self._saving = False
            self.yes.setEnabled(True)
            self.view.setEnabled(True)
            Message.warning(self, tr("Fotoskanning"), tr("Kunne ikke lagre: {why}", why=exc))

        self.tasks.run(work, done, failed)

    def _next_batch(self) -> None:
        """The copies are written and the glass is empty again: back to the scan page with the same
        scanner and settings, ready for the next batch. The wizard closes only through Avbryt."""
        self.image = QImage()
        self._small = QImage()
        self._scale = 1.0
        self.frames = []
        self.view.set_image(QImage())
        self.view.set_frames([])
        self._go(2)
        self.scan_note.setText(many(self.saved, "1 kopi er lagret.", "{n} kopier er lagret."))
