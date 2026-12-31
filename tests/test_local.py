"""Pictures on this PC: what is read from the files, the catalog and the search through folders. The files made here
are the only ones touched."""

import os
import sqlite3
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import config, exif, metadata, rename, scanner
from core.catalog import ALWAYS, NEVER, ONCE, Catalog, cut_off, ident
from core.library import asset_from_dto, assets_from_bucket, day_view, filter_view, search_view, timeline_view, yearly_view


def tiff(taken="2024:05:17 17:34:12", turned=1, make="Google", gps=True) -> bytes:
    """A small Exif block, little-endian."""
    pool, out = bytearray(), {}

    def table(entries, at, extra):
        n = len(entries)
        body, tail = struct.pack("<H", n), bytearray()
        free = at + 2 + 12 * n + 4
        for tag, kind, count, data in entries:
            if len(data) <= 4:
                body += struct.pack("<HHI", tag, kind, count) + data.ljust(4, b"\0")
            else:
                body += struct.pack("<HHII", tag, kind, count, free + len(tail))
                tail += data
        return body + b"\0\0\0\0" + bytes(tail)
    text = lambda s: s.encode() + b"\0"
    inner = [(0x829A, 5, 1, struct.pack("<II", 1, 250)), (0x829D, 5, 1, struct.pack("<II", 18, 10)),
             (0x8827, 3, 1, struct.pack("<H", 64)), (0x9003, 2, 20, text(taken))]
    place = [(1, 2, 2, b"N\0"), (2, 5, 3, struct.pack("<6I", 69, 1, 39, 1, 0, 1)), (3, 2, 2, b"E\0"),
             (4, 5, 3, struct.pack("<6I", 18, 1, 57, 1, 0, 1))]
    main = [(0x10F, 2, len(make) + 1, text(make)), (0x110, 2, 8, text("Pixel 8")), (0x112, 3, 1, struct.pack("<H", turned)),
            (0x8769, 4, 1, b"\0\0\0\0")] + ([(0x8825, 4, 1, b"\0\0\0\0")] if gps else [])
    size = len(table(main, 8, 0))
    a = 8 + size
    b = a + len(table(inner, a, 0))
    main[3] = (0x8769, 4, 1, struct.pack("<I", a))
    if gps:
        main[4] = (0x8825, 4, 1, struct.pack("<I", b))
    return b"II*\0\x08\0\0\0" + table(main, 8, 0) + table(inner, a, 0) + (table(place, b, 0) if gps else b"")


XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:lr="http://ns.adobe.com/lightroom/1.0/"><rdf:Description>
 <dc:subject><rdf:Bag><rdf:li>Italia</rdf:li><rdf:li>Bestemor Åse</rdf:li></rdf:Bag></dc:subject>
 <lr:hierarchicalSubject><rdf:Bag><rdf:li>Ferie|Italia</rdf:li></rdf:Bag></lr:hierarchicalSubject>
 <dc:description><rdf:Alt><rdf:li>På stranden</rdf:li></rdf:Alt></dc:description>
 </rdf:Description></rdf:RDF></x:xmpmeta>""".encode()


def jpeg(w=400, h=300, exif: bytes | None = None, xmp: bytes | None = None, iptc: list[str] = (), noise: bytes = b"") -> bytes:
    part = lambda marker, body: b"\xff" + bytes([marker]) + struct.pack(">H", len(body) + 2) + body
    out = b"\xff\xd8"
    if exif:
        out += part(0xE1, b"Exif\0\0" + exif)
    if xmp:
        out += part(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + xmp)
    if iptc:
        body = b"".join(b"\x1c\x02\x19" + struct.pack(">H", len(w.encode("cp1252"))) + w.encode("cp1252") for w in iptc)
        out += part(0xED, b"Photoshop 3.0\0" + b"8BIM\x04\x04\0\0" + struct.pack(">I", len(body)) + body)
    return out + part(0xC0, b"\x08" + struct.pack(">HH", h, w) + b"\x03") + b"\xff\xda" + noise


def mp4(w=1920, h=1080, turned=False, length=5000) -> bytes:
    box = lambda kind, body: struct.pack(">I", len(body) + 8) + kind + body
    made = 2082844800 + 1715960000
    head = box(b"mvhd", struct.pack(">IIIII", 0, made, made, 1000, length) + bytes(80))
    matrix = struct.pack(">9i", *((0, 65536, 0, -65536, 0, 0, 0, 0, 1 << 30) if turned else (65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30)))
    track = box(b"tkhd", bytes(24) + bytes(16) + matrix + struct.pack(">II", w << 16, h << 16))
    return box(b"ftyp", b"isom0000") + box(b"mdat", bytes(5000)) + box(b"moov", head + box(b"trak", track))


def write(path: Path, data: bytes, when: float | None = None) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if when:
        os.utime(path, (when, when))
    return str(path)


@pytest.fixture
def pc(tmp_path):
    """A catalog and a folder of pictures: pc.pictures. pc.scan() searches."""
    binned = []

    def recycle(path):
        if "låst" in path:
            return False
        os.rename(path, tmp_path / f"bin{len(binned)}")
        binned.append(path)
        return True
    c = Catalog(tmp_path / "library.db", lambda path, size: f"{size}:{path}".encode(), recycle)
    c.pictures, c.binned = tmp_path / "Bilder", binned
    c.pictures.mkdir()
    c.told = []
    c.scan = lambda **k: scanner.scan(c, lambda *a: c.told.append(a), threading.Event(), **k)
    yield c
    c.close()


def names(view) -> list[str]:
    return [a.id for s in view.sections for a in (s.assets if s.assets is not None else view.load(s))]


# ---- what is read from the files
def test_a_jpeg_tells_everything(tmp_path):
    f = metadata.read(Path(write(tmp_path / "a.jpg", jpeg(4000, 3000, tiff(turned=6), XMP, ["Hytta på Årnes"]))))
    assert (f.width, f.height) == (3000, 4000) and f.taken == "2024-05-17T17:34:12"
    assert (f.make, f.model, f.aperture, f.exposure, f.iso) == ("Google", "Pixel 8", 1.8, "1/250", 64)
    assert f.lat == pytest.approx(69.65) and f.lon == pytest.approx(18.95) and f.caption == "På stranden"
    assert f.tags == ["Bestemor Åse", "Ferie/Italia", "Hytta på Årnes"]


def test_a_large_profile_before_the_size(tmp_path):
    big = b"".join(b"\xff\xe2\xff\xff" + bytes(65533) for _ in range(6))
    data = jpeg(800, 600)
    f = metadata.read(Path(write(tmp_path / "a.jpg", data[:2] + big + data[2:])))
    assert (f.width, f.height) == (800, 600)


def test_video(tmp_path):
    f = metadata.read(Path(write(tmp_path / "a.mp4", mp4())))
    assert (f.width, f.height, f.duration) == (1920, 1080, 5000) and f.taken.startswith("2024-05-17T")
    f = metadata.read(Path(write(tmp_path / "b.mov", mp4(turned=True))))
    assert (f.width, f.height) == (1080, 1920)


def test_formats_qt_writes(tmp_path):
    from PySide6.QtGui import QImage
    image = QImage(320, 200, QImage.Format.Format_RGB32)
    image.fill(0)
    for kind in ("png", "webp", "bmp", "tif", "jpg"):
        path = tmp_path / f"a.{kind}"
        assert image.save(str(path))
        f = metadata.read(path)
        assert (f.width, f.height) == (320, 200), kind


def test_heic_finds_exif_and_size(tmp_path):
    ispe = lambda w, h: b"\0\0\0\x14ispe\0\0\0\0" + struct.pack(">II", w, h)
    data = b"\0\0\0\x18ftypheic" + bytes(12) + ispe(512, 512) + ispe(4032, 3024) + b"\0\0\0\x09irot\x01" + b"Exif\0\0" + tiff()
    f = metadata.read(Path(write(tmp_path / "a.heic", data)))
    assert (f.width, f.height) == (3024, 4032) and f.taken == "2024-05-17T17:34:12"


@pytest.mark.parametrize("data", [b"\xff\xd8", b"\xff\xd8\xff\xe1\xff", jpeg(exif=b"II*\0\xff\xff\xff\xff"), b"\x89PNG\r\n\x1a\n\0",
                                  b"RIFF\xff\xff\xff\xffWEBP", b"II*\0", mp4()[:5030], b"GIF89a", b"BM", b"x" * 40,
                                  jpeg(xmp=b"<x:xmpmeta><broken</x:xmpmeta>"), b"\0\0\0\0ftyp", b"\0\0\0\x01mdat"])
def test_damaged_files_never_stop_anything(tmp_path, data):
    for kind in ("jpg", "heic", "mp4"):
        metadata.read(Path(write(tmp_path / f"a.{kind}", data)))


@pytest.mark.parametrize("name, when", [
    ("IMG_20200916_122744.jpg", "2020-09-16T12:27:44"), ("PXL_20241027_183203048.MP.jpg", "2024-10-27T18:32:03"),
    ("Screenshot_2026-06-23-181107.png", "2026-06-23T18:11:07"), ("IMG-20210615-WA0003.jpg", "2021-06-15T00:00:00"),
    ("Skjermbilde 2026-04-07 181025.png", "2026-04-07T18:10:25"), ("P1010156.JPG", ""), ("20991399_1.jpg", ""),
    ("1234567890123.jpg", "")])
def test_time_in_the_name(name, when):
    assert metadata.from_name(name) == when


# ---- the search through folders
def test_scan_reads_only_and_finds_changes(pc):
    a = write(pc.pictures / "a.jpg", jpeg(exif=tiff()), 1e9)
    write(pc.pictures / "Ferie" / "b.JPG", jpeg(300, 400), 1.1e9)
    write(pc.pictures / "notat.txt", b"x")
    write(pc.pictures / "$RECYCLE" / "c.jpg", jpeg())
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in pc.pictures.rglob("*") if p.is_file()}
    pc.set_modes({str(pc.pictures): ALWAYS})
    assert pc.scan() == 2 and pc.total() == 2 and pc.told[-1][0] == 2
    assert {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in pc.pictures.rglob("*") if p.is_file()} == before
    assert pc.scan() == 0
    write(Path(a), jpeg(900, 300), 1.2e9)
    old = pc.asset(ident(a))["thumbhash"]
    assert pc.scan() == 1 and pc.asset(ident(a))["width"] == 900 and pc.asset(ident(a))["thumbhash"] != old
    os.remove(a)
    assert pc.scan() == 1 and pc.total() == 1


def test_folders_follow_the_nearest_answer(pc):
    root = pc.pictures
    for name in ("a.jpg", "Privat/b.jpg", "Privat/Dele/c.jpg", "Gammelt/d.jpg"):
        write(root / name, jpeg())
    pc.set_modes({str(root): ALWAYS, str(root / "Privat"): NEVER, str(root / "Privat" / "Dele"): ALWAYS})
    pc.scan()
    assert {a["originalFileName"] for a in pc.search("")["items"]} == {"a.jpg", "c.jpg", "d.jpg"}
    tree = {f["name"]: (f["count"], f["parent"] and os.path.basename(f["parent"])) for f in pc.folder_tree()}
    assert tree == {"Bilder": (3, None), "Privat": (1, "Bilder"), "Dele": (1, "Privat"), "Gammelt": (1, "Bilder")}
    pc.set_modes({str(root): ALWAYS, str(root / "Gammelt"): NEVER, str(root / "Privat"): NEVER})
    assert [a["originalFileName"] for a in pc.search("")["items"]] == ["a.jpg"]


def test_once_is_not_searched_again(pc):
    write(pc.pictures / "a.jpg", jpeg())
    pc.set_modes({str(pc.pictures): ONCE})
    pc.scan()
    write(pc.pictures / "b.jpg", jpeg())
    pc.scan()
    assert pc.total() == 1
    pc.set_modes(pc.modes())                    # saving the same choice again changes nothing
    pc.scan()
    assert pc.total() == 1
    pc.scan(everything=True)
    assert pc.total() == 2


def test_a_missing_disk_keeps_its_pictures(pc):
    write(pc.pictures / "a.jpg", jpeg())
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()
    os.rename(pc.pictures, pc.pictures.with_name("borte"))
    assert pc.scan() == 0 and pc.total() == 1
    os.rename(pc.pictures.with_name("borte"), pc.pictures)


def test_a_moved_file_keeps_star_caption_and_album(pc):
    a = write(pc.pictures / "Ny mappe" / "a.jpg", jpeg(noise=b"abc"), 1e9)
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()
    pc.update_assets([ident(a)], isFavorite=True, description="Hei")
    album = pc.create_album("Best", [ident(a)])["id"]
    os.rename(pc.pictures / "Ny mappe", pc.pictures / "Ferie 2024")
    pc.scan()
    new = ident(str(pc.pictures / "Ferie 2024" / "a.jpg"))
    assert pc.total() == 1 and pc.asset(new)["isFavorite"] and pc.asset(new)["exifInfo"]["description"] == "Hei"
    assert names(timeline_view(pc, "", album_id=album)) == [new]


def test_stopping_the_search(pc):
    for i in range(20):
        write(pc.pictures / f"{i}" / "a.jpg", jpeg())
    pc.set_modes({str(pc.pictures): ALWAYS})
    stop = threading.Event()
    stop.set()
    assert scanner.scan(pc, lambda *a: None, stop) == 0
    assert pc.scan() == 20


# ---- the questions the app asks
def test_views(pc):
    a = write(pc.pictures / "Ferie" / "a.jpg", jpeg(exif=tiff(), xmp=XMP))
    b = write(pc.pictures / "IMG_20230102_030405.jpg", jpeg(300, 400))
    v = write(pc.pictures / "Ferie" / "Sør" / "v.mp4", mp4())
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()
    everything = timeline_view(pc, "Alle bilder")
    assert [(s.title, s.count) for s in everything.sections] == [("Mai 2024", 2), ("Januar 2023", 1)]
    asset = everything.load(everything.sections[1])[0]
    assert asset.id == ident(b) and asset.is_image and asset.ratio == 0.75
    assert set(names(timeline_view(pc, "", folder=str(pc.pictures / "Ferie")))) == {ident(a), ident(v)}
    assert not names(timeline_view(pc, "", folder=str(pc.pictures / "Fer")))
    assert names(timeline_view(pc, "", tagId="Ferie")) == [ident(a)]
    assert {t["value"] for t in pc.tags()} == {"Ferie/Italia", "Bestemor Åse"}
    assert names(filter_view(pc, "", make="Google", model="Pixel 8")) == [ident(a)]
    assert names(search_view(pc, "ÅSE ferie", False)) == [ident(a)]
    assert ident(a) in names(day_view(pc, "2024-05-17"))
    info = pc.asset(ident(a))
    assert info["exifInfo"]["description"] == "På stranden" and info["tags"][1]["value"] == "Ferie/Italia"
    pc.update_assets([ident(a)], description="")
    assert pc.asset(ident(a))["exifInfo"]["description"] == ""
    pc.update_assets([ident(b)], isFavorite=True)
    assert names(timeline_view(pc, "", isFavorite=True)) == [ident(b)]
    assert pc.url(ident(v)).startswith("file:///") and pc.url(ident(v)).endswith("v.mp4")
    album = pc.create_album("Best", [ident(a)])["id"]
    assert [r["success"] for r in pc.add_to_album(album, [ident(a), ident(b)])] == [False, True]
    assert pc.albums() == [{"id": album, "albumName": "Best", "assetCount": 2}]


def test_the_words_under_a_picture_come_from_the_files(pc):
    """The timeline on the PC knows the file name, unlike Immich's own. The caption comes with the picture itself."""
    a = write(pc.pictures / "IMG_20240517_101112.jpg", jpeg(exif=tiff(), xmp=XMP))
    ready(pc)
    v = timeline_view(pc, "Alle bilder")
    assert [(s.title, s.count) for s in v.sections] == [("Mai 2024", 1)]
    found = v.load(v.sections[0])[0]
    assert found.name == "IMG_20240517_101112.jpg" and found.note == ""
    # the names come straight from the bucket; the bucket has no captions
    d = pc.bucket(v.sections[0].bucket)
    assert d["originalFileName"] == ["IMG_20240517_101112.jpg"]
    assert [asset.name for asset in assets_from_bucket(d)] == ["IMG_20240517_101112.jpg"]
    assert [asset.note for asset in assets_from_bucket(d)] == [""]
    # the caption comes with the picture itself: the one in the file, until the user changes it
    assert asset_from_dto(pc.search("IMG_20240517")["items"][0]).note == "På stranden"
    pc.update_assets([ident(a)], description="God kveld")
    assert asset_from_dto(pc.search("IMG_20240517")["items"][0]).note == "God kveld"


def test_trash_keeps_what_windows_refuses(pc):
    a, b = write(pc.pictures / "a.jpg", jpeg()), write(pc.pictures / "låst.jpg", jpeg())
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()
    with pytest.raises(ValueError, match="1 av 2.*låst"):
        pc.trash_assets([ident(a), ident(b)])
    assert pc.binned == [a] and os.path.exists(b) and pc.total() == 1


def ready(pc):
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()


def test_trash_on_a_disk_that_is_not_connected(pc):
    a = write(pc.pictures / "a.jpg", jpeg())
    ready(pc)
    away = pc.pictures.with_name("borte")
    os.rename(pc.pictures, away)
    pc._recycle = lambda path: False
    with pytest.raises(ValueError, match="koblet til"):
        pc.trash_assets([ident(a)])
    assert pc.total() == 1
    os.rename(away, pc.pictures)
    os.remove(a)
    pc.trash_assets([ident(a)])                 # gone already: nothing to refuse
    assert pc.total() == 0


