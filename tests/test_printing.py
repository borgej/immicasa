"""Pictures on paper. Everything is printed to files: no printer is used."""

from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMarginsF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageSize
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication

from core import config
from test_ui import app, win  # noqa: F401
from ui import printing
from ui.printing import Layout, PrintDialog, lies, pages, places, printed


def one(colour="red", w=600, h=400):
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


def to_file(path, paper=None):
    p = QPrinter(QPrinter.PrinterMode.ScreenResolution)
    p.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    p.setOutputFileName(str(path))
    p.setPageSize(paper or QPageSize(QPageSize.PageSizeId.A4))
    return p


@pytest.fixture(autouse=True)
def no_printer(monkeypatch):
    """Whatever is chosen, no printer of this PC is touched."""
    monkeypatch.setattr(printing.QPrintDialog, "exec", lambda *_a: pytest.fail("a real window"))
    monkeypatch.setattr(printing.QFileDialog, "getSaveFileName", lambda *_a: pytest.fail("a real window"))
    monkeypatch.setattr(printing, "printers", lambda: (["Laser", "Photo"], "Photo"))
    monkeypatch.setattr(printing, "about", lambda name, layout: (QMarginsF(4, 5, 4, 4), layout.paper != "a3"))
    real = printing.printer_for

    def made(name, layout):
        printer = real(printing.PDF, layout)
        if name != printing.PDF:
            monkeypatch.setattr(printer, "printerName", lambda: name if name in printing.printers()[0] else "the usual one")
        return printer
    monkeypatch.setattr(printing, "printer_for", made)


def sheets(path) -> list[tuple]:
    """How large the pages of a PDF are."""
    import re
    return re.findall(rb"/MediaBox \[([^\]]+)\]", path.read_bytes())


def test_all_get_a_place_inside_the_margins():
    for each in printing.GRIDS:
        for paper in (QSizeF(210, 297), QSizeF(297, 210)):
            rooms = places(paper, Layout(each=each, margin=12), QMarginsF(12, 15, 12, 12))
            assert len(rooms) == each
            for n, r in enumerate(rooms):
                assert r.left() >= 12 - 1e-6 and r.top() >= 15 - 1e-6 and r.right() <= paper.width() - 12 + 1e-6 and r.bottom() <= paper.height() - 12 + 1e-6
                assert not any(r.adjusted(.1, .1, -.1, -.1).intersects(o) for o in rooms[:n])
    assert [len(r) for r in pages(10, Layout(each=4))] == [4, 4, 2]


def test_the_page_turns_with_the_pictures():
    assert lies([1.5], Layout()) and not lies([.67], Layout())
    assert not lies([1.5, 1.5], Layout(each=2)) and lies([.67, .67], Layout(each=2))
    assert not lies([1.5], Layout(turn="up")) and lies([.67], Layout(turn="wide"))


def test_what_is_kept_must_make_sense():
    assert Layout.kept({"paper": "a3", "each": 4, "margin": 5}) == Layout("a3", 4, "", 5)
    for bad in ({"paper": "a0"}, {"each": 5}, {"margin": -1}, {"turn": "x"}, {"each": "4"}, {"else": 1}):
        assert Layout.kept(bad) == Layout()
    assert Layout.kept(Layout("letter", 9, "up", 0, True).stored) == Layout("letter", 9, "up", 0, True)


@pytest.mark.parametrize("fill", [False, True])
def test_a_page_has_the_colours_where_they_belong(app, fill):  # noqa: F811
    from PySide6.QtGui import QPainter
    out = QImage(210, 297, QImage.Format.Format_RGB32)
    out.fill(QColor("white"))
    p = QPainter(out)
    printing.draw_page(p, QSizeF(210, 297), Layout(each=2, margin=10, fill=fill), QMarginsF(10, 10, 10, 10), range(4, 6),
                       lambda n, _s: one({4: "red", 5: "blue"}[n], 300, 300))
    p.end()
    assert out.pixelColor(105, 75).name() == "#ff0000" and out.pixelColor(105, 220).name() == "#0000ff" and out.pixelColor(5, 5).name() == "#ffffff"
    assert (out.pixelColor(20, 75).name() == "#ff0000") == fill


def test_a_lying_picture_is_turned_on_the_paper(app, tmp_path):  # noqa: F811
    """Left on the picture is at the top of the paper, whatever the edges are."""
    from PySide6.QtGui import QPageLayout, QPainter
    whole = one("red", 300, 200)
    p = QPainter(whole)
    p.fillRect(150, 0, 150, 200, QColor("blue"))
    p.end()
    seen = []

    class Paper(QImage):
        """An image that answers like a printer."""
        def setFullPage(self, _on): pass
        def pageLayout(self): return QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF(), QPageLayout.Unit.Millimeter, QMarginsF(3, 20, 3, 3))
        def resolution(self): return 72
        def supportsMultipleCopies(self): return False
        def copyCount(self): return 2
        def newPage(self): seen.append(1); return True
        def abort(self): pass
    paper = Paper(595, 842, QImage.Format.Format_RGB32)
    paper.fill(QColor("white"))
    assert printed(paper, [1.5], Layout(margin=0, fill=True), lambda _n, _c: whole) == 0
    assert seen == [1]                                          # two copies
    assert paper.pixelColor(300, 200).name() == "#ff0000" and paper.pixelColor(300, 700).name() == "#0000ff"
    assert paper.pixelColor(300, 40).name() == "#ffffff" and paper.pixelColor(300, 830).name() == "#0000ff"      # 20 mm at the top it cannot reach


