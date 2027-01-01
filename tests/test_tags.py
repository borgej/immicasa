"""All the Exif in a file, and changes to it. The picture itself has to be the same, byte for byte."""

import struct
import sys
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from core import inscribe, metadata, tags
from core.catalog import ALWAYS, Catalog
from core.config import EXIF_ROW
from test_local import jpeg, tiff
from test_ui import app  # noqa: F401
from test_ui_local import open_local, win  # noqa: F401
from ui.exif_dialog import ExifDialog

M, C, G = tags.MAIN, tags.CAMERA, tags.PLACE
END = b"the picture\xff\xd9 and a film after it"


def said(data: bytes) -> dict:
    return {t.name: t.text for t in tags.every(data)}


def big() -> bytes:
    """As from a camera that counts the other way, with a note of its own that must not move."""
    note = b"Maker\0" + bytes(range(60))
    head = b"MM\0*" + struct.pack(">I", 8)
    main = struct.pack(">H", 2) + struct.pack(">HHI4s", 0x10F, 2, 4, b"Aco\0") + struct.pack(">HHII", 0x8769, 4, 1, 38) + bytes(4)
    inner = struct.pack(">H", 2) + struct.pack(">HHII", 0x920A, 5, 1, 68) + struct.pack(">HHII", 0x927C, 7, len(note), 76) + bytes(4)
    return head + main + inner + struct.pack(">II", 50, 1) + note


def png(exif: bytes | None) -> bytes:
    part = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)) + (part(b"eXIf", exif) if exif else b"")
            + part(b"IDAT", zlib.compress(bytes(39))) + part(b"IEND", b""))


def test_everything_is_told():
    now = said(jpeg(exif=tiff()))
    assert now["Make"] == "Google" and now["ExposureTime"] == "1/250" and now["FNumber"] == "1.8" and now["PhotographicSensitivity"] == "64"
    assert now["DateTimeOriginal"] == "2024:05:17 17:34:12" and now["GPSLatitude"] == "69 39 0" and now["GPSLatitudeRef"] == "N"
    webp = b"RIFF" + struct.pack("<I", 4 + 8 + len(tiff())) + b"WEBPEXIF" + struct.pack("<I", len(tiff())) + tiff()
    assert said(webp) == said(tiff()) == said(png(tiff())) == now
    assert said(b"") == said(jpeg()) == said(png(None)) == {} and said(jpeg(exif=b"II*\0\xff\xff\0\0")) == {}


@pytest.mark.parametrize("make", [lambda e: jpeg(exif=e, noise=END), png])
@pytest.mark.parametrize("exif", [None, tiff(), tiff(gps=False), big()])
def test_values_are_changed_added_and_taken_away(make, exif):
    data = make(exif)
    before = said(data)
    made = tags.changed(data, {(M, 0x110): "Et lengre navn på kameraet, æøå", (M, 0x13B): "Åse", (C, 0x829A): "1/60", (C, 0x829D): "2,8", (C, 0x9204): "-0.7",
                               (C, 0x9003): "2020:01:02 03:04:05", (C, 0x9286): "Å, så fint", (C, 0x8827): None, (G, 1): "s", (G, 2): "33 52 10.5", (G, 0): "2 3 0 0",
                               (M, 0x9C9B): "Tittel æ", (C, 0xA432): "24 70 2.8 2.8"})
    now = said(made)
    assert before.items() - now.items() <= {(n, before[n]) for n in ("Model", "ExposureTime", "FNumber", "DateTimeOriginal", "PhotographicSensitivity", "GPSLatitudeRef", "GPSLatitude") if n in before}
    assert (now["Model"], now["Artist"], now["ExposureTime"], now["FNumber"], now["ExposureBiasValue"]) == ("Et lengre navn på kameraet, æøå", "Åse", "1/60", "2.8", "-0.7")
    assert now["UserComment"] == "Å, så fint" and now["XPTitle"] == "Tittel æ" and now["LensSpecification"] == "24 70 2.8 2.8" and "PhotographicSensitivity" not in now
    assert now["GPSLatitudeRef"] == "S" and now["GPSLatitude"] == "33 52 10.5" and now["GPSVersionID"] == "2 3 0 0"
    assert made.endswith(END) if make is not png else made[made.index(b"IDAT"):] == data[data.index(b"IDAT"):]
    if exif == big():                           # what the camera has written for itself lies where it did
        assert tags.block(made)[76:142] == exif[76:142]
    f = metadata.of(made, ".png" if make is png else ".jpg")
    assert f.taken == "2020-01-02T03:04:05" and f.model.startswith("Et lengre")
    assert said(tags.changed(made, {t.key: None for t in tags.every(made) if not t.fixed})).keys() <= {"MakerNote"}


