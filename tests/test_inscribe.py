"""Captions and labels written in the files. What is not about them has to be the same, byte for byte."""
import struct
from pathlib import Path

import pytest

from core import inscribe, metadata
from core.exif import carry
from test_local import jpeg, tiff

LABELS = ["Ferie/Italia", "Bestemor Åse", "A & B <c>"]
CAPTION = "På stranden, «klokka 5» & sånt"
OLD = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
       b'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
       b'xmlns:lr="http://ns.adobe.com/lightroom/1.0/" crs:Exposure="+0.5"><dc:subject><rdf:Bag><rdf:li>Gammel</rdf:li></rdf:Bag></dc:subject>'
       b'<lr:hierarchicalSubject><rdf:Bag><rdf:li>Dyr|Gammel</rdf:li></rdf:Bag></lr:hierarchicalSubject>'
       b'<dc:creator><rdf:Seq><rdf:li>Meg</rdf:li></rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>')


def facts(data: bytes, tmp_path, ending=".jpg"):
    path = tmp_path / f"x{ending}"
    path.write_bytes(data)
    return metadata.read(path)


@pytest.mark.parametrize("parts", [{}, {"exif": tiff()}, {"exif": tiff(), "xmp": OLD, "iptc": ["Gammel", "Æsj"]}, {"iptc": ["Gammel"]}])
def test_words_in_a_jpeg(tmp_path, parts):
    data = jpeg(noise=b"picture\xff\xd9 and a film after it", **parts)
    before, made = facts(data, tmp_path), inscribe.words(data, LABELS, CAPTION)
    f = facts(made, tmp_path)
    assert set(f.tags) == set(LABELS) and f.caption == CAPTION
    for name in ("width", "height", "taken", "make", "model", "aperture", "exposure", "iso", "focal", "lat", "lon"):
        assert getattr(f, name) == getattr(before, name), name
    assert made[made.index(b"\xff\xda"):] == data[data.index(b"\xff\xda"):]
    if "xmp" in parts:
        assert b'crs:Exposure="+0.5"' in made and b"Meg" in made and b"Ferie|Italia" in made and b"Gammel" not in made
    assert inscribe.words(made, LABELS, CAPTION) == made            # nothing grows when it is done again
    gone = facts(inscribe.words(made, [], ""), tmp_path)
    assert not gone.tags and not gone.caption and gone.taken == before.taken
    only = facts(inscribe.words(made, None, "Kort"), tmp_path)
    assert set(only.tags) == set(LABELS) and only.caption == "Kort"


def test_words_in_a_png(tmp_path):
    chunk = inscribe._chunk
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 40, 30, 8, 2, 0, 0, 0)) + chunk(b"eXIf", tiff()) + chunk(b"IDAT", b"x")
            + chunk(b"IEND", b""))
    made = inscribe.words(data, LABELS, CAPTION)
    f = facts(made, tmp_path, ".png")
    assert set(f.tags) == set(LABELS) and f.caption == CAPTION and (f.width, f.height) == (40, 30) and f.make == "Google"
    assert inscribe.words(made, LABELS, CAPTION) == made and made.endswith(data[data.index(b"IDAT") - 4:])


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("behind", [False, True])
def test_a_second_picture_in_the_file_is_still_found(order, behind):
    """As from phones with HDR: a block says where it lies, counted from itself."""
    main, second = jpeg(xmp=OLD, noise=b"main\xff\xd9"), b"\xff\xd8second\xff\xd9"
    part = lambda m, b: b"\xff" + bytes([m]) + struct.pack(">H", len(b) + 2) + b

    def block(length, offset):
        table = struct.pack(order + "III", 0, length, 0) + b"\0" * 4 + struct.pack(order + "III", 0, len(second), offset) + b"\0" * 4
        return part(0xE2, b"MPF\0" + (b"II*\0" if order == "<" else b"MM\0*") + struct.pack(order + "IH", 8, 1)
                    + struct.pack(order + "HHII", 0xB002, 7, 32, 26) + b"\0" * 4 + table)
    at = main.index(b"\xff\xc0") if behind else 2
    whole = main[:at] + block(0, 0) + main[at:]
    whole = main[:at] + block(len(whole), len(whole) - at - 8) + main[at:] + second

    def look(data):
        base = data.index(b"MPF\0") + 4
        length, = struct.unpack_from(order + "I", data, base + 26 + 4)
        offset, = struct.unpack_from(order + "I", data, base + 26 + 16 + 8)
        return data[length:], data[base + offset:]
    assert look(whole) == (second, second)
    assert look(inscribe.words(whole, LABELS, CAPTION)) == (second, second)


