"""Pictures on paper: a window with the page to the right and the choices to the left, and then the window of Windows, where the
printer is chosen. What is printed is drawn by the same code as what is seen. Nothing is changed in the library or on the server."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core import config
from core.api import ImmichError
from core.language import many, tr
from core.library import Asset
from ui import convert, render
from ui.glass import Dialog
from ui.theme import Button, Check, Choice, Slider, theme

# name in the settings, what it is called, millimetres
PAPERS = (("a4", "A4", 210, 297), ("a3", "A3", 297, 420), ("a5", "A5", 148, 210), ("10x15", tr("Foto 10 × 15 cm"), 100, 150),
          ("13x18", tr("Foto 13 × 18 cm"), 130, 180), ("letter", "Letter", 215.9, 279.4))
PAGE_IDS = {"a4": QPageSize.PageSizeId.A4, "a3": QPageSize.PageSizeId.A3, "a5": QPageSize.PageSizeId.A5, "letter": QPageSize.PageSizeId.Letter}
GRIDS = {1: (1, 1), 2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3), 16: (4, 4)}         # pictures on a page -> columns and rows when it is upright
TURNS = (("", tr("Det som passer best")), ("up", tr("Stående")), ("wide", tr("Liggende")))


@dataclass(frozen=True)
class Layout:
    paper: str = "a4"
    each: int = 1                               # pictures on a page
    turn: str = ""                              # "up", "wide" or whichever makes the pictures the largest
    margin: int = config.PRINT_MARGIN           # millimetres
    fill: bool = False                          # the pictures are cropped to fill their places

    @classmethod
    def kept(cls, stored: dict) -> Layout:
        """From the settings, where anything may stand."""
        usual, known = cls(), {f.name for f in fields(cls)}
        out = replace(usual, **{k: v for k, v in stored.items() if k in known and type(v) is type(getattr(usual, k))})
        good = (out.paper in {p[0] for p in PAPERS} and out.each in GRIDS and out.turn in {t[0] for t in TURNS} and 0 <= out.margin <= config.PRINT_MARGIN_MOST)
        return out if good else usual

    @property
    def stored(self) -> dict:
        return asdict(self)

    @property
    def size(self) -> QSizeF:
        return next(QSizeF(w, h) for name, _said, w, h in PAPERS if name == self.paper)


def pages(count: int, layout: Layout) -> list[range]:
    return [range(n, min(count, n + layout.each)) for n in range(0, count, layout.each)]


def places(paper: QSizeF, layout: Layout, margins: QMarginsF) -> list[QRectF]:
    """Where the pictures go on a page, in the units of the paper."""
    columns, rows = GRIDS[layout.each]
    if paper.width() > paper.height():
        columns, rows = rows, columns
    room = QRectF(margins.left(), margins.top(), max(1.0, paper.width() - margins.left() - margins.right()), max(1.0, paper.height() - margins.top() - margins.bottom()))
    gap = min(config.PRINT_GAP, layout.margin)
    w, h = (room.width() - gap * (columns - 1)) / columns, (room.height() - gap * (rows - 1)) / rows
    return [QRectF(room.x() + (w + gap) * (n % columns), room.y() + (h + gap) * (n // columns), w, h) for n in range(columns * rows)]


def _whole(shape: float, room: QRectF) -> QRectF:
    size = QSizeF(shape, 1).scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
    return QRectF(room.center().x() - size.width() / 2, room.center().y() - size.height() / 2, size.width(), size.height())


def lies(shapes: list[float], layout: Layout, upright: QSizeF | None = None) -> bool:
    """Whether this page is to be seen lying. shapes: width by height of the pictures on it. upright: the paper, if it became another one."""
    upright = upright or layout.size
    if layout.turn:
        return layout.turn == "wide"
    sides = QMarginsF(*[layout.margin] * 4)

    def used(paper: QSizeF) -> float:
        """How much of the pictures and the paper that meet."""
        total = 0.0
        for shape, room in zip(shapes, places(paper, layout, sides)):
            seen = _whole(shape, room)
            total += seen.width() * seen.height()
        return total
    return used(upright.transposed()) > used(upright) * 1.001


def draw_page(p: QPainter, paper: QSizeF, layout: Layout, margins: QMarginsF, numbers: range, picture: Callable[[int, QSizeF], QImage | None]) -> None:
    """In millimetres; the painter has the scale. picture: number n, for a place of this size. None: it has not come."""
    for n, room in zip(numbers, places(paper, layout, margins)):
        image = picture(n, room.size())
        if image is None or image.isNull():
            continue
        size = QSizeF(image.size())
        if layout.fill:
            part = room.size().scaled(size, Qt.AspectRatioMode.KeepAspectRatio)
            p.drawImage(room, image, QRectF((size.width() - part.width()) / 2, (size.height() - part.height()) / 2, part.width(), part.height()))
        else:
            p.drawImage(_whole(size.width() / size.height(), room), image)


def _turned(m: QMarginsF) -> QMarginsF:
    """The same edges of the paper, seen with the page lying: its left is the top of the paper."""
    return QMarginsF(m.top(), m.right(), m.bottom(), m.left())


def printed(printer: QPrinter, shapes: list[float], layout: Layout, full: Callable[[int, object], QImage | None], progress=None, cancel=None,
            shape: Callable[[int], float] | None = None) -> int:
    """One picture in memory at a time. full(n, cancel): in full size, or nothing when it was stopped. shape(n): asked for those that
    count as square, which is also what is said of a picture nobody has measured. Returns how many could not be had at all.
    InterruptedError: it was stopped."""
    printer.setFullPage(True)
    page = printer.pageLayout()
    dots, paper = page.fullRectPixels(printer.resolution()), page.fullRect(QPageLayout.Unit.Millimeter).size()
    page.setUnits(QPageLayout.Unit.Millimeter)
    least = page.minimumMargins()               # the printer cannot reach further out
    margins = QMarginsF(*(max(layout.margin, m) for m in (least.left(), least.top(), least.right(), least.bottom())))
    lost, first, shapes, stopped = set(), True, list(shapes), lambda: bool(cancel and cancel.is_set())

    def picture(n: int, size: QSizeF) -> QImage | None:
        if stopped():
            return None
        if progress:
            progress(n, len(shapes), "")
        try:
            image = full(n, cancel)
        except (ImmichError, ValueError, OSError):
            lost.add(n)
            return None
        if image is None:
            return None
        # The painter only looks at the nearest pixels, and a large picture would be grainy
        want = QSizeF(image.size()).scaled(size * scale, Qt.AspectRatioMode.KeepAspectRatioByExpanding if layout.fill else Qt.AspectRatioMode.KeepAspectRatio)
        if want.width() * 1.2 < image.width():
            image = image.scaled(want.toSize(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return image
    scale, p = dots.width() / paper.width(), QPainter()
    if not p.begin(printer):
        raise ValueError(tr("Skriveren tok ikke imot utskriften."))
    try:
        times = 1 if printer.supportsMultipleCopies() else printer.copyCount()
        for numbers in pages(len(shapes), layout) * times:
            if stopped():
                break
            if not first and not printer.newPage():
                raise ValueError(tr("Skriveren tok ikke imot utskriften."))
            first = False
            p.save()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(scale, scale)
            for n in numbers:
                if shape and shapes[n] == 1.0 and not layout.turn:
                    with contextlib.suppress(ImmichError, ValueError, OSError):
                        shapes[n] = shape(n)
            wide = lies([shapes[n] for n in numbers], layout, paper if paper.width() <= paper.height() else paper.transposed())
            if wide != (paper.width() > paper.height()):        # the paper stays as the printer has it, and the page is turned on it
                p.translate(paper.width(), 0)
                p.rotate(90)
                draw_page(p, paper.transposed(), layout, _turned(margins), numbers, picture)
            else:
                draw_page(p, paper, layout, margins, numbers, picture)
            p.restore()
        if stopped():
            printer.abort()
            raise InterruptedError
    finally:
        p.end()
    return len(lost)


def largest(client, asset: Asset) -> tuple[QImage, bool]:
    """As it is shown, with as many pixels as can be had. Also whether the picture has more of them than that."""
    most = 0
    try:
        info = client.asset(asset.id)
        most = max(render.original_size(info))
        if found := convert.picture(client, info, told=False):
            return found[0], False
    except (ImmichError, ValueError, OSError):  # a format that only Immich or Windows can show
        pass
    image = render.decode(client.thumbnail(asset.id, "preview"))
    return image, max(image.width(), image.height()) < 0.95 * most


class Page(QWidget):
    """One page, as it will be."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(*config.COLLAGE_BOARD)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Forhåndsvisning av arket"))
        self.layout_, self.numbers, self.shapes = Layout(), range(0), []
        self.images: dict[int, QImage | None] = {}

    def sheet(self) -> tuple[QRectF, QSizeF]:
        paper = self.layout_.size
        if lies([self.shapes[n] for n in self.numbers], self.layout_):
            paper = paper.transposed()
        size = paper.scaled(QSizeF(self.size()) - QSizeF(24, 24), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height()), paper

    def paintEvent(self, _e) -> None:
        p, (sheet, paper), t = QPainter(self), self.sheet(), theme()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        for far in range(6, 0, -1):
            p.setBrush(QColor(0, 0, 0, 10))
            p.drawRoundedRect(sheet.adjusted(-far, -far + 2, far, far + 2), far, far)
        p.fillRect(sheet, QColor("white"))
        p.save()
        p.setClipRect(sheet)
        p.translate(sheet.topLeft())
        p.scale(sheet.width() / paper.width(), sheet.height() / paper.height())
        sides = QMarginsF(*[self.layout_.margin] * 4)
        for n, room in zip(self.numbers, places(paper, self.layout_, sides)):
            if self.images.get(n) is None:      # not yet
                p.fillRect(room if self.layout_.fill else _whole(self.shapes[n], room), QColor(128, 128, 128, 50))
        draw_page(p, paper, self.layout_, sides, self.numbers, lambda n, _size: self.images.get(n))
        p.restore()
        p.setPen(QPen(t.line, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(sheet)


class PrintDialog(Dialog):
    """The answer is in `layout_`, `shapes` and `printer`."""

    def __init__(self, parent, tasks, shapes: list[float], fetch: Callable[[int], QImage], last: Layout = Layout(), one: bool = False):
        """shapes: width by height. fetch(n): a small one of picture n, on another thread. one: it is a sheet that was made here."""
        super().__init__(parent)
        self.tasks, self.shapes, self._fetch, self.layout_ = tasks, list(shapes), fetch, last if not one else replace(last, each=1)
        self.printer: QPrinter | None = None
        self._asked: set[int] = set()
        self._gone: list[bool] = []
        self._at = 0
        gone = self._gone
        self.destroyed.connect(lambda: gone.append(True))
        self.setWindowTitle(tr("Skriv ut"))
        title = QLabel(tr("Skriv ut"))
        title.setProperty("title", True)
        self.page = Page()
        self.page.shapes = self.shapes
        self.paper, self.each, self.turn = Choice(), Choice(), Choice()
        for name, said, _w, _h in PAPERS:
            self.paper.addItem(said, name)
        for n in GRIDS:
            self.each.addItem(many(n, "1 bilde", "{n} bilder"), n)
        for value, said in TURNS:
            self.turn.addItem(said, value)
        self.margin = Slider(Qt.Orientation.Horizontal, minimum=0, maximum=config.PRINT_MARGIN_MOST, value=self.layout_.margin)
        self.wide = QLabel("")
        self.wide.setProperty("muted", True)
        self.wide.setFixedWidth(44)
        self.wide.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fill = Check(tr("&Fyll plassen"), checked=self.layout_.fill)
        self.fill.setToolTip(tr("Kantene av bildet skjæres bort, så det ikke blir hvitt ved siden av"))
        hint = QLabel(tr("Skriver, antall og papirtype velger du i neste vindu. Der kan du også lagre som PDF. De fleste skrivere trenger en liten marg."), wordWrap=True)
        hint.setProperty("muted", True)
        edge = QHBoxLayout()
        edge.addWidget(self.margin, 1)
        edge.addWidget(self.wide)
        self.b_print = Button("print", tr("&Skriv ut …"), "", self._print, "primary")
        self.b_print.setDefault(True)
        b_no = Button("close", tr("&Avbryt"), "", self.reject, "plain")
        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(title)
        for name, box, part in ((tr("&Papir"), self.paper, self.paper), (tr("&Bilder på hvert ark"), self.each, self.each), (tr("&Retning"), self.turn, self.turn),
                                (tr("&Marg"), self.margin, edge)):
            words = QLabel(name)
            words.setBuddy(box)
            box.setAccessibleName(name.replace("&", ""))
            if box is self.each and one:
                words.deleteLater()
                box.setParent(self)
                box.hide()
                continue
            side.addSpacing(4)
            side.addWidget(words)
            side.addWidget(part) if isinstance(part, QWidget) else side.addLayout(part)
        side.addSpacing(4)
        side.addWidget(self.fill)
        side.addSpacing(4)
        side.addWidget(hint)
        side.addStretch()
        for b in (self.b_print, b_no):
            b.setFixedWidth(config.COLLAGE_CHOICES)
            side.addWidget(b)
        self.b_back = Button("left", tip=tr("Forrige ark"), slot=lambda: self._go(-1))
        self.b_on = Button("right", tip=tr("Neste ark"), slot=lambda: self._go(1))
        self.where = QLabel("")
        self.where.setAlignment(Qt.AlignmentFlag.AlignCenter)
        steps = QHBoxLayout()
        steps.addStretch()
        for w in (self.b_back, self.where, self.b_on):
            steps.addWidget(w)
        steps.addStretch()
        right = QVBoxLayout()
        right.addWidget(self.page, 1)
        right.addLayout(steps)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(24, 20, 20, 20)
        whole.setSpacing(20)
        whole.addLayout(side)
        whole.addLayout(right, 1)
        for box, value in ((self.paper, self.layout_.paper), (self.each, self.layout_.each), (self.turn, self.layout_.turn)):
            box.setCurrentIndex(max(0, box.findData(value)))
            box.currentIndexChanged.connect(lambda _n: self._changed())
        self.margin.valueChanged.connect(lambda _v: self._changed())
        self.fill.toggled.connect(lambda _on: self._changed())
        self._due = QTimer(self, singleShot=True, interval=config.PRINT_WAIT_MS)        # someone may go through many pages
        self._due.timeout.connect(self._fetch_seen)
        self._changed()
        room = self.screen().availableGeometry()
        self.resize(min(config.PRINT_WINDOW[0], room.width() - 60), min(config.PRINT_WINDOW[1], room.height() - 80))

    def _changed(self) -> None:
        first = self._at * self.layout_.each    # stays in sight
        self.layout_ = Layout(self.paper.currentData(), self.each.currentData(), self.turn.currentData(), self.margin.value(), self.fill.isChecked())
        self.wide.setText(tr("{n} mm", n=self.margin.value()))
        self._at = first // self.layout_.each
        self._go(0)

    def _go(self, step: int) -> None:
        every = pages(len(self.shapes), self.layout_)
        self._at = max(0, min(len(every) - 1, self._at + step))
        self.b_back.setEnabled(self._at > 0)
        self.b_on.setEnabled(self._at < len(every) - 1)
        for w in (self.b_back, self.b_on, self.where):
            w.setVisible(len(every) > 1)
        self.where.setText(tr("Ark {n} av {all}", n=self._at + 1, all=len(every)))
        self.page.layout_, self.page.numbers = self.layout_, every[self._at]
        self.page.images = {n: i for n, i in self.page.images.items() if abs(n - every[self._at][0]) < config.PRINT_KEPT}
        self._asked &= self.page.images.keys()
        self.page.update()
        self._due.start()

    def _fetch_seen(self) -> None:
        gone = self._gone
        for n in self.page.numbers:
            if n in self._asked:
                continue
            self._asked.add(n)
            self.page.images[n] = None

            def done(image, n=n) -> None:
                if not gone and n in self.page.images:
                    self.page.images[n] = image
                    self.shapes[n] = image.width() / max(1, image.height())
                    self.page.update()
            self.tasks.run(lambda n=n: None if gone else self._fetch(n), lambda image, d=done: image is not None and d(image),
                           lambda _exc, n=n: self._asked.discard(n), quiet=True)      # tried again when the page is seen again

    def _print(self) -> None:
        """The window of Windows. "Cancel" there leads back here."""
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        size = self.layout_.size
        printer.setPageSize(QPageSize(PAGE_IDS[self.layout_.paper]) if self.layout_.paper in PAGE_IDS else QPageSize(size, QPageSize.Unit.Millimeter))
        printer.setDocName("ImmiCasa")
        if self._choose(printer) and self._to_file(printer):
            self.printer = printer
            self.accept()

    def _to_file(self, printer: QPrinter) -> bool:
        """The PDF printer of Windows would have asked for the name in the middle of the printing, behind the window."""
        if printer.printerName() != config.PRINT_PDF or printer.outputFileName():
            return True
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        path, _kind = QFileDialog.getSaveFileName(self, tr("Lagre som PDF"), str(Path(folder) / (tr("Bilder") + ".pdf")), "PDF (*.pdf)")
        if path:
            copies = printer.copyCount()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(path if path.lower().endswith(".pdf") else path + ".pdf")
            printer.setCopyCount(copies)
        return bool(path)

    def _choose(self, printer: QPrinter) -> bool:
        dialog = QPrintDialog(printer, self)
        for option in (QPrintDialog.PrintDialogOption.PrintPageRange, QPrintDialog.PrintDialogOption.PrintSelection, QPrintDialog.PrintDialogOption.PrintCurrentPage):
            dialog.setOption(option, False)
        yes = bool(dialog.exec())
        dialog.deleteLater()
        return yes