def test_the_caption_is_changed_everywhere_it_is_written():
    old = inscribe.words(jpeg(exif=tiff()), ["Ferie"], "Gammel")
    made = tags.changed(old, {(M, tags.CAPTION): "Ny", (M, 0x13B): "Åse"})
    f = metadata.of(made, ".jpg")
    assert f.caption == "Ny" and b"Gammel" not in made and f.tags == ["Ferie"] and said(made)["Artist"] == "Åse"


def test_what_is_taken_away_is_gone_from_the_file():
    old = jpeg(exif=tiff())
    made = tags.changed(old, {(G, n): None for n in (1, 2, 3, 4)} | {(M, 0x110): None})
    place = struct.pack("<6I", 69, 1, 39, 1, 0, 1)
    assert place in old and place not in made and b"Pixel" not in made and metadata.of(made, ".jpg").lat is None


def test_the_same_in_xmp_and_iptc_goes_too():
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
           b'xmlns:exif="http://ns.adobe.com/exif/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
           b'exif:GPSLatitude="69,39.1N" exif:GPSLongitude="18,57.2E" crs:Exposure="+0.5"><dc:creator><rdf:Seq><rdf:li>Gammel</rdf:li></rdf:Seq></dc:creator>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    old = jpeg(exif=tiff(), xmp=xmp, iptc=["Ferie"], noise=END)
    made = tags.changed(old, {(G, n): None for n in (1, 2, 3, 4)} | {(M, 0x13B): "Åse"})
    assert b"69,39" not in made and b"18,57" not in made and b"Gammel" not in made and b"+0.5" in made and made.endswith(END)
    assert metadata.of(made, ".jpg").loose == metadata.of(old, ".jpg").loose
    assert tags.changed(old, {(C, 0x829D): "4"}).count(b"69,39.1N") == 1


def test_the_file_does_not_grow_each_time():
    data = tags.changed(jpeg(exif=tiff()), {(M, 0x13B): "x" * 20000})
    for word in "abc":
        again = tags.changed(data, {(M, 0x13B): word * 20000})
        assert len(again) == len(data) and said(again)["Artist"] == word * 20000


def test_the_thumbnail_keeps_what_it_shares():
    one = lambda after: struct.pack("<H", 1) + struct.pack("<HHII", 0x11A, 5, 1, 44) + struct.pack("<I", after)
    exif = b"II*\0" + struct.pack("<I", 8) + one(26) + one(0) + struct.pack("<II", 72, 1)
    made = tags.block(tags.changed(jpeg(exif=exif), {(M, 0x11A): "300"}))
    assert made[44:52] == exif[44:52] and said(made)["XResolution"] == "300"


@pytest.mark.parametrize("key, text", [((C, 0x9003), "17.05.2024"), ((C, 0x9003), "2024:13:01 10:00:00"), ((M, 0x112), "9"), ((G, 2), "69"), ((G, 1), "X"),
                                       ((C, 0x829A), "fort"), ((C, 0x829A), "-1"), ((C, 0x8827), "70000"), ((C, 0x9011), "CET"), ((C, 0x829D), "1 2")])
def test_what_does_not_fit_is_refused(key, text):
    tag = next(t for t in tags.missing([]) if t.key == key)
    with pytest.raises(ValueError):
        tags.check(tag, text)
    with pytest.raises(ValueError):
        tags.changed(jpeg(exif=tiff()), {key: text})


def test_too_much_or_damaged_is_left_alone():
    with pytest.raises(inscribe.Unfit):
        tags.changed(jpeg(exif=tiff()), {(M, 0x13B): "x" * 70000})
    with pytest.raises(inscribe.Unfit):
        tags.changed(jpeg(exif=b"II*\0\xff\xff\0\0"), {(M, 0x13B): "x"})