def test_what_cannot_be_written_is_refused():
    for data in (b"RIFF", b"\xff\xd8\xff\xe0", jpeg(xmp=b"<x:xmpmeta oops</x:xmpmeta>"), jpeg(exif=b"XX")):
        with pytest.raises(inscribe.Unfit):
            inscribe.words(data, ["a"], "b")
    with pytest.raises(inscribe.Unfit):
        inscribe.words(jpeg(), None, "x" * 70000)


def test_the_words_follow_an_edited_picture():
    data = inscribe.words(jpeg(exif=tiff()), LABELS, CAPTION)
    assert b"Ferie/Italia" in carry(data, jpeg(10, 10), 10, 10)


# ---- from the library
from test_local import pc, ready, write  # noqa: E402,F401


def said(pc, i):  # noqa: F811
    info = pc.asset(i)
    return info["exifInfo"]["description"], {t["value"] for t in info["tags"]}


def write_all(pc):  # noqa: F811
    for i in pc.unwritten():
        pc.write_words(i)


def test_nothing_is_written_unless_asked_for(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", jpeg()))
    ready(pc)
    i, before = pc.at(str(path)), path.read_bytes()
    pc.update_assets([i], description=CAPTION)
    pc.change_labels([i], LABELS, [])
    assert not pc.unwritten() and path.read_bytes() == before and pc.only_here() == [i]


def test_words_go_into_the_file_and_stay_when_the_library_is_made_anew(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", jpeg(exif=tiff(), iptc=["Gammel"]), when=1700000000))
    ready(pc)
    pc.in_files, i = True, pc.at(str(path))
    pc.update_assets([i], description=CAPTION, isFavorite=True)
    pc.change_labels([i], LABELS, ["Gammel"])
    write_all(pc)
    assert not pc.unwritten() and not pc.only_here() and said(pc, i) == (CAPTION, set(LABELS)) and pc.asset(i)["isFavorite"]
    f = metadata.read(path)
    assert f.caption == CAPTION and set(f.tags) == set(LABELS) and int(path.stat().st_mtime) == 1700000000
    assert [p.name for p in pc.pictures.iterdir()] == ["a.jpg"]
    pc.change_labels([i], [], LABELS)
    pc.update_assets([i], description="")
    write_all(pc)
    f = metadata.read(path)
    assert said(pc, i) == ("", set()) and not f.caption and not f.tags


def test_words_follow_the_original_back(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", jpeg(200, 100)))
    ready(pc)
    pc.in_files, i = True, pc.at(str(path))
    pc.replace(i, jpeg(90, 50))
    pc.update_assets([i], description=CAPTION)
    pc.change_labels([i], LABELS, [])
    write_all(pc)
    assert pc.asset(i)["kept"]
    pc.bring_back(i)
    assert pc.asset(i)["width"] == 200 and said(pc, i) == (CAPTION, set(LABELS)) and pc.unwritten() == [i]
    write_all(pc)
    assert metadata.read(path).caption == CAPTION


def test_other_types_get_a_file_beside_them(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.webp", b"RIFF    WEBP"))
    ready(pc)
    pc.in_files, i, before = True, pc.at(str(path)), path.read_bytes()
    pc.change_labels([i], LABELS, [])
    write_all(pc)
    pc.update_assets([i], description=CAPTION)
    write_all(pc)
    f, notes = metadata.Facts(), (pc.pictures / "a.webp.xmp").read_bytes()
    metadata._xmp(notes, f)
    assert set(f.tags) == set(LABELS) and f.caption == CAPTION and path.read_bytes() == before and said(pc, i) == (CAPTION, set(LABELS))


def test_what_is_said_while_the_file_is_written_is_not_lost(pc, monkeypatch):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", jpeg()))
    ready(pc)
    pc.in_files, i, real = True, pc.at(str(path)), pc._swap
    pc.update_assets([i], description="Først")
    monkeypatch.setattr(pc, "_swap", lambda *a: (real(*a), pc.update_assets([i], description="Etterpå")))
    pc.write_words(i)
    monkeypatch.undo()
    assert said(pc, i)[0] == "Etterpå" and pc.unwritten() == [i]
    write_all(pc)
    assert metadata.read(path).caption == "Etterpå" and not pc.unwritten()


def test_a_damaged_file_is_left_alone_and_not_tried_again(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", b"\xff\xd8\xff\xe0 rubbish"))
    ready(pc)
    pc.in_files, i, before = True, pc.at(str(path)), path.read_bytes()
    pc.update_assets([i], description=CAPTION)
    with pytest.raises(ValueError, match="ikke endret"):
        pc.write_words(i)
    assert path.read_bytes() == before and not pc.unwritten() and said(pc, i)[0] == CAPTION


def test_an_edited_picture_that_was_drawn_before_the_words_came(pc):  # noqa: F811
    path = Path(write(pc.pictures / "a.jpg", jpeg(200, 100)))
    ready(pc)
    pc.in_files, i, drawn = True, pc.at(str(path)), jpeg(90, 50)
    pc.update_assets([i], description=CAPTION)
    pc.change_labels([i], LABELS, [])
    write_all(pc)
    pc.replace(i, drawn)
    assert pc.asset(i)["width"] == 90 and said(pc, i) == (CAPTION, set(LABELS)) and pc.unwritten() == [i]


# ---- when the library does not know the file as it is now
def here(pc, name, data):  # noqa: F811
    path = Path(write(pc.pictures / name, data))
    ready(pc)
    pc.in_files = True
    return path, pc.at(str(path))


def test_labels_from_another_program_stay(pc):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(iptc=["Old"]))
    path.write_bytes(inscribe.words(path.read_bytes(), ["Old", "Annet/Program"], None))
    pc.change_labels([i], ["Mine"], [])
    write_all(pc)
    assert set(metadata.read(path).tags) == {"Old", "Annet/Program", "Mine"} == said(pc, i)[1]


def test_labels_in_a_file_that_was_not_read_stay(pc):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(iptc=["Old"]))
    stat = path.stat()
    pc.store([pc.describe(str(path), stat.st_size, stat.st_mtime, here=False)])
    assert not said(pc, i)[1]
    pc.change_labels([i], ["Mine"], [])
    write_all(pc)
    assert set(metadata.read(path).tags) == {"Old", "Mine"}


def test_words_are_not_put_in_another_picture_with_the_same_name(pc):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(exif=tiff()))
    pc.update_assets([i], description="Om A")
    pc.change_labels([i], ["A"], [])
    other = jpeg(100, 50, exif=tiff(taken="2020:01:01 01:01:01"), iptc=["B"])
    path.write_bytes(other)
    write_all(pc)
    assert path.read_bytes() == other


def test_an_old_description_does_not_take_the_place_of_a_new_one(pc):  # noqa: F811
    import threading
    path, i = here(pc, "a.jpg", jpeg(iptc=["Old"]))
    stat = path.stat()
    row = pc.describe(str(path), stat.st_size, stat.st_mtime)
    pc.change_labels([i], ["Mine"], [])
    write_all(pc)
    pc.store([row], cancel=threading.Event())
    assert said(pc, i)[1] == {"Old", "Mine"}


@pytest.mark.parametrize("on", [False, True])
def test_an_edit_keeps_what_another_program_has_said(pc, on):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(200, 100, iptc=["Old"]))
    pc.in_files = on
    path.write_bytes(inscribe.words(path.read_bytes(), ["Old", "Annet"], "Utenfra"))
    pc.replace(i, inscribe.words(jpeg(90, 50), ["Old", "Annet"], "Utenfra"))
    assert said(pc, i) == ("Utenfra", {"Old", "Annet"}) and not pc.only_here()


def test_what_another_program_saves_meanwhile_is_not_lost(pc, monkeypatch):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg())
    pc.change_labels([i], ["Mine"], [])
    theirs, real = jpeg(999, 10), pc._beside
    monkeypatch.setattr(pc, "_beside", lambda tmp, *a: (path.write_bytes(theirs), real(tmp, *a))[1])
    pc.write_words(i)
    assert path.read_bytes() == theirs and pc.unwritten() == [i] and len(list(pc.pictures.iterdir())) == 1
    monkeypatch.undo()
    write_all(pc)
    assert metadata.read(path).tags == ["Mine"] and metadata.read(path).width == 999


