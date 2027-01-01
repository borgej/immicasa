"""Flatbed scanners through Windows' WIA: listing, settings and errors, with a fake PowerShell."""

import base64
import subprocess
import threading
from pathlib import Path

import pytest

from core import flatbed
from core.language import tr


def test_the_scanners_windows_knows_are_listed(monkeypatch):
    seen = {}

    def fake(mode, extra=None, stop=None, timeout=None):
        seen["mode"] = mode
        return 0, "DEVICE\t{6BDD1FC6-810F-11D0-BEC7-08002BE2092F}\\0001\tEpson Perfection V370 Photo\nDONE\n"

    monkeypatch.setattr(flatbed, "_call", fake)
    assert flatbed.available() == [flatbed.Device("{6BDD1FC6-810F-11D0-BEC7-08002BE2092F}\\0001",
                                                  "Epson Perfection V370 Photo")]
    assert seen["mode"] == "list"


def test_no_scanner_is_an_empty_list(monkeypatch):
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (0, "DONE\n"))
    assert flatbed.available() == []


def test_a_picture_off_the_glass_keeps_the_chosen_settings(monkeypatch, tmp_path):
    seen = {}

    def fake(mode, extra=None, stop=None, timeout=None):
        seen.update(extra)
        target = Path(extra["IMMICHASA_WIA_TARGET"])
        target.write_bytes(b"png")
        return 0, "OK\n"

    monkeypatch.setattr(flatbed, "_call", fake)
    target = tmp_path / "ark.png"
    out = flatbed.acquire(flatbed.Device("dev-1", "Epson"), 600, "gray", target)
    assert out == target and target.read_bytes() == b"png"
    assert seen["IMMICHASA_WIA_DEVICE"] == "dev-1"
    assert seen["IMMICHASA_WIA_DPI"] == "600"
    assert seen["IMMICHASA_WIA_COLOUR"] == str(flatbed.COLOURS["gray"])
    assert seen["IMMICHASA_WIA_TARGET"] == str(target.resolve())


def test_a_colour_mode_or_resolution_the_scanner_refuses_is_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tBADDPI\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 600, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Skanneren godtok ikke oppløsningen. Prøv en annen.")
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tNOTFOUND\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Fant ikke skanneren. Kontroller at den er slått på og tilkoblet.")
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tBADCOLOUR\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Skanneren godtok ikke fargemodusen. Prøv en annen.")
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tNOITEM\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Fant ingen skanneflate på skanneren.")
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tNoe gikk galt\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Kunne ikke skanne: {why}", why="Noe gikk galt")
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ingen feillinje\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Kunne ikke skanne.")


def test_a_scan_without_a_file_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (0, "OK\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png")
    assert str(exc.value) == tr("Skanneren ga ingen fil.")


def test_a_stopped_scan_is_cancelled(monkeypatch, tmp_path):
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (0, "OK\n"))
    with pytest.raises(flatbed.Cancelled):
        flatbed.acquire("dev-1", 300, "color", tmp_path / "ark.png", stop=stop)


def test_a_listing_that_fails_is_explained(monkeypatch):
    monkeypatch.setattr(flatbed, "_call", lambda *a, **k: (1, "ERR\tWIA-tjenesten svarer ikke\n"))
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed.available()
    assert "WIA-tjenesten svarer ikke" in str(exc.value)


class FakeProc:
    """A PowerShell process that takes longer than allowed, or is killed while it runs."""

    def __init__(self, on_timeout=None):
        self.returncode = 0
        self.killed = False
        self.calls = 0
        self.on_timeout = on_timeout

    def communicate(self, timeout=None):
        self.calls += 1
        if self.calls == 1:
            if self.on_timeout:
                self.on_timeout()
            raise subprocess.TimeoutExpired("powershell", timeout)
        return "", None

    def kill(self):
        self.killed = True
        self.returncode = -9


def test_a_scan_that_never_answers_gives_up(monkeypatch):
    proc = FakeProc()
    monkeypatch.setattr(flatbed.subprocess, "Popen", lambda *a, **k: proc)
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed._call("list", timeout=1e-6)
    assert proc.killed and str(exc.value) == tr("Skanneren svarte ikke i tide.")


def test_a_running_scan_is_killed_when_it_is_stopped(monkeypatch):
    stop = threading.Event()
    proc = FakeProc(on_timeout=stop.set)
    monkeypatch.setattr(flatbed.subprocess, "Popen", lambda *a, **k: proc)
    with pytest.raises(flatbed.Cancelled):
        flatbed._call("scan", stop=stop, timeout=10)
    assert proc.killed


def test_a_powershell_that_cannot_start_is_explained(monkeypatch):
    def broken(*_a, **_k):
        raise OSError("ikke tilgjengelig")
    monkeypatch.setattr(flatbed.subprocess, "Popen", broken)
    with pytest.raises(flatbed.ScannerError) as exc:
        flatbed._call("list")
    assert "ikke tilgjengelig" in str(exc.value)


def test_the_script_is_encoded_and_the_settings_go_in_the_environment(monkeypatch):
    seen = {}

    class Done(FakeProc):
        def communicate(self, timeout=None):
            return "DONE\n", None

    def fake_popen(args, **kw):
        seen["args"], seen["env"], seen["flags"] = args, kw["env"], kw.get("creationflags")
        return Done()

    monkeypatch.setattr(flatbed.subprocess, "Popen", fake_popen)
    assert flatbed._call("list", {"IMMICHASA_WIA_DPI": "300"}, timeout=5) == (0, "DONE\n")
    args = seen["args"]
    assert "-NoProfile" in args and "-STA" in args and "-EncodedCommand" in args
    script = base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16-le")
    assert "WIA.DeviceManager" in script and "$ProgressPreference" in script
    assert seen["env"]["IMMICHASA_WIA_MODE"] == "list" and seen["env"]["IMMICHASA_WIA_DPI"] == "300"
    assert seen["flags"] & 0x08000000


def test_an_unknown_colour_falls_back_to_colour(monkeypatch, tmp_path):
    seen = {}

    def fake(mode, extra=None, stop=None, timeout=None):
        seen.update(extra)
        Path(extra["IMMICHASA_WIA_TARGET"]).write_bytes(b"x")
        return 0, "OK\n"

    monkeypatch.setattr(flatbed, "_call", fake)
    flatbed.acquire("dev-1", 300, "sepia", tmp_path / "ark.png")
    assert seen["IMMICHASA_WIA_COLOUR"] == str(flatbed.COLOURS["color"])