def test_pages_come_out_and_what_is_lost_is_told(app, tmp_path):  # noqa: F811
    path = tmp_path / "a.pdf"

    def full(n, _cancel):
        if n == 1:
            raise ValueError("gone")
        return one(w=3000, h=2000)
    said = []
    assert printed(to_file(path), [1.5] * 5, Layout(each=2), full, lambda *a: said.append(a)) == 1
    assert printed(to_file(tmp_path / "c.pdf"), [1.0, 1.5], Layout(), lambda _n, _c: one(), shape=lambda n: said.append("asked") or 1.5) == 0
    assert said.pop() == "asked" and "asked" not in said      # only the one that may never have been measured
    assert len(sheets(path)) == 3 and [s[0] for s in said] == [0, 1, 2, 3, 4]
    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        printed(to_file(tmp_path / "b.pdf"), [1.5], Layout(), full, None, stop)


class Now:
    def run(self, fn, done=None, failed=None, quiet=False):
        try:
            r = fn()
        except Exception as exc:
            return failed(exc)
        done(r)


def test_the_window_goes_through_the_pages(app):  # noqa: F811
    asked = []
    d = PrintDialog(None, Now(), [1.5] * 9, lambda n: asked.append(n) or one(), Layout(each=4))
    d._fetch_seen()
    assert asked == [0, 1, 2, 3] and not d.b_back.isEnabled() and d.b_on.isEnabled()
    d.b_on.click()
    d.b_on.click()
    d._fetch_seen()
    assert asked[4:] == [8] and not d.b_on.isEnabled()
    d.each.setCurrentIndex(d.each.findData(1))                  # the same picture stays in sight
    assert d._at == 8 and "9" in d.where.text()
    d._fetch_seen()
    assert asked[5:] == []
    d.each.setCurrentIndex(d.each.findData(9))
    assert d.b_on.isHidden() and d.layout_.each == 9
    d.margin.setValue(0)
    assert d.layout_.margin == 0
    assert not d.page.grab().isNull()
    answers = [False, True]
    d._choose = lambda printer: answers.pop(0)
    d._to_file = lambda printer: True
    d.b_more.click()
    assert d.printer is None and d.result() == 0                # "Cancel" in the window of Windows leads back
    d.paper.setCurrentIndex(d.paper.findData("10x15"))
    d.b_print.click()
    assert d.result() == 1
    size = d.printer.pageLayout().pageSize().size(QPageSize.Unit.Millimeter)
    assert (size.width(), size.height()) == pytest.approx((100, 150), abs=1)
    d.deleteLater()


def test_a_pdf_gets_its_name_before_the_printing(app, tmp_path, monkeypatch):  # noqa: F811
    d = PrintDialog(None, Now(), [1.5], lambda _n: one())
    printer = QPrinter()
    monkeypatch.setattr(printer, "printerName", lambda: config.PRINT_PDF)
    answers = [("", ""), (str(tmp_path / "min"), "")]
    monkeypatch.setattr(printing.QFileDialog, "getSaveFileName", lambda *_a: answers.pop(0))
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
    printer.setCopyCount(2)
    assert not d._to_file(printer) and d._to_file(printer) and printer.outputFileName().endswith("min.pdf")
    assert printed(printer, [1.5, .7], Layout("a5"), lambda _n, _c: one()) == 0
    found = sheets(tmp_path / "min.pdf")
    assert len(found) == 4 and [round(float(x)) for x in found[0].split()] == [0, 0, 420, 595]
    monkeypatch.setattr(printer, "printerName", lambda: "Another")
    assert d._to_file(printer)
    d.deleteLater()


def test_it_is_told_when_only_a_small_one_can_be_had():
    class Poor:
        def asset(self, i): return {"id": i, "type": "IMAGE", "originalFileName": "a.heic", "exifInfo": {"exifImageWidth": size[0], "exifImageHeight": size[1]}}
        def original(self, _i): raise ValueError("no")
        def thumbnail(self, _i, *_a, **_k):
            from PySide6.QtCore import QBuffer
            b = QBuffer()
            b.open(QBuffer.OpenModeFlag.WriteOnly)
            one().save(b, "PNG")
            return bytes(b.data())
    size = (4000, 3000)
    assert printing.largest(Poor(), SimpleNamespace(id="a"))[1] is True
    size = (600, 400)
    assert printing.largest(Poor(), SimpleNamespace(id="a"))[1] is False