# ---- notes beside the file
def test_what_is_in_the_notes_already_stays(pc):  # noqa: F811
    notes = pc.pictures / "a.xmp"
    notes.write_bytes(inscribe.packet(None, ["Bryllup", "Kari"], "Fra Lightroom"))
    _path, i = here(pc, "a.cr2", b"II*\0" + b"x" * 50)
    pc.change_labels([i], ["Ny"], ["Kari"])
    write_all(pc)
    assert metadata.notes(notes.read_bytes()) == (["Bryllup", "Ny"], "Fra Lightroom")
    assert sorted(p.name for p in pc.pictures.iterdir()) == ["a.cr2", "a.xmp"]


def test_notes_about_another_picture_are_left_alone(pc):  # noqa: F811
    notes = pc.pictures / "a.xmp"
    notes.write_bytes(inscribe.packet(None, ["Bilde"], "Om bildet"))
    before = notes.read_bytes()
    write(pc.pictures / "a.jpg", jpeg())
    _path, i = here(pc, "a.mov", b"\0\0\0\x08moov")
    pc.change_labels([i], ["Film"], [])
    write_all(pc)
    assert notes.read_bytes() == before and metadata.notes((pc.pictures / "a.mov.xmp").read_bytes())[0] == ["Film"]


# ---- odd contents
def windows(data: bytes) -> bytes:
    return inscribe._put(data, inscribe.KEYWORDS, 1, "Gammel;Annet".encode("utf-16-le") + b"\0\0", True)