# ---- found by the review of 0.5.0
@pytest.mark.parametrize("when", [-1.0, -5e8, 4e10, 2e11])
def test_strange_dates_do_not_hide_other_pictures(pc, when):
    from core.catalog import metadata as m
    assert m.from_clock(when)[4] in "-0123456789"
    a = write(pc.pictures / "a.jpg", jpeg())
    write(pc.pictures / "b.jpg", jpeg())
    try:
        os.utime(a, (when, when))
    except OSError:
        return                                  # Windows itself refuses it
    ready(pc)
    assert pc.total() == 2


def test_one_file_that_cannot_be_described_is_skipped(pc, monkeypatch):
    for name in "abc":
        write(pc.pictures / f"{name}.jpg", jpeg())
    real = metadata.read
    monkeypatch.setattr(metadata, "read", lambda p: 1 / 0 if p.name == "b.jpg" else real(p))
    ready(pc)
    assert pc.total() == 2


def test_a_video_of_unknown_length(pc):
    data = mp4()
    old = data[data.index(b"mvhd") + 4:data.index(b"mvhd") + 24]
    new = struct.pack(">IIIII", 0, 0, 0, 1, 0xFFFFFFFF)
    write(pc.pictures / "a.mp4", data.replace(old, new))
    write(pc.pictures / "b.jpg", jpeg())
    ready(pc)
    assert pc.total() == 2


def test_a_large_folder_with_a_new_name_keeps_every_star(pc, monkeypatch):
    monkeypatch.setattr(scanner.config, "SCAN_BATCH", 20)
    paths = [write(pc.pictures / "Gammel" / f"{i}.jpg", jpeg(100 + i, 100)) for i in range(150)]
    ready(pc)
    pc.update_assets([ident(p) for p in paths], isFavorite=True)
    os.rename(pc.pictures / "Gammel", pc.pictures / "Ny")
    pc.scan()
    assert pc.total() == 150 and len(names(timeline_view(pc, "", isFavorite=True))) == 150


def test_one_file_with_a_new_name_keeps_its_star_but_lookalikes_do_not_get_it(pc):
    a = write(pc.pictures / "a.jpg", jpeg(), 1e9)
    ready(pc)
    pc.update_assets([ident(a)], isFavorite=True)
    os.rename(a, pc.pictures / "Bestemor.jpg")
    pc.scan()
    assert names(timeline_view(pc, "", isFavorite=True)) == [ident(str(pc.pictures / "Bestemor.jpg"))]
    os.remove(pc.pictures / "Bestemor.jpg")
    pc.scan()
    write(pc.pictures / "annet.jpg", jpeg(), 1e9)       # turns up later, and only looks the same from outside
    pc.scan()
    assert not names(timeline_view(pc, "", isFavorite=True))


def test_only_upper_and_lower_case_changed(pc, monkeypatch):
    monkeypatch.setattr(scanner.config, "SCAN_BATCH", 5)
    for i in range(30):
        write(pc.pictures / f"A{i}.jpg", jpeg())
    ready(pc)
    for i in range(30):
        os.rename(pc.pictures / f"A{i}.jpg", pc.pictures / f"a{i}.JPG")
    pc.scan()
    assert pc.total() == 30 and pc.search("")["items"][0]["originalFileName"].startswith("a")


def test_another_picture_under_the_same_name_starts_clean(pc):
    a = Path(write(pc.pictures / "IMG_0001.jpg", jpeg(exif=tiff())))
    ready(pc)
    pc.update_assets([ident(str(a))], isFavorite=True, description="Mormor")
    a.unlink()
    write(a, jpeg(exif=tiff("2025:01:01 10:00:00"), noise=b"ny" * 500))
    pc.scan()
    info = pc.asset(ident(str(a)))
    assert not info["isFavorite"] and info["exifInfo"]["description"] == ""


def test_leaving_out_a_folder_and_taking_it_back_keeps_stars(pc):
    a = write(pc.pictures / "a.jpg", jpeg())
    ready(pc)
    pc.update_assets([ident(a)], isFavorite=True)
    pc.set_modes({})
    assert pc.total() == 0
    ready(pc)
    assert pc.asset(ident(a))["isFavorite"]


def test_a_file_that_could_not_be_read_is_read_later(pc, monkeypatch):
    a = write(pc.pictures / "a.jpg", jpeg(exif=tiff()))
    real = metadata.read

    def busy(path):
        raise PermissionError
    monkeypatch.setattr(metadata, "read", busy)
    ready(pc)
    assert pc.asset(ident(a))["width"] == 0
    monkeypatch.setattr(metadata, "read", real)
    pc.scan()
    assert pc.asset(ident(a))["width"] == 400 and pc.scan() == 0


def test_background_jobs_do_not_leave_connections(pc):
    from PySide6.QtCore import QThreadPool
    pool = QThreadPool()
    for _ in range(40):
        pool.start(lambda: pc.total())
    assert pool.waitForDone(10000)
    assert len(pc._open) <= pool.maxThreadCount() + 1


def test_nothing_is_stored_after_the_search_was_stopped(pc):
    a = write(pc.pictures / "a.jpg", jpeg())
    stop = threading.Event()
    stop.set()
    row = pc.describe(a, 10, 1e9)
    assert not pc.store([row], cancel=stop) and not pc.finish([a], stop) and pc.total() == 0


def test_a_share_as_a_chosen_folder():
    assert Catalog.mode_of("\\\\srv\\share\\", {"\\\\srv\\share": ALWAYS}) == ALWAYS
    assert Catalog.mode_of("D:\\", {"d:\\": ALWAYS}) == ALWAYS and Catalog.mode_of("E:\\x", {"D:\\": ALWAYS}) == NEVER


def test_a_copy_is_a_new_file_beside_the_original(pc):
    a = write(pc.pictures / "a.jpg", jpeg(exif=tiff()), 1e9)
    pc.set_modes({str(pc.pictures): ALWAYS})
    pc.scan()
    pc.update_assets([ident(a)], isFavorite=True)
    other = write(pc.pictures / "a (redigert).jpg", b"noe annet")
    new, known = pc.store_copy(pc.asset(ident(a)), "a (redigert).jpg", jpeg(200, 100, tiff()), "image/jpeg")
    assert not known and pc.asset(new)["originalFileName"] == "a (redigert) (2).jpg" and pc.asset(new)["width"] == 200
    assert Path(other).read_bytes() == b"noe annet" and Path(a).read_bytes() == jpeg(exif=tiff())
    pc.copy_details(ident(a), new)
    assert pc.asset(new)["isFavorite"] and not list(pc.pictures.glob("*.part"))


def test_a_damaged_database_starts_over(tmp_path):
    (tmp_path / "library.db").write_bytes(b"dette er ikke en database" * 100)
    c = Catalog(tmp_path / "library.db", None, None)
    assert c.total() == 0 and c.damaged.exists() and c.damaged.suffix == ".damaged"
    c.close()


def test_reading_goes_on_while_the_search_writes(pc):
    with pc.write() as db:
        db.execute("INSERT INTO albums VALUES ('x', 'y')")
        out = []
        t = threading.Thread(target=lambda: out.append(len(pc.albums())))
        began = time.monotonic()
        t.start()
        t.join(5)
        assert out == [0] and time.monotonic() - began < 1


def test_order_and_kind(tmp_path):
    top = tmp_path / "Bilder"
    for name, size, when in (("IMG 10.jpg", 10, "2024:05:17 10:00:00"), ("IMG 2.jpg", 3 << 20, "2023:01:02 10:00:00"),
                             ("Århus.jpg", 50, "2024:05:01 10:00:00"), ("Ærlig.jpg", 60, "2022:05:01 10:00:00"),
                             ("7.jpg", 70, "2021:05:01 10:00:00"), ("_x.jpg", 80, "2020:05:01 10:00:00")):
        write(top / name, jpeg(exif=tiff(when), noise=b"n" * size))
    write(top / "film.mp4", mp4())
    c = Catalog(tmp_path / "db", lambda p, s: b"", lambda p: True)
    c.set_modes({str(top): ALWAYS})
    scanner.scan(c, lambda *a: None, threading.Event())

    def names(view):
        return [(s.title, [c.asset(a.id)["originalFileName"] for a in (s.assets or view.load(s))]) for s in view.sections]
    flat = lambda view: [n for _t, part in names(view) for n in part]
    by_name = timeline_view(c, "Alle", by="name")
    assert names(by_name) == [("#", ["_x.jpg"]), ("0–9", ["7.jpg"]), ("F", ["film.mp4"]), ("I", ["IMG 2.jpg", "IMG 10.jpg"]),
                              ("Æ", ["Ærlig.jpg"]), ("Å", ["Århus.jpg"])]
    assert flat(timeline_view(c, "Alle", by="name_down")) == flat(by_name)[::-1]
    newest = flat(timeline_view(c, "Alle"))
    assert flat(timeline_view(c, "Alle", by="oldest")) == newest[::-1] and len(newest) == 7
    assert [t for t, _n in names(timeline_view(c, "Alle", by="size"))] == ["1–5 MB", "Under 1 MB"]
    assert flat(timeline_view(c, "Alle", kind="video")) == ["film.mp4"]
    assert "film.mp4" not in flat(timeline_view(c, "Alle", kind="image", by="name"))
    assert flat(search_view(c, "img", False, by="name", kind="image")) == ["IMG 2.jpg", "IMG 10.jpg"]
    assert flat(search_view(c, "img", False, by="oldest")) == ["IMG 2.jpg", "IMG 10.jpg"]
    assert flat(day_view(c, "2024-05-17", by="name")) == ["film.mp4", "IMG 10.jpg"]
    assert [t for t, _n in names(filter_view(c, "Google", make="Google", by="oldest"))][0] == "Mai 2020"
    assert flat(filter_view(c, "Google", make="Google", by="name"))[-1] == "Århus.jpg"
    c.close()