def test_the_printer_is_chosen_in_the_window(app, monkeypatch, tmp_path):  # noqa: F811
    d = PrintDialog(None, Now(), [1.5], lambda _n: one(), Layout(margin=0, printer="gone"))
    assert d.device.currentData() == "Photo" and d.b_print.isEnabled()          # the usual one, when the last is gone
    d._ask_printer()
    assert d.page.least.top() == 5 and "5" in d.note.text()
    d.margin.setValue(12)
    assert not d.note.text()
    d.paper.setCurrentIndex(d.paper.findData("a3"))
    d._ask_printer()
    assert d.note.text()
    assert not d.b_fewer.isEnabled()
    d.b_again.click()
    d.b_again.click()
    assert d.b_fewer.isEnabled()
    d._to_file = lambda printer: True
    d._choose = lambda printer: pytest.fail("the window of Windows")
    names = [["Laser"]]
    monkeypatch.setattr(printing, "printers", lambda: (names[0], ""))
    d.b_print.click()
    assert d.result() == 0 and d.note.text()                    # it is gone: not to another one
    names[0] = ["Photo"]
    d.device.setCurrentIndex(d.device.findData(printing.PDF))
    assert not d.note.text()
    d.device.setCurrentIndex(d.device.findData("Photo"))
    d.b_print.click()
    assert d.result() == 1 and d.printer.copyCount() == 3 and d.layout_.printer == "Photo"
    d.deleteLater()
    d = PrintDialog(None, Now(), [1.5], lambda _n: one(), Layout(printer=printing.PDF))
    monkeypatch.setattr(printing.QFileDialog, "getSaveFileName", lambda *_a: (str(tmp_path / "x.pdf"), ""))
    assert not d.b_more.isEnabled() and not d.copies.isEnabled()
    d.b_print.click()
    assert d.result() == 1 and d.printer.outputFileName().endswith("x.pdf")
    d.deleteLater()
    monkeypatch.setattr(printing, "printers", lambda: (["Fax"], config.PRINT_PDF))
    d = PrintDialog(None, Now(), [1.5], lambda _n: one())
    assert d.device.currentData() == printing.PDF and d.b_print.isEnabled()
    d.deleteLater()


def test_from_the_library_to_the_paper(win, monkeypatch, tmp_path):  # noqa: F811
    win.until(lambda: win.box.loaded_assets())
    out, said = tmp_path / "ut.pdf", []
    monkeypatch.setattr(win, "toast", lambda text, *_a: said.append(text))

    def answer(d):
        d.printer, d.layout_ = to_file(out), Layout(each=2, margin=7)
        return 1
    monkeypatch.setattr(PrintDialog, "exec", answer)
    win.print_pictures()                                        # nothing is chosen
    assert not out.exists() and not said
    items = [a for a in win.box.loaded_assets() if a.is_image][:3]
    win.box.selected.update({a.id: a for a in items})
    win.box._changed()
    assert win.b_print.isEnabled()
    writes = list(win.fake.writes)
    win._print_seen()
    win.until(lambda: said)
    assert len(sheets(out)) == 2 and win.conf["print"]["each"] == 2 and win.conf["print"]["margin"] == 7 and win.fake.writes == writes
    said.clear()
    win.print_pictures([SimpleNamespace(id="v", is_image=False)])
    assert len(said) == 1


def test_a_collage_goes_to_the_same_window(win, monkeypatch, tmp_path):  # noqa: F811
    from ui import collage
    win.until(lambda: win.box.loaded_assets())
    out, said, seen = tmp_path / "k.pdf", [], []
    monkeypatch.setattr(win, "toast", lambda text, *_a: said.append(text))
    monkeypatch.setattr(collage, "made", lambda *_a: (one(w=900, h=600), 1))
    win.conf["print"] = Layout(each=9).stored

    def paper(d):
        seen.append((d.layout_.each, len(d.shapes), d.each.isHidden()))
        d.printer = to_file(out)
        return len(seen) > 1                                    # the first time it is "Cancel"

    def make(d):
        win.until(lambda: d.b_print.isEnabled())
        d.b_print.click()
        assert d.paper is None and d.result() == 0
        d.b_print.click()
        return d.result()
    monkeypatch.setattr(PrintDialog, "exec", paper)
    monkeypatch.setattr(collage.CollageDialog, "exec", make)
    items = [a for a in win.box.loaded_assets() if a.is_image][:2]
    win.box.selected.update({a.id: a for a in items})
    win.make_collage()
    win.until(lambda: said)
    assert seen == [(1, 1, True)] * 2 and len(sheets(out)) == 1 and win.conf["print"]["each"] == 9
    assert QApplication.activeModalWidget() is None
