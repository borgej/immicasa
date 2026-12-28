"""Finds the same picture elsewhere in the library: the same file, the same picture in another size or quality, and those that
are very much like it. Qt-free: `see` gives the print of a picture, which is SIDE x SIDE shades of grey."""

from __future__ import annotations

import base64
import hashlib
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import lru_cache
from operator import sub
from threading import Event

from core import colours, config
from core.api import ImmichError
from core.catalog import IN_CLOUD
from core.language import tr
from core.library import Asset, Section, View, asset_from_dto, assets_from_bucket

SIDE = 16


class Stopped(Exception):
    """Nobody waits for the answer any more."""


def far(a: bytes, b: bytes) -> float:
    """How different two prints are: shades from 0 to 255, on average."""
    return sum(map(abs, map(sub, a, b))) / len(a)


def checksum(path: str, cancel: Event) -> bytes:
    if os.stat(path).st_file_attributes & IN_CLOUD:
        raise OSError("in the cloud")          # never downloaded for this
    whole = hashlib.sha1()
    with open(path, "rb") as fh:
        while piece := fh.read(1 << 20):
            if cancel.is_set():
                raise Stopped
            whole.update(piece)
    return whole.digest()


def _one_shape(a: float, b: float) -> bool:
    return abs(a / b - 1) < config.ALIKE_SHAPE if a and b else True


def _one_length(a: int | None, b: int | None) -> bool:
    return a is None or b is None or abs(a - b) < config.ALIKE_MS


def in_steps(items: list, work, tell, cancel: Event, keep=None) -> list:
    """work(item) for all of them, some at a time, so that it can be told how far it has come, and stopped.
    keep(results) is called for each step, so that what is done is not done again."""
    out, step = [], config.ALIKE_BATCH
    with ThreadPoolExecutor(config.ALIKE_WORKERS, thread_name_prefix="alike") as pool:
        for n in range(0, len(items), step):
            if cancel.is_set():
                raise Stopped
            if n:
                tell(n, len(items))
            some = list(pool.map(work, items[n:n + step]))
            if keep:
                keep(some)
            out += some
    return out


def _view(title: str, me: Asset, same_file: list[Asset], others: list[tuple[float, Asset]]) -> View:
    others.sort(key=lambda x: x[0])
    parts = ((tr("Dette bildet") if me.is_image else tr("Denne videoen"), [me]), (tr("Samme fil"), same_file),
             (tr("Samme bilde i en annen utgave"), [a for d, a in others if d <= config.ALIKE_SAME]),
             (tr("Ligner mye"), [a for d, a in others if d > config.ALIKE_SAME][:config.ALIKE_MOST]))
    return View(title, [Section(name, len(found), assets=found) for name, found in parts if found], ranked=True)


def and_content(view: View, found: list[Asset], name: str = "") -> View:
    """With those that have something like it in them, the best first, below the ones that look the same."""
    there = {a.id for s in view.sections for a in s.assets}
    more = [a for a in found if a.id not in there]
    return View(view.title, [*view.sections, Section(name or tr("Lignende innhold"), len(more), assets=more)], ranked=True) if more else view


def content_on_server(client, asset_id: str) -> list[Asset]:
    try:
        return [asset_from_dto(d) for d in client.search("", queryAssetId=asset_id, size=config.LIKE_SERVER)["items"]]
    except ImmichError:                         # smart search may be turned off there, or it has not looked at this one yet
        return []


def in_library(catalog, asset_id: str, title: str, see: Callable[[Asset], bytes | None], tell, cancel: Event) -> View:
    """On the PC. The prints are kept, so only the first search in a large library takes a while."""
    me = catalog.asset(asset_id)
    mine, shape = asset_from_dto(me), me["width"] / me["height"] if me["width"] and me["height"] else 0.0
    same: set[str] = set()
    twins = [(i, p) for i, p in catalog.of_size(me["exifInfo"]["fileSizeInByte"]) if i != asset_id]
    wanted = None
    for i, path in twins:
        with suppress(OSError):                 # not to be reached now
            wanted = wanted or checksum(catalog.path(asset_id), cancel)
            if checksum(path, cancel) == wanted:
                same.add(i)
    rows = [r for r in catalog.prints(mine.is_image) if r[0] == asset_id
            or _one_shape(shape, r[2]) and _one_length(mine.duration, r[3])]
    prints = {i: p for i, _version, _ratio, _long, p in rows if p}
    catalog.forget_prints()
    todo = [(i, version) for i, version, _ratio, _long, p in rows if p is None]
    todo.sort(key=lambda r: r[0] != asset_id)
    got = in_steps(todo, lambda r: (see(Asset(r[0], "", thumbhash=r[1])), *r), tell, cancel,
                    lambda some: catalog.set_prints([x for x in some if x[0]]))
    prints |= {i: p for p, i, _version in got if p}
    own = prints.get(asset_id)
    near = {i: d for i, p in prints.items() if own and i != asset_id and i not in same and (d := far(own, p)) <= config.ALIKE_LIKE}
    found = {d["id"]: asset_from_dto(d) for d in catalog.some([*same, *near])}
    return _view(title, mine, [found[i] for i in same if i in found], [(d, found[i]) for i, d in near.items() if i in found])


@lru_cache(maxsize=config.ALIKE_KEPT)
def _code(thumbhash: str | None) -> bytes:
    """A few points of the picture, from the small code Immich sends with each of them."""
    try:
        return colours.points_of(base64.b64decode(thumbhash or ""))
    except (ValueError, IndexError):
        return b""


def on_server(client, asset: Asset, title: str, see: Callable[[Asset], bytes | None], tell, cancel: Event) -> View:
    """In Immich, which never keeps the same file twice. Its small codes tell which pictures are worth looking at."""
    code = _code(asset.thumbhash)
    months = [b["timeBucket"] for b in client.buckets(visibility="timeline", withStacked=True)]
    listed = in_steps(months, lambda m: assets_from_bucket(client.bucket(m, visibility="timeline", withStacked=True)), lambda *_: None, cancel)
    near = []
    for a in (a for month in listed for a in month):
        if a.id != asset.id and a.is_image == asset.is_image and _one_shape(a.ratio, asset.ratio) and _one_length(a.duration, asset.duration):
            other = _code(a.thumbhash)
            if code and len(other) == len(code) and (d := far(code, other)) <= config.ALIKE_CODE:
                near.append((d, a))
    near = [a for _d, a in sorted(near, key=lambda x: x[0])[:config.ALIKE_LOOK_AT]]
    prints = in_steps([asset, *near], see, tell, cancel)
    own = prints[0]
    return _view(title, asset, [], [(d, a) for a, p in zip(near, prints[1:]) if own and p and (d := far(own, p)) <= config.ALIKE_LIKE])
