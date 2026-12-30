"""Background work: one-off calls, and the thumbnail pipeline."""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage, QPixmap

from core import config
from ui import prefs
from ui.render import in_file, unpacked


class Tasks(QObject):
    """run(fn, done, failed): fn on a worker thread, the callbacks on the GUI thread.
    quiet: nobody is waiting for it, or it shows how far it has come in its own way."""
    busy = Signal(bool)                         # someone is waiting
    _finished = Signal(object, object, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.pool.setExpiryTimeout(-1)          # each thread keeps its connection to the library on the PC
        self._finished.connect(self._deliver)
        self._awaited = 0

    def run(self, fn, done=None, failed=None, quiet: bool = False) -> None:
        if not quiet:
            self._awaited += 1
            if self._awaited == 1:
                self.busy.emit(True)

        def work():
            try:
                cb, value = done, fn()
            except Exception as exc:        # reported to the user by `failed`
                cb, value = failed, exc
            try:
                self._finished.emit(cb, value, quiet)
            except RuntimeError:            # the window closed meanwhile
                pass
        self.pool.start(work)       # not QRunnable.create: its wrappers corrupt later Qt objects

    @Slot(object, object, bool)
    def _deliver(self, cb, value, quiet):
        try:
            if cb:
                cb(value)                       # may well start the next job
        finally:
            if not quiet:
                self._awaited -= 1
                if not self._awaited:
                    self.busy.emit(False)


class Thumbnails(QObject):
    """Memory cache -> disk cache -> server. Only what is on screen is fetched:
    each repaint replaces the queue, so fast scrolling never builds a backlog."""
    ready = Signal(str)
    _loaded = Signal(str, QImage, int)
    cleared = Signal(int)                       # how many percent of them that are gone from the disk

    def __init__(self, cache_dir: Path, parent=None):
        super().__init__(parent)
        self._dir = cache_dir
        self._client = None
        self._memory: OrderedDict[str, QPixmap] = OrderedDict()
        self._queue: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._extra: OrderedDict[str, tuple[str, str]] = OrderedDict()      # tray and faces, after the grid
        self._busy: set[str] = set()
        self._failed: dict[str, float] = {}                                 # key -> when to try again
        self._cond = threading.Condition()
        self._stop = False
        self.clearing = False                   # all of them are being taken off the disk
        self._faces_age = 0                     # goes up each time they are forgotten
        self._secret: set[str] = set()          # pictures that must not be stored on the disk
        self._old: set[str] = set()             # faces that are shown until the new ones have come
        self._loaded.connect(self._store)
        self._threads = [threading.Thread(target=self._work, daemon=True) for _ in range(config.THUMB_WORKERS)]
        for t in self._threads:
            t.start()

    def set_client(self, client) -> None:
        with self._cond:
            self._client = client
            self._queue.clear()
            self._extra.clear()
            self._failed.clear()
        self._memory.clear()

    def get(self, key: str) -> QPixmap | None:
        pm = self._memory.get(key)
        if pm is not None:
            self._memory.move_to_end(key)
        return pm

    def want(self, items: list[tuple[str, str, str]], replace: bool = True) -> None:
        """items: (cache key, kind 'asset'|'person', id). replace=False adds to a second, slower queue."""
        now = time.monotonic()
        for key, *_ in reversed(items):         # those that are here already must not make room for the new ones
            self.get(key)
        with self._cond:
            queue = self._queue if replace else self._extra
            if replace:
                queue.clear()
            for key, kind, ident in items:
                if (key not in self._memory or key in self._old) and key not in self._busy and self._failed.get(key, 0) <= now:
                    queue[key] = (kind, ident)
            self._cond.notify_all()

    def redraw(self) -> None:
        """The display gamma changed. Whoever shows pictures asks for them again."""
        self._memory.clear()

    def forget_faces(self) -> None:
        """Someone got another name, or is known from more pictures. The old ones are shown until the new ones are here."""
        self._old |= {k for k in self._memory if k.startswith("person-")}
        with self._cond:
            self._faces_age += 1
            for key in [k for k in self._failed if k.startswith("person-")]:
                del self._failed[key]

    def renew_face(self, ident: str) -> None:
        """The person is to be shown with another picture. The old one stays until it is here."""
        key = "person-" + ident
        with contextlib.suppress(OSError):
            (self._dir / key[:2] / key).unlink(missing_ok=True)
        with self._cond:
            self._failed.pop(key, None)
        self._old.add(key)
        self.want([(key, "person", ident)], replace=False)

    def forget(self, ids: list[str]) -> None:
        """Pictures nobody is to find here any more, nor as they were before they were changed. What is in memory goes at once,
        for one of the files may be on its way in; the files themselves go on another thread (`forget_files`)."""
        self._secret |= set(ids)                # before the files go: one may be on its way in
        wanted = set(ids)
        for key in [k for k in self._memory if k.rpartition("-")[0] in wanted]:
            del self._memory[key]

    def forget_files(self, ids: list[str]) -> None:
        """The files of what `forget` has let go of, on another thread. Each folder once, however many there are."""
        wanted = set(ids)
        for start in {i[:2] for i in wanted}:
            with contextlib.suppress(OSError):
                for name in os.listdir(self._dir / start):
                    if name.partition(".")[0].rpartition("-")[0] in wanted:
                        with contextlib.suppress(OSError):
                            os.unlink(self._dir / start / name)

    def tidy(self) -> None:
        """Now and then, on another thread: those of pictures as they were before they were changed, files that were never finished,
        and the oldest ones when there are far too many. What is missed is only fetched again."""
        mark = self._dir / "swept"
        with contextlib.suppress(OSError):
            if time.time() - mark.stat().st_mtime < config.THUMBS_SWEEP_DAYS * 86400:
                return
        newest: dict[str, tuple[float, int, str]] = {}
        old: list[str] = []
        for folder in [f for f in self._dir.iterdir() if f.is_dir()] if self._dir.exists() else []:
            if self._stop:
                return
            with contextlib.suppress(OSError), os.scandir(folder) as found:
                for f in found:
                    if not f.is_file():
                        continue
                    s = f.stat()
                    if f.name.endswith(".tmp"):
                        if time.time() - s.st_mtime > 86400:
                            old.append(f.path)
                        continue
                    ident, dash, _version = f.name.rpartition("-")
                    if not dash or f.name.startswith("person-"):    # a face has no version
                        ident = f.name
                    now, was = (s.st_mtime, s.st_size, f.path), newest.get(ident)
                    if was:
                        old.append(min(now, was)[2])
                    newest[ident] = max(now, was) if was else now
            time.sleep(0.002)                   # the window goes first
        room = sum(size for _t, size, _p in newest.values()) - config.THUMBS_DISK
        for _t, size, path in sorted(newest.values()) if room > 0 else ():
            if room <= 0:
                break
            old.append(path)
            room -= size
        for path in old:
            with contextlib.suppress(OSError):
                os.unlink(path)
        with contextlib.suppress(OSError):
            self._dir.mkdir(parents=True, exist_ok=True)
            mark.write_bytes(b"")

    @property
    def stopped(self) -> bool:
        return self._stop

    def clear(self) -> int:
        """Takes all of them off the disk, on another thread, and says how many that could not be. Those in memory are still shown."""
        if self.clearing:
            return 0
        self.clearing, left = True, 0
        try:
            folders = [f for f in self._dir.iterdir() if len(f.name) == 2 and f.is_dir()] if self._dir.exists() else []
            for n, folder in enumerate(folders):
                with contextlib.suppress(OSError):
                    for name in os.listdir(folder):
                        if self._stop:
                            return 0
                        if not name.startswith(folder.name):        # not one of ours
                            continue
                        try:
                            os.unlink(folder / name)
                        except FileNotFoundError:
                            pass
                        except OSError:
                            left += not name.endswith(".tmp")       # one that is on its way in
                self._tell_cleared(min(99, (n + 1) * 100 // len(folders)))
                time.sleep(0.002)               # the window goes first
        finally:
            self.clearing = False
            self._tell_cleared(100)
        return left

    def _tell_cleared(self, percent: int) -> None:
        with contextlib.suppress(RuntimeError):         # the window closed meanwhile
            self.cleared.emit(percent)

    def forget_failures(self) -> None:
        with self._cond:
            self._failed.clear()

    def halt(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    def stop(self) -> bool:
        self.halt()
        for t in self._threads:
            t.join(0.3)
        return not any(t.is_alive() for t in self._threads)

    def _work(self) -> None:
        while True:
            with self._cond:
                while not self._stop and (not (self._queue or self._extra) or self._client is None):
                    self._cond.wait()
                if self._stop:
                    return
                key, (kind, ident) = (self._queue or self._extra).popitem(last=False)
                self._busy.add(key)
                client, age = self._client, self._faces_age
            image, retry = QImage(), float("inf")       # unreadable data stays an empty tile
            try:
                image = self.fetch(client, key, kind, ident)
            except Exception:                           # server or network: worth another try
                retry = time.monotonic() + config.THUMB_RETRY_S
            with self._cond:
                self._busy.discard(key)
                if image.isNull():
                    self._failed[key] = retry
            if not image.isNull():
                try:
                    self._loaded.emit(key, image, age)
                except RuntimeError:
                    return

    def fetch(self, client, key: str, kind: str, ident: str) -> QImage:
        """From the disk, or from the client. Any thread may ask."""
        path = self._dir / key[:2] / key
        by_hand = kind == "person" and client.is_local or kind == "map"    # another picture may show them better tomorrow, and
        # Immich does not say when a picture on the map was changed
        if path.exists() and not by_hand:
            image = in_file(str(path))
            if not image.isNull():
                return image
        data = client.person_thumbnail(ident) if kind == "person" else client.thumbnail(ident)
        image = QImage()
        if data and by_hand:
            return unpacked(data)
        if ident in self._secret:
            return QImage()
        if data:
            tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                image = in_file(str(tmp))       # never QImage.fromData here: see render.unpacked
                if image.isNull():
                    tmp.unlink()
                else:
                    os.replace(tmp, path)
                    if ident in self._secret:   # it was put in the locked folder meanwhile
                        path.unlink(missing_ok=True)
            except OSError:                     # a full disk, or somebody else is saving the same one: it can be shown anyway
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)
                if image.isNull():
                    image = unpacked(data)
        return image

    @Slot(str, QImage, int)
    def _store(self, key: str, image: QImage, age: int) -> None:
        if age != self._faces_age and key.startswith("person-"):       # read before they were forgotten
            return self.want([(key, "person", key.removeprefix("person-"))], replace=False)
        self._old.discard(key)
        self._memory[key] = QPixmap.fromImage(prefs.shown(image))
        while len(self._memory) > config.THUMBS_IN_MEMORY:
            self._memory.popitem(last=False)
        self.ready.emit(key)