# ---- new names
def loved(pc, count=4):
    """Pictures with a star, a caption, a label and an album each: their paths, in order."""
    paths = [write(pc.pictures / f"{chr(97 + n)}.jpg", jpeg(100 + n, 100), 1e9 + n) for n in range(count)]
    ready(pc)
    ids = [ident(p) for p in paths]
    for n, i in enumerate(ids):
        pc.update_assets([i], isFavorite=True, description=f"tekst {n}")
    pc.change_labels(ids, ["Hytta"], [])
    pc.create_album("Tur", ids)
    return paths


def kept(pc) -> dict[str, tuple]:
    """What the user has said about each file, by the width that tells which picture it is."""
    found = {}
    for a in pc.search("")["items"]:
        info = pc.asset(a["id"])
        found[info["width"]] = (Path(info["originalPath"]).name, info["isFavorite"], info["exifInfo"]["description"],
                                [t["value"] for t in info["tags"]])
    return found


def journal(pc):
    return pc.db.execute("SELECT * FROM moving").fetchall()


def noted(pc, *names):
    for n in names:
        (pc.pictures / n).write_text(n)


def to(pc, paths, *new):
    return [(pc.at(p), str(pc.pictures / n)) for p, n in zip(paths, new)]


def test_a_search_in_the_middle_of_new_names_loses_nothing(pc, monkeypatch):
    paths = loved(pc)
    real, others = os.rename, []

    def slow(a, b):
        real(a, b)
        t = threading.Thread(target=pc.scan, kwargs={"everything": True})       # as F5 in the middle
        t.start()
        others.append(t)
        time.sleep(.02)
    monkeypatch.setattr(rename.os, "rename", slow)
    pc.rename(to(pc, paths, "1.jpg", "2.jpg", "3.jpg", "4.jpg"))
    monkeypatch.setattr(rename.os, "rename", real)
    for t in others:
        t.join(20)
    pc.scan(everything=True)
    assert kept(pc) == {100 + n: (f"{n + 1}.jpg", True, f"tekst {n}", ["Hytta"]) for n in range(4)}
    assert pc.albums()[0]["assetCount"] == 4 and not journal(pc)


KILLED = """
import os, sys
sys.path.insert(0, sys.argv[1])
from core import rename
from core.catalog import Catalog
real, calls = os.rename, []
def rename_(a, b):
    if len(calls) == int(sys.argv[3]):
        os._exit(7)
    calls.append(a)
    real(a, b)
rename.os.rename = rename_
c = Catalog(sys.argv[2], None, None)
c.rename([tuple(p.split("|")) for p in sys.argv[4:]]) if sys.argv[4:] else c.recover()
"""


def killed(tmp_path, after, pairs=()):
    """The app gives files new names, or puts right what was stopped, and is stopped itself after so many files."""
    said = subprocess.run([sys.executable, "-c", KILLED, str(Path(__file__).parent.parent), str(tmp_path / "library.db"),
                           str(after), *("|".join(p) for p in pairs)], capture_output=True, text=True, timeout=30)
    assert said.returncode == 7, said.stderr


@pytest.mark.parametrize("after, again", [(1, 0), (2, 1), (3, 1), (3, 2), (4, 1), (4, 2), (4, 3)])
def test_killed_in_the_middle_of_new_names_and_once_more_at_the_next_start(pc, tmp_path, after, again):
    paths = loved(pc)
    before = kept(pc)
    killed(tmp_path, after, to(pc, paths, "b.jpg", "a.jpg", "d.jpg", "e.jpg"))       # two that swap, and two in a row
    if again:
        killed(tmp_path, again)
    pc.scan()
    assert kept(pc) == before and sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg", "c.jpg", "d.jpg"] and not journal(pc)
    pc.scan()
    assert kept(pc) == before


@pytest.mark.parametrize("fails", range(5))
def test_all_or_nothing(pc, monkeypatch, fails):
    paths = loved(pc)
    before, real, calls = kept(pc), os.rename, []

    def rename_(a, b):
        calls.append(a)
        if len(calls) == fails + 1:
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(rename.config, "RENAME_WAITS", ())       # the first no is final
    monkeypatch.setattr(rename.os, "rename", rename_)
    with pytest.raises(PermissionError):
        pc.rename(to(pc, paths, "b.jpg", "a.jpg", "d.jpg", "e.jpg"))
    assert kept(pc) == before and sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg", "c.jpg", "d.jpg"] and not journal(pc)


def test_a_library_that_is_busy_does_not_mix_up_two_that_swap(pc, monkeypatch):
    paths = loved(pc, 2)
    before = kept(pc)
    other = sqlite3.connect(pc.database, isolation_level=None, check_same_thread=False)
    pc.db.execute("PRAGMA busy_timeout = 50")
    real = os.rename

    def rename_(a, b):
        real(a, b)
        if a.endswith(".immicasa") and not other.in_transaction:
            other.execute("BEGIN IMMEDIATE")                    # right after the last file
    monkeypatch.setattr(rename.os, "rename", rename_)
    with pytest.raises(sqlite3.OperationalError):
        pc.rename(to(pc, paths, "b.jpg", "a.jpg"))
    other.execute("ROLLBACK")
    other.close()
    for _ in range(2):
        pc.scan()
        assert kept(pc) == before and not journal(pc)


def test_one_that_was_deleted_stops_it_before_anything_is_done(pc):
    paths = loved(pc)
    before = kept(pc)
    os.remove(paths[0])
    with pytest.raises(FileNotFoundError):
        pc.rename(to(pc, paths, "b.jpg", "c.jpg", "d.jpg", "e.jpg"))
    assert kept(pc) == before and sorted(os.listdir(pc.pictures)) == ["b.jpg", "c.jpg", "d.jpg"] and not journal(pc)


def test_a_disk_that_disappears_halfway(pc, monkeypatch):
    paths = loved(pc)
    before, real, away, calls = kept(pc), os.rename, pc.pictures.with_name("borte"), []

    def rename_(a, b):
        real(a, b)
        calls.append(a)
        if len(calls) == 3:
            real(pc.pictures, away)
    monkeypatch.setattr(rename.os, "rename", rename_)
    with pytest.raises(rename.Halfway) as e:
        pc.rename(to(pc, paths, "b.jpg", "c.jpg", "d.jpg", "a.jpg"))
    assert "4 filer får det gamle navnet tilbake" in str(e.value) and not e.value.moved
    monkeypatch.setattr(rename.os, "rename", real)
    pc.scan()
    os.rename(away, pc.pictures)
    pc.scan()
    assert kept(pc) == before and pc.albums()[0]["assetCount"] == 4 and not journal(pc)


def test_only_the_case_changed_and_then_it_failed(pc, monkeypatch):
    paths = loved(pc, 2)
    free = refusing(monkeypatch, "2.jpg")
    with pytest.raises(PermissionError):
        pc.rename(to(pc, paths, "A.JPG", "2.jpg"))
    free()
    assert sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg"]
    pc.rename(to(pc, paths[:1], "A.JPG"))
    assert "A.JPG" in os.listdir(pc.pictures) and kept(pc)[100][:2] == ("A.JPG", True)


def test_notes_from_other_programs_come_along(pc):
    f = [write(pc.pictures / n, jpeg(100 + i, 100)) for i, n in enumerate(("a.CR2", "a.jpg", "b.jpg", "c.cr3"))]
    noted(pc, "a.xmp", "b.xmp", "c.cr3.xmp")
    ready(pc)
    pairs = to(pc, f, "n-001.CR2", "n-002.jpg", "n-003.jpg", "n-004.cr3")
    undo = pc.rename(pairs)
    now = {p.name: p.read_bytes() for p in pc.pictures.iterdir() if p.suffix == ".xmp"}
    assert now == {"n-001.xmp": b"a.xmp", "n-003.xmp": b"b.xmp", "n-004.cr3.xmp": b"c.cr3.xmp"} and undo == [(i, old) for (i, _new), old in zip(pairs, f)]
    pc.rename(undo)
    assert sorted(os.listdir(pc.pictures)) == ["a.CR2", "a.jpg", "a.xmp", "b.jpg", "b.xmp", "c.cr3", "c.cr3.xmp"]


