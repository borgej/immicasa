"""Which of the pictures on the PC Immich has already. It goes by what is in the files, as Immich itself does. Nothing is changed,
neither here nor there. Qt-free."""

from __future__ import annotations

import os
from collections import Counter
from contextlib import suppress
from threading import Event

from core import config
from core.alike import Stopped, checksum, in_steps
from core.language import tr
from core.library import Section, View, asset_from_dto


def _names(folders: list[str]) -> dict[str, str]:
    """What to call each folder: its name, and the one it lies in as well when two have the same."""
    short = {f: os.path.basename(f) or f for f in folders}
    often = Counter(short.values())
    return {f: name if often[name] == 1 else os.path.join(os.path.basename(os.path.dirname(f)), name) for f, name in short.items()}


def read_sum(row: tuple, cancel: Event) -> tuple[str | None, str, str]:
    """The SHA-1 of the file, its id, and the version that was read, which is empty if it is not the one the library knows."""
    ident, version, path = row[:3]
    with suppress(OSError):                     # gone, in use, or in the cloud only
        sha, now = checksum(path, cancel).hex(), os.stat(path)
        return sha, ident, version if version == f"{now.st_size}-{now.st_mtime}" else ""
    return None, ident, ""


def in_immich(catalog, client, wanted: list[str] | str, title: str, tell, cancel: Event) -> View:
    """wanted: ids of pictures, or a folder with all below it. Those that are missing come first, folder by folder."""
    rows = catalog.sums(wanted)
    sums = {r[0]: r[4] for r in rows}
    todo = [r for r in rows if r[4] is None]
    if todo:
        tell(0, len(todo))
    read = in_steps(todo, lambda r: read_sum(r, cancel), tell, cancel,
                    lambda some: catalog.set_sums([x for x in some if x[0] and x[2]]))
    if todo:
        catalog.forget_sums()
    sums |= {ident: sha for sha, ident, _version in read}
    has: dict[str, bool] = {}
    asked = [(i, sha) for i, sha in sums.items() if sha]
    for n in range(0, max(1, len(asked)), config.PRESENT_ASK):
        if cancel.is_set():
            raise Stopped
        has |= client.has(dict(asked[n:n + config.PRESENT_ASK]))
    assets = {d["id"]: asset_from_dto(d) for d in catalog.some([r[0] for r in rows])}
    missing: dict[str, list] = {}
    unread, trashed, there = [], [], []
    for ident, _version, _path, folder, _sum in rows:
        if ident not in assets:                 # it went out of the library meanwhile
            continue
        kind = (unread if not sums[ident] else missing.setdefault(folder, []) if ident not in has else
                trashed if has[ident] else there)
        kind.append(assets[ident])
    names = _names(list(missing))
    parts = [(tr("Mangler i Immich") if len(missing) == 1 else tr("Mangler i Immich: {folder}", folder=names[f]), config.MISSING + f, found)
             for f, found in sorted(missing.items(), key=lambda x: names[x[0]].casefold())]
    parts += [(tr("Ikke sjekket, for filen kunne ikke leses"), config.ELSE + "unread", unread),
              (tr("I papirkurven i Immich"), config.ELSE + "trash", trashed), (tr("Finnes i Immich"), config.ELSE + "there", there)]
    return View(title, [Section(name, len(found), part, found) for name, part, found in parts if found], ranked=True)