def test_signs_that_mean_something_in_other_fields(tmp_path):
    made = inscribe.words(jpeg(exif=windows(tiff()), xmp=OLD, iptc=["x"]), ["Oslo; Norge", "A|B", "Ferie/Italia"], None)
    assert set(facts(made, tmp_path).tags) == {"Oslo; Norge", "A|B", "Ferie/Italia"}


def block(kind: int, body: bytes) -> bytes:
    return b"8BIM" + struct.pack(">H", kind) + b"\0\0" + struct.pack(">I", len(body)) + body + b"\0" * (len(body) % 2)


def with_photoshop(*pieces: bytes) -> bytes:
    data = jpeg()
    return data[:2] + b"".join(b"\xff\xed" + struct.pack(">H", len(p) + 16) + inscribe.PHOTOSHOP + p for p in pieces) + data[2:]


def photoshop_of(data: bytes) -> bytes:
    at, out = 2, b""
    while data[at + 1] != 0xDA:
        size, = struct.unpack_from(">H", data, at + 2)
        if data[at + 1] == 0xED:
            out += data[at + 18:at + 2 + size]
        at += 2 + size
    return out


def test_photoshop_data_over_several_parts(tmp_path):
    iptc = b"\x1c\x02\x78\x00\x06Gammel" + b"\x1c\x02\xca\x00\x04\xff\xd8\xe5\x00" + b"\x1c\x02\x50\x00\x03\xc5se"
    big = block(0x0425, b"d" * 16) + block(0x0BB7, b"\x80" * 102400) + block(0x0404, iptc) + block(0x03ED, b"slutt")
    data = with_photoshop(big[:65000], big[65000:])
    made = inscribe.words(data, LABELS, CAPTION)
    out = photoshop_of(made)
    assert block(0x0BB7, b"\x80" * 102400) in out and block(0x03ED, b"slutt") in out and b"\xff\xd8\xe5\x00" in out
    assert "Åse".encode() in out and b"Gammel" not in out
    assert facts(made, tmp_path).caption == CAPTION and set(facts(made, tmp_path).tags) == set(LABELS)
    assert inscribe.words(made, LABELS, CAPTION) == made


