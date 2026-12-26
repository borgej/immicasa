"""The pictures beside the one on the screen, fetched before they are asked for, and the last ones kept a while."""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QObject
from PySide6.QtGui import QImage

from core import config
from ui.render import decode
from ui.tasks import Tasks


class Ahead(QObject):
    def __init__(self, tasks: Tasks, parent=None):
        super().__init__(parent)
        self._tasks, self._quiet = tasks, Tasks(self)       # what someone waits for never stands behind the others
        self._quiet.pool.setMaxThreadCount(config.AHEAD_WORKERS)
        self._client = None
        self._kept: OrderedDict[tuple, QImage] = OrderedDict()
        self._bytes = self._turn = 0
        self._under_way: dict[tuple, list[tuple]] = {}      # and who waits for it
        self._wanted: frozenset[tuple] = frozenset()

    def set_client(self, client) -> None:
        self._client = client
        self.clear()

    def clear(self) -> None:
        self._turn += 1                         # answers that are still on their way belong to the past
        self._kept.clear()
        self._under_way, self._wanted, self._bytes = {}, frozenset(), 0

    def forget(self, asset_id: str) -> None:
        for key in [k for k in self._kept if k[0] == asset_id]:
            self._bytes -= self._kept.pop(key).sizeInBytes()

    def keep(self, a, image: QImage) -> None:
        """A picture someone else has fetched."""
        self._keep(_key(a), image)

    def has(self, a) -> bool:
        return _key(a) in self._kept

    def ask(self, a, done, failed) -> None:
        """done is called at once if the picture is here already."""
        key = _key(a)
        image = self._kept.get(key)
        if image is not None:
            self._kept.move_to_end(key)
            done(image)
        elif key in self._under_way:
            self._under_way[key].append((done, failed))
        else:
            self._fetch(a, [(done, failed)], self._tasks)

    def want(self, assets: list) -> None:
        """The likely next ones, the likeliest first. Those wanted before and not begun are dropped."""
        assets = [a for a in assets if a is not None and a.is_image]
        self._wanted = frozenset(map(_key, assets))
        for a in assets:
            if _key(a) not in self._under_way and not self.has(a):
                self._fetch(a, [], self._quiet)

    def _fetch(self, a, waiting: list, tasks: Tasks) -> None:
        key, c, turn = _key(a), self._client, self._turn
        quiet = tasks is self._quiet
        self._under_way[key] = waiting

        def work():
            if quiet and (turn != self._turn or (key not in self._wanted and not waiting)):
                return None                     # the user went past it
            return decode(c.thumbnail(a.id, "preview"))

        def done(image):
            if turn != self._turn:
                return
            del self._under_way[key]
            if image is None:
                if waiting:                     # and came back just then
                    self._fetch(a, waiting, self._tasks)
                return
            self._keep(key, image)
            for tell, _failed in waiting:
                tell(image)

        def failed(exc):
            if turn != self._turn:
                return
            del self._under_way[key]
            for _done, tell in waiting:
                tell(exc)
        tasks.run(work, done, failed, quiet=quiet)

    def _keep(self, key: tuple, image: QImage) -> None:
        self._kept[key] = image
        self._bytes += image.sizeInBytes()
        while self._bytes > config.AHEAD_BYTES and len(self._kept) > 1:
            self._bytes -= self._kept.popitem(last=False)[1].sizeInBytes()


def _key(a) -> tuple:
    return a.id, a.cache_key
