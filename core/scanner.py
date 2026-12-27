"""Goes through the chosen folders and keeps the catalog up to date. Files are only read. Qt-free."""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from core import config, rename
from core.catalog import IN_CLOUD, NEVER, Catalog

HIDDEN, SYSTEM, LINK = 0x2, 0x4, 0x400   # file attributes in Windows
CLOUD_TAG = 0x9000001A                          # OneDrive marks its own folders as links; those are fine


class _Stop:
    """Cancelled, or files have got new names meanwhile: then what has been seen so far is no longer true."""

    def __init__(self, catalog: Catalog, cancel: threading.Event):
        self._catalog, self._cancel, self._names = catalog, cancel, catalog.names()[0]
        self.outdated = False

    def is_set(self) -> bool:
        names, moving = self._catalog.names()
        self.outdated = self.outdated or moving or names != self._names
        return self.outdated or self._cancel.is_set()


def passed_over(name: str, info: os.stat_result) -> bool:
    """What Windows and other programs keep for themselves, and links: they may lead round in circles."""
    flags = info.st_file_attributes
    return bool(name.startswith(("$", ".")) or flags & SYSTEM
                or flags & LINK and info.st_reparse_tag & 0xFFFF0FFF != CLOUD_TAG
                or flags & 0x10 and flags & HIDDEN)


def covers(catalog: Catalog, folder: str) -> bool:
    """Whether a search comes to this folder, so that pictures there are in the library."""
    modes = catalog.modes()
    if catalog.mode_of(folder, modes) == NEVER:
        return False
    tops = {os.path.normcase(p).rstrip("\\") for p, mode in modes.items() if mode != NEVER}
    while os.path.normcase(folder).rstrip("\\") not in tops:
        try:
            if passed_over(os.path.basename(folder), os.lstat(folder)):
                return False
        except OSError:
            return False
        folder = os.path.dirname(folder)
    return True


def scan(catalog: Catalog, found: Callable[[int, int, str], None], cancel: threading.Event, everything: bool = False) -> int:
    """found(pictures seen, changes stored, folder) is called now and then. Returns the number of changes."""
    changed = 0
    if everything:
        catalog.look_again()
    while True:
        while not catalog.wait_for_names(config.SCAN_TELL_S):
            found(0, changed, "")
            if cancel.is_set():
                return changed
        changed += catalog.recover()
        stop = _Stop(catalog, cancel)
        changed += _scan(catalog, found, stop, everything)
        if cancel.is_set() or not stop.outdated:
            return changed


def _scan(catalog: Catalog, found: Callable[[int, int, str], None], cancel: _Stop, everything: bool) -> int:
    modes = catalog.modes()
    seen = changed = 0
    told = 0.0
    waiting: list = []
    gone: list[str] = []                        # removed at the very end, when it is clear what only moved

    def store() -> None:
        nonlocal changed, waiting
        rows = [row for w in waiting if (row := w.result())]
        waiting = []
        if rows and catalog.store(rows, cancel=cancel):
            changed += len(rows)

    def tell(folder: str, now: bool = False) -> None:
        nonlocal told
        if now or time.monotonic() - told > config.SCAN_TELL_S:
            told = time.monotonic()
            found(seen, changed, folder)

    with ThreadPoolExecutor(config.SCAN_WORKERS, thread_name_prefix="scan") as pool:
        for top in catalog.to_search(everything):
            if not os.path.isdir(top):          # the disk is not connected: what we know about it stays
                continue
            visited: set[str] = set()
            unread: list[str] = []
            missing: list[str] = []
            left = deque([top])
            while left and not cancel.is_set():
                folder = left.popleft()
                visited.add(os.path.normcase(folder))
                try:
                    entries = list(os.scandir(folder))
                except OSError:                 # no access: not the same as empty
                    unread.append(folder)
                    continue
                wanted = catalog.mode_of(folder, modes) != NEVER
                files, there = {}, set()
                stuck = [e.path for e in entries if rename.plain(e.path) != e.path] if wanted else ()
                if sum(map(catalog.unstick, stuck)):    # look again, now that they have their names
                    left.appendleft(folder)
                    continue
                for e in entries:
                    there.add(os.path.normcase(e.path))
                    try:
                        e.name.encode()         # Windows allows names that are not text; they cannot be stored
                        info = e.stat(follow_symlinks=False)
                    except (OSError, UnicodeEncodeError):
                        continue
                    flags = info.st_file_attributes
                    if passed_over(e.name, info):
                        continue
                    if flags & 0x10:
                        left.append(e.path)
                    elif wanted and os.path.splitext(e.name)[1].lower() in config.PICKED and info.st_size:
                        files[e.path] = info.st_size, info.st_mtime, not flags & IN_CLOUD
                if not wanted:
                    continue
                known = catalog.known(folder)
                seen += len(files)
                for path, (size, mtime, here) in files.items():
                    old = known.get(path)       # a file that was in the cloud or in use is read when it can be
                    if old is None or old[:2] != (size, mtime) or (here and not old[2]):
                        waiting.append(pool.submit(_describe, catalog, path, size, mtime, here))
                        if len(waiting) >= config.SCAN_BATCH:
                            store()
                            tell(folder)
                        if cancel.is_set():
                            break
                missing += [p for p in known if os.path.normcase(p) not in there]
                tell(folder)
            if cancel.is_set():
                break
            store()
            if cancel.is_set():                 # what was read last has not been stored
                break
            for folder in catalog.folders_known():      # folders that were deleted or moved
                here = os.path.normcase(folder)
                if _in(here, top) and here not in visited and not any(_in(here, u) for u in unread):
                    missing += catalog.known(folder)
            if os.path.isdir(top):              # still connected
                gone += missing
                if not unread:
                    catalog.searched(top)
        for w in waiting:
            w.cancel()
    if not cancel.is_set() and catalog.finish(gone, cancel):
        changed += len(gone)
    tell("", now=True)
    return changed


def _describe(catalog: Catalog, *what):
    try:
        return catalog.describe(*what)
    except Exception:                           # one odd file must not hide all the others
        return None


def within(path: str, top: str) -> bool:
    return _in(os.path.normcase(path), top)


def _in(path: str, top: str) -> bool:
    top = os.path.normcase(top).rstrip("\\")
    return path == top or path.startswith(top + "\\")
