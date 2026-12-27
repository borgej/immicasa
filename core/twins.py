"""Where the page with duplicates gets its groups, and what happens to them when they are cleared: in Immich, or on the PC. Qt-free."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from itertools import combinations, product
from operator import itemgetter, sub
from threading import Event

from core import config
from core.alike import Stopped, far, in_steps
from core.catalog import Refused
from core.duplicates import Copy, Group, arranged, from_immich, make_group
from core.language import many, tr
from core.library import Asset, asset_from_dto
from core.present import read_sum

Settled = tuple[list[Group], list[Group], set[str]]     # cleared, those to look at again, and the ids that are in the trash


class InImmich:
    batch = property(lambda _self: config.DUP_BATCH)
    waiting = tr("Henter duplikatene Immich har funnet …")

    def __init__(self, client):
        self.client = client

    def find(self, _tell, _cancel: Event) -> list[Group]:
        return from_immich(self.client.duplicates())

    def settle(self, batch: list[Group]) -> tuple[Settled, list[Group]]:
        """Also those that were refused."""
        c = self.client
        if not c.features().get("trash"):       # Immich would delete them for good
            raise ValueError(tr("Papirkurven er slått av i Immich, så filene ville blitt slettet for godt."))
        # Immich would trash the last copy without a word if the one to keep has been deleted since.
        live = {g.id: g for g in from_immich(c.duplicates())}
        same = [g for g in batch if g.id in live and
                {x.asset.id for x in g.copies} == {x.asset.id for x in live[g.id].copies}]
        changed = [make_group(g.id, live[g.id].copies, g.order) for g in batch if g.id in live and g not in same]
        answer = c.resolve_duplicates([(g.id, sorted(g.keep), [x.asset.id for x in g.trash]) for g in same]) if same else []
        answers = {r["id"]: r for r in answer}
        cleared = [g for g in same if answers.get(g.id, {}).get("success")]
        refused = [g for g in same if g not in cleared and answers.get(g.id, {}).get("error") != "not_found"]
        return (cleared, changed, {x.asset.id for g in cleared for x in g.trash}), refused

    @staticmethod
    def to_trash(n: int) -> str:
        return many(n, "1 fil flyttes til papirkurven i Immich.", "{n} filer flyttes til papirkurven i Immich.")

    @staticmethod
    def said(refused: int, changed: int, missing: int) -> list[str]:
        return [words for n, words in (
            (refused, many(refused, "Immich tok ikke imot 1 gruppe. Den står fortsatt i listen.",
                           "Immich tok ikke imot {n} grupper. De står fortsatt i listen.")),
            (changed, many(changed, "1 gruppe er endret i Immich og må ses på igjen.", "{n} grupper er endret i Immich og må ses på igjen.")),
            (missing, many(missing, "1 gruppe finnes ikke lenger i Immich, så valget ditt ble ikke brukt der.",
                           "{n} grupper finnes ikke lenger i Immich, så valget ditt ble ikke brukt der."))) if n]


PIECES = [[y * 16 + x for y in range(top, top + 4) for x in range(left, left + 4)] for top in range(0, 16, 4) for left in range(0, 16, 4)]
_of = [itemgetter(*piece) for piece in PIECES]


def _rough(p: bytes) -> tuple[tuple[int, ...], tuple[float, float, float, float]]:
    """Sixteen sums, and four averages of them. Two prints are at least as far apart as any of the averages is, and as the sums are."""
    m = tuple([sum(of(p)) for of in _of])
    a, b = m[0] + m[1] + m[4] + m[5], m[2] + m[3] + m[6] + m[7]
    c, d = m[8] + m[9] + m[12] + m[13], m[10] + m[11] + m[14] + m[15]
    return m, ((a + b + c + d) / 256, (a + b - c - d) / 256, (a - b + c - d) / 256, (a - b - c + d) / 256)


class Together:
    """What belongs together, directly or by way of others. apart: pairs the user has said are not the same."""

    def __init__(self, apart: set[tuple[str, str]]):
        self._top: dict[str, str] = {}
        self._members: dict[str, list[str]] = {}
        self._apart: dict[str, set[str]] = {}
        for a, b in apart:
            self._apart.setdefault(a, set()).add(b)
            self._apart.setdefault(b, set()).add(a)

    def root(self, i: str) -> str:
        top = self._top
        while top.setdefault(i, i) != i:
            top[i] = i = top[top[i]]
        return i

    def may(self, a: str, b: str) -> bool:
        """Not together already, and nobody in the one group is told apart from somebody in the other."""
        a, b = self.root(a), self.root(b)
        if a == b:
            return False
        ours, theirs = self._members.get(a, [a]), self._members.get(b, [b])
        return not self._apart or all(self._apart.get(i, set()).isdisjoint(theirs) for i in ours)

    def join(self, a: str, b: str) -> None:
        a, b = self.root(a), self.root(b)
        self._top[a] = b
        self._members[b] = self._members.pop(b, [b]) + self._members.pop(a, [a])

    def groups(self) -> list[list[str]]:
        return list(self._members.values())


def join_near(rows: list[tuple], limit: float, together: Together, cancel: Event) -> None:
    """rows: (id, shape, length, print). Joins every pair that is no further apart than `limit`, without comparing all with all:
    only those whose averages lie close can be."""
    def cell(x: int, y: int, z: int, w: int) -> int:
        return ((x << 12) + y << 12) + z + (w << 36)        # none of them is over 255

    cells: dict[int, list[tuple]] = {}
    around, most = [cell(*step) for step in product((-1, 0, 1), repeat=4)], limit * 256
    for n, (ident, shape, length, p) in enumerate(rows):
        if n % config.TWIN_BREATH == 0:
            if cancel.is_set():
                break
            time.sleep(.001)                    # the window gets its turn
        sums, key = _rough(p)
        here = cell(*[int(k // limit) for k in key])
        for step in around:
            for other, there, long, q, theirs in cells.get(here + step, ()):
                if (sum(map(abs, map(sub, sums, theirs))) <= most and far(p, q) <= limit
                        and (not (shape and there) or abs(shape / there - 1) < config.ALIKE_SHAPE)
                        and (length is None or long is None or abs(length - long) < config.ALIKE_MS) and together.may(other, ident)):
                    together.join(other, ident)
        cells.setdefault(here, []).append((ident, shape, length, p, sums))


class OnPC:
    batch = config.DUP_BATCH_PC                 # Windows takes its time with each file
    waiting = tr("Leter etter duplikater …")

    def __init__(self, catalog, see: Callable[[Asset, Event], bytes | None]):
        self.client, self._see = catalog, see

    def find(self, tell, cancel: Event) -> list[Group]:
        """The same file, and the same picture or video in another size or quality. What was found out is kept, so only the first
        search takes a while."""
        c = self.client
        sums = c.sums(c.same_size())
        unread = [r for r in sums if r[4] is None]
        rows = [(*r, images) for images in (True, False) for r in c.prints(images)]
        unseen = [r for r in rows if r[4] is None]
        whole = len(unread) + len(unseen)
        if whole:
            tell(0, whole)
        read = in_steps(unread, lambda r: read_sum(r, cancel), lambda n, _all: tell(n, whole), cancel,
                        lambda some: c.set_sums([x for x in some if x[0] and x[2]]))
        seen = in_steps(unseen, lambda r: (self._see(Asset(r[0], "", thumbhash=r[1]), cancel), r[0], r[1]),
                        lambda n, _all: tell(len(unread) + n, whole), cancel, lambda some: c.set_prints([x for x in some if x[0]]))
        shas = {r[0]: (r[1], r[4]) for r in sums if r[4]} | {i: (v, sha) for sha, i, v in read if sha}     # which version they tell about
        prints = {r[0]: (r[1], r[4]) for r in rows if r[4]} | {i: (v, p) for p, i, v in seen if p}

        together, same = Together(c.told_apart()), {}
        for i, (_v, sha) in shas.items():
            same.setdefault(sha, []).append(i)
        for ids in same.values():
            for a, b in combinations(ids, 2) if len(ids) < config.TWIN_PAIRS else zip(ids, ids[1:]):
                if together.may(a, b):
                    together.join(a, b)
        for images in (True, False):
            some = [(r[0], r[2], r[3], p) for r in rows if r[5] is images and (p := prints.get(r[0], ("", b""))[1])
                    and max(p) - min(p) >= config.TWIN_PLAIN]       # a black picture is like every other black picture
            join_near(some, config.ALIKE_SAME, together, cancel)
        if cancel.is_set():
            raise Stopped
        groups = together.groups()
        copies = {}
        for i, x in self._copies([i for ids in groups for i in ids]).items():
            told = [t for t in (shas.get(i), prints.get(i)) if t]
            if all(v == x.asset.thumbhash for v, _t in told):       # otherwise it was changed while the others were looked at
                x.sha, x.print = shas.get(i, ("", ""))[1], prints.get(i, ("", b""))[1]
                copies[i] = x
        known = [(min(ids), self._one_each([copies[i] for i in ids if i in copies])) for ids in groups]
        return arranged([self._group(ident, some) for ident, some in known if len(some) > 1])

    def _one_each(self, copies: list[Copy]) -> list[Copy]:
        """A file that is in the library by way of two folders, such as a drive and its place in the network, is still only one."""
        seen, out = set(), []
        for x in sorted(copies, key=lambda x: x.quality, reverse=True):
            who = self._which(x)
            if who not in seen:
                seen.add(who)
                out.append(x)
        return out

    @staticmethod
    def _which(x: Copy):
        path = os.path.join(x.folder, x.name)
        try:
            about = os.stat(path)
            return (about.st_dev, about.st_ino) if about.st_ino else os.path.normcase(os.path.realpath(path))
        except OSError:
            return path                         # not there now, so nothing is done with it either

    @staticmethod
    def _group(ident: str, copies: list[Copy], order: int = 0) -> Group:
        """Only what is the same file, or a picture just like the one to keep, is suggested for the bin. A video is known by a
        single still picture, and in a row where each is like the next the ends may differ."""
        g = make_group(ident, copies, order)
        kept = [x for x in g.copies if x.asset.id in g.keep]
        g.keep |= {x.asset.id for x in g.trash if not any(
            x.sha and x.sha == k.sha or x.asset.is_image and k.asset.is_image and x.print and k.print
            and far(x.print, k.print) <= config.ALIKE_SAME for k in kept)}
        g.best |= g.keep
        return g

    def _copies(self, ids: list[str]) -> dict[str, Copy]:
        return {d["id"]: Copy(asset_from_dto(d), d["originalFileName"], d["width"] or 0, d["height"] or 0, d["size"], d["known"],
                              folder=d["folder"]) for d in self.client.copies(ids)}

    def settle(self, batch: list[Group]) -> tuple[Settled, list[Group]]:
        """Every file is looked at once more first: one is only thrown away while the one to keep is there, as it was."""
        c, cleared, changed, refused, gone = self.client, [], [], [], set()
        for g in batch:
            now, here, moved = self._copies([x.asset.id for x in g.copies]), [], False
            for x in g.copies:
                if (new := now.get(x.asset.id)) and self._as_it_was(x, new):
                    new.sha, new.print = x.sha, x.print
                    moved = moved or (x.folder, x.name) != (new.folder, new.name)      # it was chosen for where it lay
                    here.append(new)
            here = self._one_each(here)
            if moved or len(here) < len(g.copies):
                if len(here) > 1:
                    changed.append(self._group(g.id, here, g.order))
                continue                        # otherwise nothing is left to choose between
            away = [x.asset.id for x in g.trash]
            if away:
                if len(g.keep) == 1:
                    c.hand_over(*g.keep, away)
                try:
                    c.trash_assets(away)
                except Refused as exc:
                    stay = set(exc.ids)
                    gone |= set(away) - stay
                    left = [x for x in here if x.asset.id in g.keep or x.asset.id in stay]
                    refused.append(self._group(g.id, left, g.order))
                    continue
                gone |= set(away)
            if len(g.keep) > 1:
                c.tell_apart([(min(p), max(p)) for p in combinations(g.keep, 2)])
            cleared.append(g)
        return (cleared, changed, gone), refused

    def _as_it_was(self, then: Copy, now: Copy) -> bool:
        try:
            about = os.stat(self.client.path(then.asset.id))
        except (OSError, LookupError, ValueError):
            return False
        except Exception:                       # it left the library this very moment
            return False
        return then.asset.thumbhash == now.asset.thumbhash == f"{about.st_size}-{about.st_mtime}"

    @staticmethod
    def to_trash(n: int) -> str:
        return many(n, "1 fil flyttes til papirkurven i Windows.", "{n} filer flyttes til papirkurven i Windows.")

    @staticmethod
    def said(refused: int, changed: int, missing: int) -> list[str]:
        return [words for n, words in (
            (refused, many(refused, "1 gruppe kunne ikke ryddes helt. Er en fil i bruk, eller er ikke disken koblet til? Den står fortsatt i listen.",
                           "{n} grupper kunne ikke ryddes helt. Er filer i bruk, eller er ikke disken koblet til? De står fortsatt i listen.")),
            (changed, many(changed, "1 gruppe er endret og må ses på igjen.", "{n} grupper er endret og må ses på igjen.")),
            (missing, many(missing, "1 gruppe finnes ikke lenger, så valget ditt ble ikke brukt der.",
                           "{n} grupper finnes ikke lenger, så valget ditt ble ikke brukt der."))) if n]
