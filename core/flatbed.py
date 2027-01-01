"""Flatbed scanners on Windows: list them and pull a picture off the glass through WIA.

Windows has its own scanner interface, WIA, which comes with the driver of nearly every flatbed. Python cannot talk
to COM without a library the app does not carry, so the work is done by a small PowerShell script, started in the
background. The scan is saved as a lossless PNG in a temporary folder and handed back as a file path.
"""

from __future__ import annotations

import base64
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from core import config
from core.language import tr

POLL = 0.1                       # how often a running scan looks for a cancel or a timeout


class ScannerError(RuntimeError):
    """Something went wrong with the scanner; the text is for the user."""


class Cancelled(ScannerError):
    """The user stopped the scan."""


@dataclass(frozen=True)
class Device:
    id: str
    name: str


COLOURS = {"color": 3, "gray": 2, "bw": 0}       # WIA_IPA_DATATYPE: WIA_DATA_COLOR, GRAYSCALE, THRESHOLD

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$mode = $env:IMMICHASA_WIA_MODE

function Say([string]$line) { [Console]::Out.WriteLine($line) }
function Get-Prop($props, [int]$id) {
    foreach ($p in $props) {
        try { if ([int]$p.PropertyID -eq $id) { return $p } } catch {}
    }
    return $null
}
function Set-Prop($props, [int]$id, $value) {
    $p = Get-Prop $props $id
    if ($null -eq $p) { return $false }
    try { $p.Value = $value; return $true } catch { return $false }
}
function Prop-Value($props, [int]$id, $fallback) {
    $p = Get-Prop $props $id
    if ($null -eq $p) { return $fallback }
    try { return $p.Value } catch { return $fallback }
}

try {
    $dm = New-Object -ComObject WIA.DeviceManager
    if ($mode -eq 'list') {
        foreach ($info in $dm.DeviceInfos) {
            try {
                $type = 0
                try { $type = [int]$info.Type } catch {}
                if ($type -ne 1) { continue }
                $name = $info.DeviceID
                foreach ($p in $info.Properties) {
                    try { if ($p.Name -eq 'Name') { $name = [string]$p.Value } } catch {}
                }
                Say ("DEVICE`t" + $info.DeviceID + "`t" + $name)
            } catch {}
        }
        Say "DONE"
        exit 0
    }
    if ($mode -eq 'scan') {
        $want = $env:IMMICHASA_WIA_DEVICE
        $target = $env:IMMICHASA_WIA_TARGET
        $dpi = [int]$env:IMMICHASA_WIA_DPI
        $data = [int]$env:IMMICHASA_WIA_COLOUR
        $info = $null
        foreach ($d in $dm.DeviceInfos) {
            try { if ($d.DeviceID -eq $want) { $info = $d } } catch {}
        }
        if ($null -eq $info) { Say "ERR`tNOTFOUND"; exit 1 }
        $device = $info.Connect()
        $item = $null
        foreach ($it in $device.Items) { $item = $it; break }
        if ($null -eq $item) { Say "ERR`tNOITEM"; exit 1 }

        # flatbed, when the scanner has one and lets us choose it
        try {
            $caps = Prop-Value $device.Properties 3086 0
            if (([int]$caps -band 2) -ne 0) { [void](Set-Prop $device.Properties 3088 2) }
        } catch {}

        $oldX = Prop-Value $item.Properties 6147 200
        $oldW = Prop-Value $item.Properties 6151 $null
        $oldH = Prop-Value $item.Properties 6152 $null
        if ($null -eq $oldX -or [int]$oldX -le 0) { $oldX = 200 }

        if (-not (Set-Prop $item.Properties 6147 $dpi)) { Say "ERR`tBADDPI"; exit 1 }
        if (-not (Set-Prop $item.Properties 6148 $dpi)) { Say "ERR`tBADDPI"; exit 1 }
        if (-not (Set-Prop $item.Properties 4103 $data)) { Say "ERR`tBADCOLOUR"; exit 1 }
        if ($data -eq 0) { [void](Set-Prop $item.Properties 6159 128) }   # threshold for black and white

        $w = $null; $h = $null
        $bedW = Prop-Value $device.Properties 3074 $null      # thousandths of an inch
        $bedH = Prop-Value $device.Properties 3075 $null
        if ($null -ne $bedW -and $null -ne $bedH -and [double]$bedW -gt 0 -and [double]$bedH -gt 0) {
            $w = [int][math]::Round([double]$bedW * $dpi / 1000.0)
            $h = [int][math]::Round([double]$bedH * $dpi / 1000.0)
        } elseif ($null -ne $oldW -and $null -ne $oldH) {
            $w = [int][math]::Round([double]$oldW * $dpi / [double]$oldX)
            $h = [int][math]::Round([double]$oldH * $dpi / [double]$oldX)
        }
        if ($null -ne $w -and $w -gt 0 -and $h -gt 0) {
            [void](Set-Prop $item.Properties 6149 0)
            [void](Set-Prop $item.Properties 6150 0)
            [void](Set-Prop $item.Properties 6151 $w)
            [void](Set-Prop $item.Properties 6152 $h)
        }

        $png = '{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}'
        $image = $item.Transfer($png)
        if ([string]$image.FormatID -ne $png) {
            $ip = New-Object -ComObject WIA.ImageProcess
            $ip.Filters.Add($ip.FilterInfos.Item('Convert').FilterID)
            $ip.Filters.Item(1).Properties.Item('FormatID').Value = $png
            $image = $ip.Apply($image)
        }
        $image.SaveFile($target)
        Say "OK"
        exit 0
    }
    Say "ERR`tBADMODE"
    exit 1
} catch {
    Say ("ERR`t" + $_.Exception.Message)
    exit 1
}
"""


def _call(mode: str, extra: dict[str, str] | None = None,
          stop: threading.Event | None = None, timeout: float | None = None) -> tuple[int, str]:
    """Run the PowerShell script and return (exit code, output). Kept apart so tests can replace it."""
    if stop is not None and stop.is_set():
        raise Cancelled(tr("Skanningen ble avbrutt."))
    encoded = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")
    exe = "powershell.exe"
    args = [exe, "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
    env = os.environ | {"IMMICHASA_WIA_MODE": mode} | (extra or {})
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=env, text=True, encoding="utf-8-sig", errors="replace", creationflags=flags)
    except OSError as exc:
        raise ScannerError(tr("Kunne ikke starte PowerShell, som snakker med skanneren: {why}", why=exc)) from exc
    end = time.monotonic() + timeout if timeout else None
    while True:
        try:
            out, _ = proc.communicate(timeout=POLL)
            return proc.returncode, out or ""
        except subprocess.TimeoutExpired:
            if stop is not None and stop.is_set():
                proc.kill()
                proc.communicate()
                raise Cancelled(tr("Skanningen ble avbrutt."))
            if end is not None and time.monotonic() > end:
                proc.kill()
                proc.communicate()
                raise ScannerError(tr("Skanneren svarte ikke i tide."))


def _failure(out: str) -> str:
    """What went wrong, from the script's error line, as a sentence for the user."""
    for line in out.splitlines():
        if line.startswith("ERR\t"):
            why = line.split("\t", 1)[1].strip()
            if why == "NOTFOUND":
                return tr("Fant ikke skanneren. Kontroller at den er slått på og tilkoblet.")
            if why == "NOITEM":
                return tr("Fant ingen skanneflate på skanneren.")
            if why == "BADDPI":
                return tr("Skanneren godtok ikke oppløsningen. Prøv en annen.")
            if why == "BADCOLOUR":
                return tr("Skanneren godtok ikke fargemodusen. Prøv en annen.")
            if why:
                return tr("Kunne ikke skanne: {why}", why=why)
    return tr("Kunne ikke skanne.")


