"""Export (server -> folder) and import (folder -> server). Qt-free."""

from __future__ import annotations

import contextlib
import hashlib
import mimetypes
import os
import re
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from typing import BinaryIO

from core import config
from core.language import many, tr
from core.api import ImmichError, NoAnswer
from core.labels import sidecar
from core.problems import explain

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)       # fromtimestamp() fails before 1970 on Windows
Progress = Callable[..., None]         # done (a file may be half done), total, file name — and bytes per second when they are known


class Speed:
    """Bytes per second, measured on the reports along the way: 0.0 until there are two to compare,
    and again at the start of a new file, where the count starts over."""

    def __init__(self):
        self._last: tuple[float, str, int] | None = None

    def __call__(self, name: str, done: int) -> float:
        now, last = time.monotonic(), self._last
        self._last = (now, name, done)
        if last is None or last[1] != name or done <= last[2] or now <= last[0]:
            return 0.0
        return (done - last[2]) / (now - last[0])


def safe_name(name: str) -> str:
    """A file name from the server, stripped of anything that could leave the folder."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ") or tr("bilde")
    return "_" + name if re.match(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name) else name


def free_path(folder: Path, name: str) -> Path:
    path, n = folder / name, 2
    while path.exists():
        path = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return path


def export(client, ids: list[str], folder: Path, progress: Progress, cancel: Event, make=None, notes: list[str] | None = None) -> tuple[int, list[str]]:
    """make(info) gives the new file and its ending, or None when the file itself is to be copied. A few are made ahead.
    notes: gets what there is to say about those that were not tried."""
    done, errors, silent = 0, [], 0
    pool, ahead = ThreadPoolExecutor(config.BATCH_WORKERS) if make else None, deque()
    speed = Speed()
    if make:
        make.stopped = cancel.is_set

    def prepared(asset_id: str):
        if cancel.is_set():
            return None
        info = client.asset(asset_id)
        try:
            return info, make(info)
        except InterruptedError:
            return None
        except Exception as exc:                # told with the name of the file
            return info, exc
    try:
        for n, asset_id in enumerate(ids):
            if cancel.is_set():
                break
            while pool and len(ahead) < min(config.BATCH_WORKERS + 1, len(ids) - n):
                ahead.append(pool.submit(prepared, ids[n + len(ahead)]))
            got, why, answer = _one(client, asset_id, folder, lambda name, n=n: progress(n, len(ids), name), cancel,
                                    ahead.popleft() if pool else None,
                                    lambda name, d, t, n=n: progress(n + (d / t if t else 0.0), len(ids), name, speed(name, d)),
                                    lambda name, n=n: progress(n + 1, len(ids), name))
            done += got
            errors += why
            silent = 0 if answer else silent + 1
            if silent >= config.BATCH_GIVE_UP and (rest := len(ids) - n - 1):      # each of the others would have waited as long
                if notes is not None:
                    notes.append(many(rest, "1 fil ble ikke prøvd, for serveren svarer ikke.", "{n} filer ble ikke prøvd, for serveren svarer ikke."))
                break
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
    return done, errors


def _one(client, asset_id: str, folder: Path, tell, cancel: Event, made, bytes_got=None, done=None) -> tuple[bool, list[str], bool]:
    """Whether it is there, what went wrong, and whether the server answered."""
    name = asset_id
    try:
        info, new = made.result() or (None, None) if made else (client.asset(asset_id), None)
        if info is None:                    # stopped
            return False, [], True
        name = safe_name(info["originalFileName"])
        tell(name)
        if isinstance(new, Exception):
            raise new
        if new:
            name = Path(name).stem + new[1]
        elif info.get("isEdited"):            # Immich renders edited pictures to a new file
            name = Path(name).stem + (client.edited_suffix(asset_id) or Path(name).suffix)
        path = free_path(folder, name)
        tmp = path.with_name(path.name + ".part")
        try:
            written = tmp.write_bytes(new[0]) if new else client.download(
                asset_id, tmp, cancel, (lambda d, t: bytes_got(name, d, t)) if bytes_got else None)
            if written:
                os.replace(tmp, path)
                with contextlib.suppress(OSError, ValueError, OverflowError):   # Windows refuses some very old dates
                    taken = datetime.fromisoformat(info["fileCreatedAt"].replace("Z", "+00:00")).timestamp()
                    os.utime(path, (taken, taken))
                if done:
                    done(name)
                return True, [], True
        finally:
            tmp.unlink(missing_ok=True)
    except Exception as exc:                # one bad file must not stop the rest
        return False, [f"{name}: {explain(exc)}"], not isinstance(exc, NoAnswer)
    return False, [], True                  # stopped on the way


def find_media(paths: list[str], extensions: set[str]) -> list[Path]:
    found: list[Path] = []
    for p in map(Path, paths):
        files = (Path(r) / f for r, _d, names in os.walk(p) for f in names) if p.is_dir() else [p]
        found += [f for f in files if f.suffix.lower() in extensions]
    return sorted(set(found))


class NotInAlbum(ValueError):
    """The picture is safe in Immich, but the album, or a label, did not take it."""

    def __init__(self, ident: str, why: str, what: str = tr("men ikke i albumet")):
        super().__init__(tr("ligger i Immich, {what}: {why}", what=what, why=why))
        self.ident = ident


class Stoppable:
    """An open file that can be cut off, so that closing the app need not wait for a long video.
    got(here, whole) tells how much has been read while it is read, so one big file can move the bar too."""

    def __init__(self, fh, cancel: Event, got=None, whole: int = 0):
        self._fh, self._cancel, self._got, self._whole = fh, cancel, got, whole
        self._here, self._nxt = 0, whole // 64 or 1 << 20

    def read(self, size: int = -1) -> bytes:
        if self._cancel.is_set():
            raise OSError(tr("avbrutt"))
        data = self._fh.read(size)
        if self._got and data and self._whole:
            self._here += len(data)
            if self._here >= self._nxt or self._here >= self._whole:
                self._got(self._here, self._whole)
                self._nxt = self._here + (self._whole // 64 or 1 << 20)
        return data

    def __getattr__(self, name):
        return getattr(self._fh, name)


def send(client, path: Path, album_id: str | None = None, cancel: Event | None = None,
         extra: tuple | None = None, fh: BinaryIO | None = None, got=None) -> tuple[str, str]:
    """Upload one file, which is only read. extra: its labels, caption, place and time, for a sidecar.
    fh: the file, if it is open already; it is closed here. got(here, whole) while it is sent, for the bar.
    Returns "new", "known" or "trashed", and the picture's id in Immich."""
    with fh or path.open("rb") as fh:
        sha = hashlib.file_digest(fh, "sha1").hexdigest()
        fh.seek(0)
        stamp = (EPOCH + timedelta(seconds=os.fstat(fh.fileno()).st_mtime)).isoformat()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        whole = 0
        if got:
            try:
                whole = os.fstat(fh.fileno()).st_size
            except (AttributeError, OSError, ValueError):   # not a file on disk: no size to count against
                got = None
        asset = client.upload_asset(path.name, Stoppable(fh, cancel or Event(), got, whole), mime, stamp, sha,
                                    sidecar(*extra) if extra else None)
    known = asset["status"] == "duplicate"
    there = client.asset(asset["id"]) if known else {}
    if there.get("isTrashed"):
        return "trashed", asset["id"]
    if known and extra and extra[0]:            # Immich throws the sidecar away when it has the picture
        try:
            client.change_labels([asset["id"]], extra[0], [])
        except ImmichError as exc:
            raise NotInAlbum(asset["id"], explain(exc), tr("men uten etikettene")) from None
    if known and extra and extra[2:] and extra[2] and (there.get("exifInfo") or {}).get("latitude") is None:
        try:                                    # one that is given in Immich already is not changed from here
            client.put_places({asset["id"]: extra[2]})
        except ImmichError as exc:
            raise NotInAlbum(asset["id"], explain(exc), tr("men uten stedet")) from None
    if album_id:
        try:
            refused = [r for r in client.add_to_album(album_id, [asset["id"]])
                       if not r["success"] and r.get("error") != "duplicate"]
        except ImmichError as exc:
            raise NotInAlbum(asset["id"], explain(exc)) from None
        if refused:
            raise NotInAlbum(asset["id"], tr("serveren sa nei"))
    return "known" if known else "new", asset["id"]