@pytest.mark.parametrize("raw", ["a.dng", "a.PEF", "a.srw"])
def test_notes_about_a_raw_file_that_stays_stay_too(pc, raw):
    f = write(pc.pictures / "a.jpg", jpeg())
    noted(pc, raw, "a.xmp")
    ready(pc)
    pc.rename(to(pc, [f], "n.jpg"))
    assert {"n.jpg", raw, "a.xmp"} == set(os.listdir(pc.pictures))


@pytest.mark.parametrize("stuck", ["a.jpg", "a.xmp"])
def test_a_picture_and_its_notes_are_never_parted(pc, monkeypatch, stuck):
    paths = loved(pc, 2)
    noted(pc, "a.xmp", "b.xmp")
    before = kept(pc)
    free = refusing(monkeypatch, "m.jpg", stuck)
    with pytest.raises(OSError):
        pc.rename(to(pc, paths, "n.jpg", "m.jpg"))
    if stuck == "a.jpg":                                        # it waits, and its notes with it
        assert sorted(os.listdir(pc.pictures)) == ["b.jpg", "b.xmp", "n.jpg", "n.xmp"] and kept(pc)[100][0] == "n.jpg"
    free()
    pc.scan()
    assert sorted(os.listdir(pc.pictures)) == ["a.jpg", "a.xmp", "b.jpg", "b.xmp"] and kept(pc) == before and not journal(pc)
    assert (pc.pictures / "a.xmp").read_text() == "a.xmp" and (pc.pictures / "b.xmp").read_text() == "b.xmp"


def slowly(monkeypatch, wait=.3) -> threading.Event:
    """Every file takes its time to get a new name. The event is set when the first one has begun."""
    real, begun = os.rename, threading.Event()

    def rename_(a, b):
        begun.set()
        time.sleep(wait)
        real(a, b)
    monkeypatch.setattr(rename.os, "rename", rename_)
    return begun


@pytest.fixture
def other(pc, tmp_path):
    """The same library in another window: a lock in Windows keeps two threads apart just as it does two programs."""
    c = Catalog(tmp_path / "library.db", lambda path, _size: Path(path).read_bytes(), None)
    yield c
    c.close()


def test_a_search_waits_for_new_names_in_another_window(pc, other, monkeypatch):
    paths, begun = loved(pc, 2), slowly(monkeypatch)
    worker = threading.Thread(target=lambda: other.rename(to(pc, paths, "x.jpg", "y.jpg")))
    worker.start()
    begun.wait()
    assert pc.names()[1] and not pc.wait_for_names(0)
    pc.scan(everything=True)
    assert not journal(pc)
    worker.join()
    assert kept(pc) == {100: ("x.jpg", True, "tekst 0", ["Hytta"]), 101: ("y.jpg", True, "tekst 1", ["Hytta"])}


def test_a_search_can_be_stopped_while_it_waits_for_another_window(pc, other, monkeypatch):
    paths, begun, stop, told = loved(pc, 2), slowly(monkeypatch), threading.Event(), []
    monkeypatch.setattr(scanner.config, "SCAN_TELL_S", .02)
    worker = threading.Thread(target=lambda: other.rename(to(pc, paths, "x.jpg", "y.jpg")))
    worker.start()
    begun.wait()
    scanner.scan(pc, lambda *a: told.append(a) or stop.set(), stop)
    assert len(told) == 1 and pc.names()[1]
    worker.join()


@pytest.mark.parametrize("what", ("delete", "rename", "draw", "read"))
def test_what_another_window_does_meanwhile_reaches_the_right_picture(pc, other, monkeypatch, what):
    paths = loved(pc, 3)
    ids, data, binned = [pc.at(p) for p in paths], [Path(p).read_bytes() for p in paths], []
    monkeypatch.setattr(other, "_recycle", lambda p: binned.append(Path(p).read_bytes()) or os.remove(p) or True)
    begun = slowly(monkeypatch, .1)
    worker = threading.Thread(target=lambda: pc.rename(to(pc, paths, "b.jpg", "c.jpg", "d.jpg")))
    worker.start()
    begun.wait()
    if what == "delete":
        other.trash_assets([ids[1]])
        assert binned == [data[1]]
    elif what == "rename":
        other.rename([(ids[1], str(pc.pictures / "ny.jpg"))])
        assert (pc.pictures / "ny.jpg").read_bytes() == data[1]
    elif what == "draw":
        assert [other.thumbnail(i) for i in ids] == data
    else:
        assert [other.original(i) for i in ids] == data
    worker.join()


def test_a_picture_drawn_while_another_window_was_quick_is_drawn_again(pc, other):
    paths = loved(pc, 2)
    a, b = (pc.at(p) for p in paths)
    data, drawn = [Path(p).read_bytes() for p in paths], []

    def draw(path, _size):
        drawn.append(path)
        if len(drawn) == 1:                     # they change places from the moment the path is known until the file is read
            worker = threading.Thread(target=lambda: pc.rename([(a, paths[1]), (b, paths[0])]))
            worker.start()
            worker.join()
        return Path(path).read_bytes()
    other._draw = draw
    assert other.thumbnail(a) == data[0] and drawn == paths