def _devices(out: str) -> list[Device]:
    found = []
    for line in out.splitlines():
        parts = line.rstrip("\r").split("\t", 2)
        if len(parts) == 3 and parts[0] == "DEVICE" and parts[1]:
            found.append(Device(parts[1], parts[2].strip() or parts[1]))
    return found


def available(stop: threading.Event | None = None, timeout: float | None = None) -> list[Device]:
    """The scanners WIA knows of. Empty when Windows knows of none."""
    code, out = _call("list", stop=stop, timeout=timeout or config.SCAN_LIST_S)
    devices = _devices(out)
    if code != 0 and not devices and "DONE" not in out:
        raise ScannerError(_failure(out))
    return devices


def acquire(device: Device | str, dpi: int, colour: str, target: Path,
            stop: threading.Event | None = None, timeout: float | None = None) -> Path:
    """Scan one sheet on the glass into `target` (a PNG file). The scan is never changed afterwards."""
    if colour not in COLOURS:
        colour = config.SCAN_COLOUR_USUAL
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    extra = {"IMMICHASA_WIA_DEVICE": device.id if isinstance(device, Device) else str(device),
             "IMMICHASA_WIA_TARGET": str(target.resolve()),
             "IMMICHASA_WIA_DPI": str(int(dpi)),
             "IMMICHASA_WIA_COLOUR": str(COLOURS[colour])}
    code, out = _call("scan", extra, stop=stop, timeout=timeout or config.SCAN_TIMEOUT_S)
    if stop is not None and stop.is_set():
        raise Cancelled(tr("Skanningen ble avbrutt."))
    if code != 0 or not any(line.strip() == "OK" for line in out.splitlines()):
        raise ScannerError(_failure(out))
    if not target.exists() or target.stat().st_size == 0:
        raise ScannerError(tr("Skanneren ga ingen fil."))
    return target