def test_in_the_library_the_original_is_kept_and_the_newest_word_counts(tmp_path):
    c = Catalog(tmp_path / "l.db", lambda p, s: b"", lambda p: True)
    folder = tmp_path / "b"
    folder.mkdir()
    path = folder / "a.jpg"
    path.write_bytes(old := jpeg(exif=tiff(), noise=END))
    c.set_modes({str(folder): ALWAYS})
    s = path.stat()
    c.store([c.describe(str(path), s.st_size, s.st_mtime)])
    i = c.at(str(path))
    c.update_assets([i], description="Sagt i appen")
    c.put_moments({i: "2001-01-01T00:00:00"})
    c.put_places({i: (1.0, 2.0)})
    c.write_tags(i, {(M, tags.CAPTION): "Fra vinduet", (C, 0x9003): "2020:01:02 03:04:05", (G, 1): "S"})
    info = c.asset(i)
    assert info["exifInfo"]["description"] == "Fra vinduet" and info["localDateTime"].startswith("2020-01-02T03:04:05")
    assert info["exifInfo"]["latitude"] == pytest.approx(-69.65) and info["kept"]
    c.bring_back(i)
    assert path.read_bytes() == old
    with pytest.raises(ValueError):
        c.write_tags(i, {(M, 0x13B): "x" * 70000})
    assert path.read_bytes() == old
    c.close()


def test_nothing_else_is_forgotten(tmp_path):
    c = Catalog(tmp_path / "l.db", lambda p, s: b"", lambda p: True)
    path = tmp_path / "b" / "a.jpg"
    path.parent.mkdir()
    path.write_bytes(jpeg(exif=tiff(gps=False), noise=END))
    c.set_modes({str(path.parent): ALWAYS})
    s = path.stat()
    c.store([c.describe(str(path), s.st_size, s.st_mtime)])
    i = c.at(str(path))
    c.update_assets([i], isFavorite=True)
    c.change_labels([i], ["Ferie"], [])
    album = c.create_album("A", [i])["id"]
    c.put_moments({i: "2001-01-01T00:00:00"})
    c.put_places({i: (1.0, 2.0)})
    c.write_tags(i, {(G, 6): "100", (M, 0x132): "2020:01:02 03:04:05"})
    info = c.asset(i)
    assert info["localDateTime"].startswith("2001-01-01") and info["exifInfo"]["latitude"] == 1.0
    c.write_tags(i, {(C, 0x9003): "2020:01:02 03:04:05", (M, 0x110): "Annet", (M, 0x112): "6", (C, 0x9286): "x" * 9000})
    info = c.asset(i)
    assert info["isFavorite"] and c.labels_of([i]) == {"Ferie": 1} and info["localDateTime"].startswith("2020-01-02")
    assert c.db.execute("SELECT file FROM album_files WHERE album = ?", (album,)).fetchone()[0] == i
    c.close()


def test_the_editor_covers_the_old_value(win, monkeypatch):
    open_local(win)
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v.b_exif.isEnabled())
    told = []

    def use(dialog):
        from PySide6.QtWidgets import QLineEdit
        editor = QLineEdit(dialog.list.viewport())            # as the view makes it when a row is edited
        dialog.list.style().polish(editor)
        told.append((editor.sizeHint().height(), "rgba(" in dialog.list.styleSheet(),
                     "background: #" in dialog.list.styleSheet()))
        editor.deleteLater()
        return 0
    monkeypatch.setattr(ExifDialog, "exec", use)
    v.b_exif.click()
    win.until(lambda: not v._copies and v.info and v.b_exif.isEnabled())
    assert told, "the dialog never opened"
    height, see_through, opaque = told[0]
    # the editor must fit the 28-pixel row and be opaque, or the old value shows through it
    assert height <= EXIF_ROW + 2 and not see_through and opaque


def test_the_window(win, monkeypatch):  # noqa: F811
    open_local(win)
    path = Path(win.paths[2])
    win.box.go_to((0, 0))
    win._open_viewer()
    v = win.viewer
    win.until(lambda: v.b_exif.isEnabled())
    told = []

    def use(dialog):
        win.until(lambda: dialog._there or dialog.empty.isChecked())
        dialog.empty.setChecked(True)
        rows = {r.text(0): r for n in range(dialog.list.topLevelItemCount()) for r in (dialog.list.topLevelItem(n).child(k) for k in range(dialog.list.topLevelItem(n).childCount()))}
        rows["DateTimeOriginal"].setText(1, "i går")
        told.append((dialog.problem.text(), rows["DateTimeOriginal"].text(1), dialog.ok.isEnabled()))
        rows["Artist"].setText(1, "Åse")
        dialog.filter.setText("artis")
        told.append((rows["Artist"].isHidden(), rows["Model"].isHidden(), dialog.ok.text()))
        return 1
    monkeypatch.setattr(ExifDialog, "exec", use)
    v.b_exif.click()
    win.until(lambda: not v._copies and v.info and v.b_exif.isEnabled())       # not read before: it is just then the file is replaced
    assert said(path.read_bytes())["Artist"] == "Åse"
    assert "DateTimeOriginal" in told[0][0] and told[0][1:] == ("", False) and told[1] == (False, True, "&Lagre 1 endring")