def test_new_names_in_another_program_keep_the_lock(pc, tmp_path):
    """Two real programs. The first is stopped in the middle, and the next one gets the lock and puts the names right."""
    paths = loved(pc, 2)
    before = kept(pc)
    child = subprocess.Popen([sys.executable, "-c", KILLED.replace("os._exit(7)", "print('i gang', flush=True), sys.stdin.read(), os._exit(7)"),
                              str(Path(__file__).parent.parent), str(tmp_path / "library.db"), "1",
                              *("|".join(p) for p in to(pc, paths, "b.jpg", "a.jpg"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline().strip() == b"i gang"
        assert pc.names()[1] and not pc.wait_for_names(.05)
    finally:
        child.communicate()                     # it reads to the end, and is gone
    assert pc.wait_for_names(5) and pc.names()[1]               # nobody is at work, but the names are not right
    assert pc.original(pc.at(paths[0])) == (pc.pictures / "a.jpg").read_bytes() and not journal(pc)
    pc.scan()
    assert kept(pc) == before


def test_a_picture_is_the_same_one_after_new_names(pc):
    paths = loved(pc, 2)
    ids = [pc.at(p) for p in paths]
    pc.rename(to(pc, paths, "b.jpg", "a.jpg"))                  # they swap
    assert [Path(pc.path(i)).name for i in ids] == ["b.jpg", "a.jpg"] and [pc.at(p) for p in paths] == ids[::-1]
    pc.scan(everything=True)
    assert [Path(pc.path(i)).name for i in ids] == ["b.jpg", "a.jpg"] and kept(pc)[100] == ("b.jpg", True, "tekst 0", ["Hytta"])
    album = pc.create_album("Ny", ids)["id"]
    assert [a["assetCount"] for a in pc.albums() if a["id"] == album] == [2]
    new = write(pc.pictures / "c.jpg", jpeg(500, 100), 2e9)
    pc.rename(to(pc, paths[:1], "d.jpg"))
    write(Path(paths[0]), jpeg(501, 100), 2e9)                  # a new file where the first one was: another picture
    pc.scan()
    assert len({*ids, pc.at(paths[0]), pc.at(new)}) == 4 and not pc.asset(pc.at(paths[0]))["isFavorite"]


def test_a_file_with_the_name_of_one_that_is_gone_starts_clean(pc):
    a, b = loved(pc, 2)
    pc.update_assets([ident(a)], isFavorite=False, description="")
    pc.change_labels([ident(a)], [], ["Hytta"])
    pc.db.execute("DELETE FROM album_files WHERE file = ?", (ident(a),))
    os.remove(b)                                                # and nobody has searched since
    pc.rename([(ident(a), b)])
    assert pc.at(b) == ident(a)
    info = pc.asset(ident(a))
    assert (info["width"], info["isFavorite"], info["exifInfo"]["description"] or "", info["tags"]) == (100, False, "", [])
    assert pc.albums()[0]["assetCount"] == 0 and pc.total() == 1
    pc.scan()
    assert not pc.asset(ident(a))["isFavorite"]


def refusing(monkeypatch, *targets):
    """Windows says no to every new name in targets."""
    real = os.rename

    def rename_(a, b):
        if os.path.basename(b) in targets:
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(rename.config, "RENAME_WAITS", ())
    monkeypatch.setattr(rename.os, "rename", rename_)
    return lambda: monkeypatch.setattr(rename.os, "rename", real)


def test_a_file_that_cannot_go_back_keeps_what_is_said_about_it(pc, monkeypatch):
    paths = loved(pc)
    free = refusing(monkeypatch, "4.jpg", "b.jpg")
    before = kept(pc)
    with pytest.raises(rename.Halfway) as e:
        pc.rename(to(pc, paths, "1.jpg", "2.jpg", "3.jpg", "4.jpg"))
    assert "1 fil får det gamle navnet tilbake" in str(e.value) and [os.path.basename(b) for _a, b in e.value.moved] == ["2.jpg"]
    assert kept(pc) == before | {101: ("2.jpg", True, "tekst 1", ["Hytta"])}
    pc.scan()
    assert kept(pc) == before | {101: ("2.jpg", True, "tekst 1", ["Hytta"])} and pc.albums()[0]["assetCount"] == 4
    free()
    pc.scan()
    assert kept(pc) == before and not journal(pc) and pc.albums()[0]["assetCount"] == 4


def test_a_name_taken_by_a_new_file_while_it_was_away(pc, monkeypatch):
    paths = loved(pc, 2)
    noted(pc, "a.xmp")
    free = refusing(monkeypatch, "2.jpg", "a.jpg")
    with pytest.raises(rename.Halfway):
        pc.rename(to(pc, paths, "1.jpg", "2.jpg"))
    free()
    write(Path(paths[0]), jpeg(500, 100), 2e9)                  # somebody saves another picture as a.jpg
    pc.scan()
    pc.scan()
    assert kept(pc)[100] == ("1.jpg", True, "tekst 0", ["Hytta"]) and not journal(pc)
    assert (pc.pictures / "1.xmp").exists() and not (pc.pictures / "a.xmp").exists()


def test_two_that_swap_and_one_of_them_is_in_use_at_the_next_start(pc, tmp_path):
    paths = loved(pc, 3)
    before = kept(pc)
    killed(tmp_path, 3, to(pc, paths, "b.jpg", "a.jpg", "x.jpg"))
    with open(paths[0], "rb"):                                  # the picture that was b, open in another program
        pc.scan()
        there = kept(pc)
        assert {n: v[1:] for n, v in there.items()} == {n: v[1:] for n, v in before.items()}
        assert not list(pc.pictures.glob("*.immicasa"))
    pc.scan()
    assert kept(pc) == before and not journal(pc)


def test_a_file_stuck_between_two_names_gets_its_own_back(pc, monkeypatch):
    paths = loved(pc, 2)
    before = kept(pc)
    free = refusing(monkeypatch, "b.jpg")                       # b steps aside, a cannot take its place, and b cannot return
    with pytest.raises(rename.Halfway) as e:
        pc.rename(to(pc, paths, "b.jpg", "a.jpg"))
    assert sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg.immicasa"] and "får det gamle navnet tilbake" in str(e.value)
    assert kept(pc)[101] == ("b.jpg.immicasa", True, "tekst 1", ["Hytta"])       # never without what is said about it
    pc.scan()                                                   # still in use
    free()
    pc.scan()
    assert kept(pc) == before and sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg"]


def test_a_file_whose_name_was_taken_while_it_waited(pc, monkeypatch):
    paths = loved(pc, 2)
    free = refusing(monkeypatch, "b.jpg")
    with pytest.raises(rename.Halfway):
        pc.rename(to(pc, paths, "b.jpg", "a.jpg"))
    free()
    write(Path(paths[1]), jpeg(500, 100), 2e9)
    pc.scan()
    assert sorted(os.listdir(pc.pictures)) == ["a.jpg", "b (2).jpg", "b.jpg"]
    pc.scan()
    assert kept(pc)[101] == ("b (2).jpg", True, "tekst 1", ["Hytta"]) and not kept(pc)[500][1]


def test_copies_made_at_the_same_time_each_get_a_name(pc):
    paths = [write(pc.pictures / f"a.{end}", jpeg(100 + n, 100)) for n, end in enumerate(("jpg", "jpeg", "jpe"))]
    ready(pc)
    errors, together = [], threading.Barrier(len(paths))

    def save(path):
        together.wait()
        try:
            for n in range(5):
                pc.store_copy(pc.asset(ident(path)), "a (redigert).jpg", path.encode() + bytes([n]), "image/jpeg")
        except Exception as exc:
            errors.append(exc)
        pc.leave()
    threads = [threading.Thread(target=save, args=(p,)) for p in paths]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(list(pc.pictures.glob("a (redigert)*.jpg"))) == 15 and not list(pc.pictures.glob("*.part"))


def test_a_folder_searched_once_is_not_ticked_off_when_names_change_meanwhile(pc, monkeypatch):
    write(pc.pictures / "a.jpg", jpeg())
    pc.set_modes({str(pc.pictures): ONCE})
    real = pc.store

    def store(rows, *a, **k):
        if rows and not pc.names()[0]:
            pc._count_names(pc.db)                              # other files got new names just now
        return real(rows, *a, **k)
    monkeypatch.setattr(pc, "store", store)
    pc.scan()
    assert pc.total() == 1


def test_colours_of_a_disk_that_is_away_can_wait(pc):
    here = write(pc.pictures / "Her" / "a.jpg", jpeg())
    write(pc.pictures / "Her borte" / "b.jpg", jpeg())
    write(pc.pictures / "Borte" / "Dypt" / "c.jpg", jpeg())
    ready(pc)
    os.rename(pc.pictures / "Borte", pc.pictures.with_name("x"))
    away = cut_off(str(pc.pictures / "Borte" / "Dypt" / "c.jpg"))
    assert away == str(pc.pictures / "Borte") and cut_off(here) is None
    assert pc.without_colours(9, away={away})[1] == 2 and pc.without_colours(9)[1] == 3
    assert [i for i, _v in pc.without_colours(9, {ident(here)}, {away})[0]] == [ident(str(pc.pictures / "Her borte" / "b.jpg"))]
    assert cut_off("Q:\\ingen\\slik.jpg").startswith("Q:")


def stuck(pc, monkeypatch, paths):
    """b waits for its name with the ending it only has meanwhile. Call what it returns when it can move again."""
    free = refusing(monkeypatch, "b.jpg")
    with pytest.raises(rename.Halfway):
        pc.rename(to(pc, paths, "b.jpg", "a.jpg"))
    assert "b.jpg.immicasa" in os.listdir(pc.pictures)
    return free


def test_names_for_one_that_waits_never_end_with_what_it_has_meanwhile(pc, monkeypatch):
    paths = loved(pc, 2)
    i = pc.at(paths[1])
    free = stuck(pc, monkeypatch, paths)
    _i, path, taken = pc.listed([i])[0]
    assert rename.plan([(rename.plain(path), taken)], rename.Wish("Tur"))[0][1] == str(pc.pictures / "Tur.jpg")
    assert pc.unstick(path) is False                            # it is known who is to have it
    free()
    before = kept(pc)
    pc.rename([(i, str(pc.pictures / "Tur.jpg"))])              # a new wish while it waits
    assert kept(pc)[101] == ("Tur.jpg", *before[101][1:]) and not journal(pc)


def test_new_names_worked_out_before_others_came_back_are_not_used(pc, monkeypatch):
    paths = loved(pc, 3)
    free = stuck(pc, monkeypatch, paths)
    free()
    before = sorted(os.listdir(pc.pictures))
    with pytest.raises(ValueError, match="Prøv en gang til"):
        pc.rename([(pc.at(paths[2]), paths[1])])                # b was free when the user was asked
    assert before == ["a.jpg", "b.jpg.immicasa", "c.jpg"] and sorted(os.listdir(pc.pictures)) == ["a.jpg", "b.jpg", "c.jpg"]
    assert {n: v[0] for n, v in kept(pc).items()} == {100: "a.jpg", 101: "b.jpg", 102: "c.jpg"}


def test_notes_that_wait_for_a_raw_file_are_not_taken_by_the_picture_beside_it(pc, monkeypatch):
    raw, jpg, other = (write(pc.pictures / n, jpeg(100 + i, 100), 1e9 + i) for i, n in enumerate(("a.CR2", "a.jpg", "1.jpg")))
    noted(pc, "a.xmp", "1.xmp")
    ready(pc)
    free = refusing(monkeypatch, "2.xmp", "a.CR2")              # the raw file gets its new name, and cannot go back
    with pytest.raises(rename.Halfway):
        pc.rename(to(pc, (raw, other, jpg), "1.CR2", "2.jpg", "3.jpg"))
    assert sorted(os.listdir(pc.pictures)) == ["1.CR2", "1.jpg", "1.xmp", "a.jpg", "a.xmp"]     # 1.xmp is about 1.jpg
    pc.rename(to(pc, (jpg,), "4.jpg"))
    assert sorted(os.listdir(pc.pictures)) == ["1.CR2", "1.jpg", "1.xmp", "4.jpg", "a.xmp"]
    free()
    pc.scan()
    assert sorted(os.listdir(pc.pictures)) == ["1.jpg", "1.xmp", "4.jpg", "a.CR2", "a.xmp"] and not journal(pc)


def test_deleting_while_files_get_new_names_takes_the_one_that_was_chosen(pc, monkeypatch):
    paths, binned = loved(pc, 2), []
    ids, real, begun = [pc.at(p) for p in paths], os.rename, threading.Event()

    def slow(a, b):
        begun.set()
        time.sleep(.05)
        real(a, b)
    monkeypatch.setattr(rename.os, "rename", slow)
    monkeypatch.setattr(pc, "_recycle", lambda p: binned.append(Path(p).name) or os.remove(p) or True)
    swap = threading.Thread(target=lambda: (pc.rename(to(pc, paths, "b.jpg", "a.jpg")), pc.leave()))
    swap.start()
    begun.wait()
    pc.trash_assets([ids[0]])                                   # it is called b.jpg by the time it is deleted
    swap.join()
    assert binned == ["b.jpg"] and kept(pc) == {101: ("a.jpg", True, "tekst 1", ["Hytta"])}


def test_a_picture_keeps_its_id_when_the_names_are_put_right(pc, tmp_path):
    paths = loved(pc)
    ids = [pc.at(p) for p in paths]
    killed(tmp_path, 3, to(pc, paths, "b.jpg", "a.jpg", "d.jpg", "e.jpg"))
    assert pc.recover() and [pc.at(p) for p in paths] == ids and [pc.asset(i)["width"] for i in ids] == [100, 101, 102, 103]


def test_undo_that_stops_halfway_can_be_finished(pc, monkeypatch):
    paths = loved(pc, 2)
    before = kept(pc)
    undo = pc.rename(to(pc, paths, "1.jpg", "2.jpg"))
    free = refusing(monkeypatch, "b.jpg", "1.jpg")
    with pytest.raises(rename.Halfway, match="det nye navnet tilbake"):
        pc.rename(undo, back=True)
    free()
    pc.recover()
    assert sorted(os.listdir(pc.pictures)) == ["1.jpg", "2.jpg"] and not journal(pc)
    pc.rename(undo, back=True)
    assert kept(pc) == before


def test_two_alike_in_size_and_time_are_told_apart_when_the_app_was_stopped(pc, tmp_path):
    paths = [write(pc.pictures / f"{n}.jpg", jpeg(100 + i, 100), 1e9) for i, n in enumerate("ab")]
    ready(pc)
    assert os.stat(paths[0]).st_size == os.stat(paths[1]).st_size
    ids = [pc.at(p) for p in paths]
    killed(tmp_path, 2, to(pc, paths, "b.jpg", "a.jpg"))
    pc.scan(everything=True)
    assert [(Path(pc.path(i)).name, pc.asset(i)["width"]) for i in ids] == [("a.jpg", 100), ("b.jpg", 101)]


def test_one_that_waits_does_not_look_like_work_under_way(pc, monkeypatch):
    free = stuck(pc, monkeypatch, loved(pc, 2))
    assert [r["waits"] for r in journal(pc)] == [1] and not pc.names()[1]
    free()


def test_a_waiting_file_in_a_folder_that_got_a_new_name(pc, monkeypatch):
    folder = pc.pictures / "Tur"
    paths = [write(folder / f"{n}.jpg", jpeg(100 + i, 100), 1e9 + i) for i, n in enumerate("ab")]
    ready(pc)
    free = refusing(monkeypatch, "b.jpg")
    with pytest.raises(rename.Halfway):
        pc.rename([(pc.at(paths[0]), paths[1]), (pc.at(paths[1]), paths[0])])
    free()
    os.rename(folder, pc.pictures / "Reise")
    pc.scan()
    pc.scan()
    assert sorted(os.listdir(pc.pictures / "Reise")) == ["a.jpg", "b.jpg"] and pc.total() == 2


def test_a_name_given_back_by_hand_is_a_change(pc, monkeypatch):
    paths = loved(pc, 2)
    before, free = kept(pc), stuck(pc, monkeypatch, loved(pc, 2))
    free()
    os.rename(pc.pictures / "b.jpg.immicasa", paths[1])         # in Explorer
    assert pc.recover() and kept(pc) == before                  # the pictures on the screen must be fetched again


def test_words_written_here_are_searched_also_after_a_new_name(pc):
    a, b = loved(pc, 2)
    pc.update_assets([pc.at(a)], description="Bestemor på hytta")
    found = lambda: [x["id"] for x in pc.search("bestemor")["items"]]
    assert found() == [pc.at(a)]
    i = pc.at(a)
    pc.rename([(i, str(pc.pictures / "z.jpg"))])
    assert found() == [i]
    os.utime(pc.pictures / "z.jpg", (2e9, 2e9))                 # read again
    pc.scan()
    assert found() == [i]
    pc.update_assets([i], description="")
    assert not found() and pc.at(b)


def test_a_copy_that_cannot_be_taken_in_leaves_no_file(pc, monkeypatch):
    path = write(pc.pictures / "a.jpg", jpeg())
    ready(pc)
    info, real = pc.asset(pc.at(path)), pc.store

    def full(*_a, **_k):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(pc, "store", full)
    with pytest.raises(sqlite3.OperationalError):
        pc.store_copy(info, "a (redigert).jpg", b"kopi", "image/jpeg")
    assert os.listdir(pc.pictures) == ["a.jpg"]
    monkeypatch.setattr(pc, "store", real)
    first = pc.store_copy(info, "a (redigert).jpg", jpeg(50, 50), "image/jpeg")
    assert not first[1] and pc.store_copy(info, "a (redigert).jpg", jpeg(50, 50), "image/jpeg") == (first[0], True)


def test_a_library_from_before_ids_were_kept(pc, tmp_path):
    paths = loved(pc, 2)
    before = kept(pc)
    pc.db.executescript("DROP INDEX by_place; ALTER TABLE files DROP COLUMN place; ALTER TABLE files DROP COLUMN colours;")
    pc.db.commit()
    old = Catalog(tmp_path / "library.db", None, None)
    assert kept(old) == before and old.at(paths[0]) == ident(paths[0])
    old.rename([(old.at(paths[0]), paths[1]), (old.at(paths[1]), paths[0])])
    assert old.at(paths[1]) == ident(paths[0])
    old.close()


def test_a_library_from_an_older_version_is_made_ready_all_at_once(pc, tmp_path, monkeypatch):
    loved(pc, 2)
    pc.db.executescript("DROP INDEX by_place; ALTER TABLE files DROP COLUMN place; ALTER TABLE files DROP COLUMN colours; "
                        "UPDATE files SET words = '';")
    columns = lambda: {c["name"] for c in pc.db.execute("PRAGMA table_info(files)")}

    def stopped(*_a):
        raise KeyboardInterrupt
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(Catalog, "_find_words", stopped)
        Catalog(tmp_path / "library.db", None, None)
    assert not columns() & {"place", "colours"}
    pc.db.execute("ALTER TABLE files ADD COLUMN colours INTEGER")       # a version that did not do it at once was stopped here
    found = []

    def begin():
        c = Catalog(tmp_path / "library.db", None, None)
        found.append(len(c.search("tekst")["items"]))
        c.close()
    windows = [threading.Thread(target=begin) for _ in range(4)]
    [w.start() for w in windows]
    [w.join() for w in windows]
    assert found == [2] * 4 and {"place", "colours"} <= columns()


def test_captions_stay_on_their_pictures_on_a_memory_card(pc, tmp_path):
    """There the number of a file changes with its name, so a name and the size and time are all that tells which it is."""
    paths = loved(pc)
    before = kept(pc)
    killed(tmp_path, 2, to(pc, paths, "b.jpg", "a.jpg", "d.jpg", "c.jpg"))
    pc.db.execute("UPDATE moving SET inode = 'x' || n")
    pc.scan()
    assert kept(pc) == before and not journal(pc)


# ---- edits on the file itself
def test_the_first_original_is_kept_through_edits_names_and_folders(pc):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100, tiff()))
    ready(pc)
    i, first = pc.at(path), Path(path).read_bytes()
    pc.update_assets([i], isFavorite=True)
    assert not pc.asset(i)["kept"]
    for size in (90, 80):
        pc.replace(i, jpeg(size, 50, tiff()))
        info = pc.asset(i)
        assert info["kept"] and info["width"] == size and info["isFavorite"]
    kept = list((pc.pictures / config.ORIGINALS).iterdir())
    assert [k.read_bytes() for k in kept] == [first] and not list(pc.pictures.glob("*.part"))
    os.rename(path, pc.pictures / "b.jpg")
    pc.scan()
    assert pc.total() == 1                          # and the search does not find the hidden one
    new = pc.at(str(pc.pictures / "b.jpg"))
    assert pc.asset(new)["kept"]
    moved = pc.pictures.with_name("Bilder") / "Tur"
    moved.mkdir()
    os.rename(pc.pictures / "b.jpg", moved / "b.jpg")
    os.rename(pc.pictures / config.ORIGINALS, moved / config.ORIGINALS)
    pc.scan()
    new = pc.at(str(moved / "b.jpg"))
    pc.bring_back(new)
    assert (moved / "b.jpg").read_bytes() == first and not pc.asset(new)["kept"] and not (moved / config.ORIGINALS).exists()
    with pytest.raises(ValueError):
        pc.bring_back(new)


def test_a_file_changed_by_another_program_gets_a_new_original(pc):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100))
    ready(pc)
    i = pc.at(path)
    pc.replace(i, jpeg(90, 50))
    Path(path).write_bytes(jpeg(70, 50))
    assert not pc.asset(i)["kept"]
    pc.replace(i, jpeg(60, 50))
    pc.bring_back(i)
    assert pc.asset(i)["width"] == 70 and len(list((pc.pictures / config.ORIGINALS).iterdir())) == 1


