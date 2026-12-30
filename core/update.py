"""Newer versions of the app, from its releases on GitHub. Qt-free.

GitHub is told the version of the app and nothing else. The file is only put in place when it is exactly the one GitHub says it is."""

from __future__ import annotations

import contextlib
import ctypes
from ctypes import wintypes
import hashlib
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable

import httpx

from core import config, opener
from core.language import tr
from core.problems import explain
from version import __version__

AGENT = {"User-Agent": f"ImmiCasa/{__version__}", "Accept": "application/vnd.github+json"}

ALREADY_EXISTS = 183
_KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
_KERNEL.CreateMutexW.restype = wintypes.HANDLE
_KERNEL.CreateMutexW.argtypes = wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR
_KERNEL.CloseHandle.argtypes = (wintypes.HANDLE,)
_running: tuple[int, bool] | None = None        # the sign that this window runs, and whether another did already


@dataclass(frozen=True)
class Release:
    version: str
    page: str
    file: str = ""                              # empty when there is nothing that can be put in place by the app
    weight: int = 0
    sha: str = ""


def _number(version: str) -> tuple[int, ...]:
    """The numbers only: "0.58.1-qol" is (0, 58, 1), so a test build can be compared with a release."""
    return tuple(map(int, re.findall(r"\d+", version)[:3]))


def newer(ask=httpx.get) -> Release | None:
    """The latest release, if it is newer than this one."""
    r = ask(config.RELEASES, headers=AGENT, timeout=config.UPDATE_WAIT, follow_redirects=True)
    if r.status_code == 404:                    # none yet
        return None
    r.raise_for_status()
    said = r.json()
    version = str(said["tag_name"]).removeprefix("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or _number(version) <= _number(__version__):
        return None
    page = f"{config.SOURCE}/releases/tag/v{version}"           # put together here, and not taken from the answer
    for a in said.get("assets") or []:
        sha = str(a.get("digest") or "").removeprefix("sha256:")
        if a.get("name") == config.PROGRAM and re.fullmatch(r"[0-9a-f]{64}", sha):
            return Release(version, page, f"{config.SOURCE}/releases/download/v{version}/{config.PROGRAM}", int(a["size"]), sha)
    return Release(version, page)


def program() -> Path | None:
    """The file that can be replaced. None when the app runs from its source, or is the copy that opens pictures."""
    return Path(sys.executable) if opener.packed() else None


def _sum(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def fetch(release: Release, told: Callable[[float], None], cancel: Event) -> Path | None:
    """The new version beside this one, checked. None if it was cancelled."""
    here = program()
    ready = here.with_name(f"ImmiCasa.new-{release.version}.exe")
    if ready.exists() and _sum(ready) == release.sha:           # it could not be put in place the last time
        return ready
    part = here.with_name(f"ImmiCasa.new-{os.getpid()}.part")
    sha, got = hashlib.sha256(), 0
    try:
        with part.open("wb") as fh, httpx.stream("GET", release.file, headers={"User-Agent": AGENT["User-Agent"]},
                                                 timeout=config.UPDATE_WAIT, follow_redirects=True) as r:
            r.raise_for_status()
            for piece in r.iter_bytes(1 << 18):
                if cancel.is_set():
                    return None
                got += len(piece)
                if got > release.weight:
                    break
                sha.update(piece)
                fh.write(piece)
                told(got / release.weight)
        if got != release.weight or sha.hexdigest() != release.sha:
            raise ValueError(tr("Filen som ble lastet ned, er ikke den GitHub oppgir. Den er slettet, og appen er som før."))
        os.replace(part, ready)
        return ready
    finally:
        part.unlink(missing_ok=True)


def reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPError):
        return tr("Får ikke kontakt med GitHub.")
    if isinstance(exc, PermissionError):
        return tr("Appen har ikke lov til å skrive i mappen den ligger i.")
    return explain(exc)


def take_part() -> None:
    """Tells other windows of the same program that this one runs. Windows forgets it when the program ends."""
    global _running
    if here := program():
        name = "ImmiCasa-" + hashlib.sha256(str(here).casefold().encode()).hexdigest()[:24]
        _running = _KERNEL.CreateMutexW(None, False, name), ctypes.get_last_error() == ALREADY_EXISTS


def _alone() -> bool:
    """Whether no other window runs from the same file."""
    global _running
    if _running:
        _KERNEL.CloseHandle(_running[0])
    take_part()
    return not _running[1]


def put_in_place(ready: Path) -> bool:
    """The last thing the app does. A program reads parts of itself from its file as long as it runs, so the file can only be
    replaced when it is done, and no other window uses it."""
    here = program()
    if not _alone():
        return False
    old = here.with_name(f"ImmiCasa.old-{int(time.time())}.exe")
    _rename(here, old)
    try:
        _rename(ready, here)
    except OSError:
        _rename(old, here)
        return False
    return True


def _rename(path: Path, to: Path) -> None:
    for left in reversed(range(config.UPDATE_TRIES)):           # something may be looking at a file that has just come
        try:
            path.rename(to)
            return
        except OSError:
            if not left:
                raise
            time.sleep(config.UPDATE_PAUSE)


def tidy() -> None:
    """The versions that were replaced. One that still runs is left for the next time."""
    if here := program():
        for old in here.parent.glob("ImmiCasa.old-*.exe"):
            with contextlib.suppress(OSError):
                old.unlink()
        for left in here.parent.glob("ImmiCasa.new-*"):         # the app was stopped in the middle, unless another window is at it now
            with contextlib.suppress(OSError):
                if time.time() - left.stat().st_mtime > config.UPDATE_LEFT:
                    left.unlink()


def start_again() -> None:
    """The new program must unpack itself, and not use what this one has unpacked."""
    subprocess.Popen([str(program())], env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True)
