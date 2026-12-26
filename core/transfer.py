"""Export (server -> folder) and import (folder -> server). Qt-free."""

from __future__ import annotations

import contextlib
import hashlib
import mimetypes
import os
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from typing import BinaryIO

from core.language import tr
from core.api import ImmichError
from core.labels import sidecar
from core.problems import explain

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)       # fromtimestamp() fails before 1970 on Windows
Progress = Callable[[int, int, str], None]      # done, total, file name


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


def export(client, ids: list[str], folder: Path, progress: Progress, cancel: Event) -> tuple[int, list[str]]:
    done, errors = 0, []
    for n, asset_id in enumerate(ids):
        if cancel.is_set():
            break
        name = asset_id
        try:
            info = client.asset(asset_id)
            name = safe_name(info["originalFileName"])
            progress(n, len(ids), name)
            if info.get("isEdited"):            # Immich renders edited pictures to a new file
                name = Path(name).stem + (client.edited_suffix(asset_id) or Path(name).suffix)
            path = free_path(folder, name)
            tmp = path.with_name(path.name + ".part")
            try:
                if client.download(asset_id, tmp, cancel):
                    os.replace(tmp, path)
                    with contextlib.suppress(OSError, ValueError, OverflowError):   # Windows refuses some very old dates
                        taken = datetime.fromisoformat(info["fileCreatedAt"].replace("Z", "+00:00")).timestamp()
                        os.utime(path, (taken, taken))
                    done += 1
            finally:
                tmp.unlink(missing_ok=True)
        except Exception as exc:                # one bad file must not stop the rest
            errors.append(f"{name}: {explain(exc)}")
    return done, errors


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
    """An open file that can be cut off, so that closing the app need not wait for a long video."""

    def __init__(self, fh, cancel: Event):
        self._fh, self._cancel = fh, cancel

    def read(self, size: int = -1) -> bytes:
        if self._cancel.is_set():
            raise OSError(tr("avbrutt"))
        return self._fh.read(size)

    def __getattr__(self, name):
        return getattr(self._fh, name)


def send(client, path: Path, album_id: str | None = None, cancel: Event | None = None,
         extra: tuple | None = None, fh: BinaryIO | None = None) -> tuple[str, str]:
    """Upload one file, which is only read. extra: its labels, caption and place, for a sidecar.
    fh: the file, if it is open already; it is closed here. Returns "new", "known" or "trashed", and the picture's id in Immich."""
    with fh or path.open("rb") as fh:
        sha = hashlib.file_digest(fh, "sha1").hexdigest()
        fh.seek(0)
        stamp = (EPOCH + timedelta(seconds=os.fstat(fh.fileno()).st_mtime)).isoformat()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        asset = client.upload_asset(path.name, Stoppable(fh, cancel or Event()), mime, stamp, sha, sidecar(*extra) if extra else None)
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