def test_a_pure_turn_of_a_jpeg_rewrites_only_the_tag(pc):
    """Not a single pixel is redrawn: the Exif orientation tag is set, and the picture keeps all its quality."""
    from core.edits import Edits
    from core.tone import Tone
    from ui import render
    path = write(pc.pictures / "a.jpg", jpeg(200, 100, tiff()))
    ready(pc)
    i = pc.at(path)
    first = Path(path).read_bytes()
    render.save_over(pc, pc.asset(i), Edits(angle=90), Tone(), show=False)
    now = Path(path).read_bytes()
    assert now == exif.turned(first, 6) and exif.orientation(now) == 6
    assert (pc.asset(i)["width"], pc.asset(i)["height"]) == (100, 200)   # upright, and turned
    assert pc.asset(i)["kept"] and [k.read_bytes() for k in (pc.pictures / config.ORIGINALS).iterdir()] == [first]


def test_only_a_pure_turn_goes_without_drawing(pc):
    from core.edits import Edits
    from core.tone import Tone
    from ui import render
    path = write(pc.pictures / "a.jpg", jpeg(200, 100, tiff(turned=6)))
    ready(pc)
    info = pc.asset(pc.at(path))
    t = Tone()
    assert render._turned_over(pc, info, Edits(angle=90), t, ".jpg")       # tag 6 to 3, no drawing
    assert render._turned_over(pc, info, Edits(), t, ".jpg") is None       # no turn at all
    assert render._turned_over(pc, info, Edits(angle=45), t, ".jpg") is None
    assert render._turned_over(pc, info, Edits(angle=90, mirrored=True), t, ".jpg") is None
    assert render._turned_over(pc, info, Edits(angle=90), Tone(brightness=10), ".jpg") is None
    assert render._turned_over(pc, info, Edits(angle=90), t, ".png") is None