def test_captions_in_other_languages_stay():
    made = inscribe.packet(inscribe.packet(None, None, "x").replace(b"</rdf:Alt>", b'<rdf:li xml:lang="en">English</rdf:li></rdf:Alt>'), None, "Ny")
    assert b"English" in made and b"Ny" in made


def test_what_is_damaged_is_said_to_be():
    with pytest.raises(inscribe.Unfit):
        inscribe.words(with_photoshop(b"8BIM\x04\x04\0\0\0\0\xff\xff\x1c"), ["a"], "b")
    made = inscribe.words(jpeg(exif=tiff()), ["a\uffffb"], "Hei \ud83d der\uffff")
    assert inscribe.words(made, ["c"], None)


def test_the_date_the_file_was_made_and_its_colours_stay(pc):  # noqa: F811
    import os
    path, i = here(pc, "a.jpg", jpeg())
    old = path.stat().st_birthtime_ns
    with pc.write() as db:
        db.execute("UPDATE files SET colours = 5")
    pc.change_labels([i], ["Mine"], [])
    write_all(pc)
    assert abs(os.stat(path).st_birthtime_ns - old) < 1000 and metadata.read(path).tags == ["Mine"]
    assert pc.db.execute("SELECT colours FROM files").fetchone()[0] == 5


def test_a_missing_file_waits_in_silence(pc):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg())
    pc.change_labels([i], ["Mine"], [])
    path.unlink()
    pc.write_words(i)
    assert pc.unwritten() == [i]


def test_a_file_that_was_moved_gets_its_words(pc):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(exif=tiff()))
    pc.change_labels([i], ["Mine"], [])
    new = pc.pictures / "Mappe" / "b.jpg"
    new.parent.mkdir()
    path.rename(new)
    pc.scan()
    write_all(pc)
    assert metadata.read(new).tags == ["Mine"]


def test_only_what_was_just_said_is_written(pc):  # noqa: F811
    _path, i = here(pc, "a.cr2", b"II*\0" + b"x" * 50)
    notes = pc.pictures / "a.cr2.xmp"
    pc.update_assets([i], description="Fra ImmiCasa")
    pc.change_labels([i], ["L1", "L2"], [])
    write_all(pc)
    assert metadata.notes(notes.read_bytes()) == (["L1", "L2"], "Fra ImmiCasa")
    notes.write_bytes(inscribe.packet(notes.read_bytes(), ["L1", "LR"], "Rettet i Lightroom"))
    pc.change_labels([i], ["Ny"], [])
    write_all(pc)
    assert metadata.notes(notes.read_bytes()) == (["L1", "LR", "Ny"], "Rettet i Lightroom")


@pytest.mark.parametrize("include", [False, True])
def test_what_was_said_before_is_only_written_if_the_user_wants_it(pc, include):  # noqa: F811
    path, i = here(pc, "a.jpg", jpeg(exif=tiff()))
    pc.in_files = False
    pc.change_labels([i], ["Privat"], [])
    pc.update_assets([i], description="Privat tekst")
    pc.in_files = True
    if include:
        pc.write_later(pc.only_here())
    path.rename(pc.pictures / "b.jpg")
    pc.scan()
    i = pc.at(str(pc.pictures / "b.jpg"))
    pc.change_labels([i], ["Ny"], [])
    write_all(pc)
    f = metadata.read(pc.pictures / "b.jpg")
    assert set(f.tags) == ({"Ny", "Privat"} if include else {"Ny"}) and f.caption == ("Privat tekst" if include else "")
    assert said(pc, i) == ("Privat tekst", {"Ny", "Privat"})


def test_labels_nobody_could_read_are_not_thrown_away():
    odd = OLD.replace(b"<rdf:Bag><rdf:li>Gammel</rdf:li></rdf:Bag></dc:subject>", b"En</dc:subject>")
    assert odd != OLD
    with pytest.raises(inscribe.Unfit):
        inscribe.packet(odd, ["a"], None)
    assert b"En" in inscribe.packet(odd, None, "tekst")