def test_a_new_picture_with_an_old_name_does_not_take_the_original(pc):
    """The folder gets a new name, and the camera begins its numbers again in one with the old name."""
    old = pc.pictures / "Import"
    old.mkdir()
    first = Path(write(old / "a.jpg", jpeg(200, 100))).read_bytes()
    ready(pc)
    pc.replace(pc.at(str(old / "a.jpg")), jpeg(90, 50))
    os.rename(old, pc.pictures / "2024")
    old.mkdir()
    second = Path(write(old / "a.jpg", jpeg(300, 100))).read_bytes()
    pc.scan()
    pc.replace(pc.at(str(old / "a.jpg")), jpeg(80, 50))
    for folder, was in (("2024", first), ("Import", second)):
        pc.bring_back(pc.at(str(pc.pictures / folder / "a.jpg")))
        assert (pc.pictures / folder / "a.jpg").read_bytes() == was


def test_the_same_day_every_year(pc):
    when = {"a": "2024:12:26 23:59:00", "b": "2024:12:26 08:00:00", "c": "2019:12:26 12:00:00", "d": "2024:12:27 00:01:00", "e": "2024:11:26 12:00:00"}
    ids = {n: ident(write(pc.pictures / f"{n}.jpg", jpeg(exif=tiff(taken=t)))) for n, t in when.items()}
    ready(pc)
    found = yearly_view(pc, "2026-12-26")
    assert found.title == "26. desember" and [s.title for s in found.sections] == ["26. desember 2024", "26. desember 2019"]
    assert names(found) == [ids["a"], ids["b"], ids["c"]] and names(yearly_view(pc, "2026-12-26", by="oldest")) == [ids["c"], ids["b"], ids["a"]]
    assert [s.title for s in yearly_view(pc, "2025-12-26", ago=True).sections] == ["1 år siden, 26. desember 2024", "6 år siden, 26. desember 2019"]
    assert not yearly_view(pc, "2026-01-01").sections and not yearly_view(pc, "2026-12-26", kind="video").sections


@pytest.mark.parametrize("what", ["edit", "back", "trash"])
def test_a_copy_of_an_edited_file_leaves_the_original_to_the_other(pc, what):
    path, first = write(pc.pictures / "a.jpg", jpeg(200, 100)), jpeg(200, 100)
    ready(pc)
    pc.replace(pc.at(path), jpeg(90, 50))
    shutil.copy2(path, pc.pictures / "c.jpg")
    pc.scan()
    other = pc.at(str(pc.pictures / "c.jpg"))
    {"edit": lambda: pc.replace(other, jpeg(80, 50)), "back": lambda: pc.bring_back(other), "trash": lambda: pc.trash_assets([other])}[what]()
    if what == "edit":
        pc.trash_assets([other])                    # not the same file any more, but the same original
    assert pc.asset(pc.at(path))["kept"]
    pc.bring_back(pc.at(path))
    assert Path(path).read_bytes() == first and not (pc.pictures / config.ORIGINALS).exists()


def test_a_stop_right_after_saving_leaves_the_way_back(pc, monkeypatch):
    path, first = write(pc.pictures / "a.jpg", jpeg(200, 100)), jpeg(200, 100)
    ready(pc)
    monkeypatch.setattr(pc, "_file_changed", lambda *_a: (_ for _ in ()).throw(sqlite3.OperationalError("full")))
    pc.replace(pc.at(path), jpeg(90, 50))           # it is saved, so it does not say that it failed
    monkeypatch.undo()
    pc.scan()
    assert pc.asset(pc.at(path))["width"] == 90
    pc.replace(pc.at(path), jpeg(80, 50))
    pc.bring_back(pc.at(path))
    assert Path(path).read_bytes() == first


def test_an_original_that_cannot_be_read_leaves_the_edited_one(pc, monkeypatch):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100))
    ready(pc)
    pc.replace(pc.at(path), edited := jpeg(90, 50))
    monkeypatch.setattr(shutil, "copy2", lambda *_a: (_ for _ in ()).throw(PermissionError("in use")))
    with pytest.raises(PermissionError):
        pc.bring_back(pc.at(path))
    assert Path(path).read_bytes() == edited and pc.asset(pc.at(path))["kept"]


def test_a_read_only_file_is_left_alone(pc):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100))
    ready(pc)
    os.chmod(path, 0o444)
    try:
        with pytest.raises(ValueError, match="skrivebeskyttet"):
            pc.replace(pc.at(path), jpeg(90, 50))
    finally:
        os.chmod(path, 0o666)
    assert os.listdir(pc.pictures) == ["a.jpg"]


@pytest.mark.parametrize("what", ["library", "file"])
def test_nothing_is_lost_when_saving_on_the_file_fails(pc, monkeypatch, what):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100))
    ready(pc)
    i, before = pc.at(path), Path(path).read_bytes()

    def broken(*_a, **_k):
        raise sqlite3.OperationalError("full") if what == "library" else PermissionError("in use")
    monkeypatch.setattr(*(pc, "write") if what == "library" else (os, "replace"), broken)
    with pytest.raises((sqlite3.OperationalError, PermissionError)):
        pc.replace(i, jpeg(90, 50))
    assert Path(path).read_bytes() == before and os.listdir(pc.pictures) == ["a.jpg"]


def test_the_original_goes_with_the_edited_picture_to_the_bin(pc):
    path = write(pc.pictures / "a.jpg", jpeg(200, 100))
    ready(pc)
    pc.replace(pc.at(path), jpeg(90, 50))
    pc.trash_assets([pc.at(path)])
    assert len(pc.binned) == 2 and not os.listdir(pc.pictures)


def test_an_original_that_cannot_be_put_back_leaves_everything(pc):
    path = write(pc.pictures / "låst.jpg", jpeg(200, 100))
    ready(pc)
    i = pc.at(path)
    pc.replace(i, jpeg(90, 50))
    with pytest.raises(ValueError):
        pc.bring_back(i)
    assert pc.asset(i)["kept"] and pc.asset(i)["width"] == 90


def test_keywords_and_captions_follow_an_edited_file(tmp_path):
    from core import exif
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
           b'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"><dc:subject>'
           b'<rdf:Bag><rdf:li>Hytta</rdf:li></rdf:Bag></dc:subject></rdf:Description></rdf:RDF></x:xmpmeta>')
    source = jpeg(200, 100, tiff(turned=6), xmp, ["Tur"])
    path = tmp_path / "a.jpg"
    path.write_bytes(exif.carry(source, jpeg(90, 50), 90, 50))
    f = metadata.read(path)
    assert set(f.tags) == {"Hytta", "Tur"} and f.taken and (f.width, f.height) == (90, 50)
    assert b'tiff:Orientation="1"' in path.read_bytes() and exif.orientation(path.read_bytes()) == 1
