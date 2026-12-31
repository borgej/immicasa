"""Assets and the sections (one per month) they are shown in. Qt-free."""

from __future__ import annotations

import hashlib
import time
import re
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import wraps

from core import language
from core.language import decimal, many, tr
from core.wanted import fields, local_fields, named, told
from core import colours, config
from core.api import ImmichError

MONTHS = [tr("januar"), tr("februar"), tr("mars"), tr("april"), tr("mai"), tr("juni"), tr("juli"), tr("august"), tr("september"),
          tr("oktober"), tr("november"), tr("desember")]


@dataclass(slots=True)
class Asset:
    id: str
    taken: str
    is_image: bool = True
    favorite: bool = False
    ratio: float = 1.0
    duration: int | None = None
    thumbhash: str | None = None
    owner: str = ""
    place: str = ""
    name: str = ""                  # the file name, when it is known: not from Immich's timeline
    note: str = ""                  # the caption, when there is one

    @property
    def cache_key(self) -> str:
        """Changes when the picture changes (an edit gives a new thumbhash)."""
        return cache_key(self.id, self.thumbhash)


def cache_key(ident: str, thumbhash: str | None) -> str:
    return ident + "-" + hashlib.sha1((thumbhash or "").encode()).hexdigest()[:8]


@dataclass(slots=True)
class Section:
    title: str
    count: int
    bucket: str = ""
    assets: list[Asset] | None = None
    loading: bool = False


@dataclass(slots=True)
class View:
    """What the lightbox is showing: a title, its sections and how to fill one."""
    title: str
    sections: list[Section]
    load: Callable[[Section], list[Asset]] | None = None
    album_id: str | None = None
    trash: bool = False
    filters: dict = field(default_factory=dict)
    ranked: bool = False            # the server chose the order
    memories: str = ""              # the day, when this is today in earlier years: shown with a card for each year
    base: View | None = None        # everything, when this is only what has a certain colour

    @property
    def total(self) -> int:
        return sum(s.count for s in self.sections)


NEWEST, OLDEST, NAME, NAME_DOWN, SIZE = "newest", "oldest", "name", "name_down", "size"
SIZES = ((100 << 20, tr("Over 100 MB")), (20 << 20, tr("20–100 MB")), (5 << 20, tr("5–20 MB")), (1 << 20, tr("1–5 MB")), (0, tr("Under 1 MB")))


def is_month(bucket: str) -> bool:
    """Sorted by name or size there are other headings: 'name:A', 'size:0'."""
    return bucket[:1].isdigit()


def month_title(bucket: str) -> str:
    kind, _, what = bucket.partition(":")
    if what:
        return SIZES[int(what)][1] if kind == SIZE else what
    year, month = bucket[:4], int(bucket[5:7])
    return f"{MONTHS[month - 1].capitalize()} {year}"


def month_short(bucket: str) -> str:
    """The month in three letters, for places with no room for more, like the timeline: 'Jun', 'Okt'."""
    return month_title(bucket)[:3]


def chosen_view(client, title: str, ids: list[str], known: dict[str, Asset] | None = None) -> View:
    """These pictures, the newest first. known: what has been read from Immich already, and is added to here."""
    if client.is_local:
        assets = [asset_from_dto(d) for d in client.some(ids)]
    else:
        known = {} if known is None else known
        if sum(i not in known for i in ids) > config.MAP_ASK:
            known.update({a.id: a for some in load_all(_timeline(client, title)) for a in some})

        def one(ident: str) -> Asset | None:
            try:
                return asset_from_dto(client.asset(ident))
            except ImmichError:                 # deleted since the map was opened
                return None
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:         # also those that lie in a stack, which the timeline leaves out
            known.update({a.id: a for a in pool.map(one, [i for i in ids if i not in known]) if a})
        assets = [known[i] for i in ids if i in known]
    months: dict[str, list[Asset]] = {}
    for a in sorted(assets, key=lambda a: a.taken, reverse=True):
        months.setdefault(a.taken[:7] + "-01", []).append(a)
    return View(title, [Section(month_title(m), len(found), m, found) for m, found in months.items()])


def assets_from_bucket(d: dict) -> list[Asset]:
    n = len(d["id"])
    blank = [None] * n
    cities, countries = d.get("city") or blank, d.get("country") or blank
    names = d.get("originalFileName") or blank          # Immich's own timeline has no names; the catalog on the PC does
    return [Asset(d["id"][i], d["fileCreatedAt"][i], d["isImage"][i], d["isFavorite"][i], d["ratio"][i] or 1.0,
                  d["duration"][i], d["thumbhash"][i], d["ownerId"][i],
                  ", ".join(x for x in (cities[i], countries[i]) if x), names[i] or "") for i in range(n)]


def asset_from_dto(d: dict) -> Asset:
    w, h = d.get("width") or 0, d.get("height") or 0
    return Asset(d["id"], d["localDateTime"], d["type"] == "IMAGE", d["isFavorite"], w / h if w and h else 1.0,
                 d.get("duration"), d.get("thumbhash"), d["ownerId"], "", d.get("originalFileName") or "",
                 (d.get("exifInfo") or {}).get("description") or "")


def load_all(view: View) -> list[list[Asset]]:
    """The pictures of every section, also those nobody has seen yet. The view itself is left as it is."""
    with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
        return list(pool.map(lambda s: view.load(s) if s.assets is None else s.assets, view.sections))


def whole(view: View) -> View:
    """Everything the view stands for, with all its pictures. What is on the screen is left as it is."""
    base = view.base or view
    if all(s.assets is not None for s in base.sections):
        return base
    return replace(base, sections=[Section(s.title, len(assets), s.bucket, assets) for s, assets in zip(base.sections, load_all(base))])


def leave_out(view: View | None, ids: set[str]) -> None:
    """Pictures that are gone, for a view that is not on the screen."""
    for s in view.sections if view else ():
        if s.assets is not None:
            s.assets = [a for a in s.assets if a.id not in ids]
            s.count = len(s.assets)
    if view:
        view.sections = [s for s in view.sections if s.count]


def _colours(assets: list[Asset]) -> Iterator[tuple[Asset, int]]:
    """Each picture in Immich and its colours. The first time takes a while when there are many. It is done in turns with
    short rests, since all this time the window would have to wait in line for every little thing."""
    began = time.perf_counter()
    for a in assets:
        yield a, colours.of_code(a.thumbhash)
        if time.perf_counter() - began > config.COLOUR_TURN_S:
            time.sleep(config.COLOUR_REST_S)
            began = time.perf_counter()


def count_colours(client, view: View, kind: str = "") -> dict[str, int]:
    """How many of the pictures have each colour, whichever colour is shown now. For Immich the view must be whole."""
    if client.is_local:
        return client.count_colours(**{k: v for k, v in (view.filters or {}).items() if k != "colour"}, kind=kind)
    each = Counter(bits for _a, bits in _colours([a for s in (view.base or view).sections for a in s.assets or ()]))
    return {name: sum(n for bits, n in each.items() if bits & bit) for name, bit in colours.BITS.items()}


def only_colour(view: View, colour: str) -> View:
    """What has this colour among pictures in Immich, and with no colour everything again. Immich cannot search for
    colours itself, but it sends a small code with each picture that tells enough."""
    if not colour:
        return view.base or view
    base = whole(view)
    bit, sections = colours.BITS[colour], []
    having = {id(a) for a, bits in _colours([a for s in base.sections for a in s.assets]) if bits & bit}
    for s in base.sections:
        kept = [a for a in s.assets if id(a) in having]
        if kept:
            sections.append(Section(s.title, len(kept), s.bucket, kept))
    return replace(base, sections=sections, load=None, base=base)


def _by_colour(make):
    """Lets what makes a view take `colour` too. The library on the PC does it by itself."""
    @wraps(make)
    def made(client, *args, colour: str = "", **more) -> View:
        if not colour:
            return make(client, *args, **more)
        if client.is_local:
            return make(client, *args, colour=colour, **more)
        return only_colour(make(client, *args, **more), colour)
    return made


@_by_colour
def timeline_view(client, title: str, album_id: str | None = None, trash: bool = False, by: str = NEWEST, kind: str = "",
                  **filters) -> View:
    """by: the order. kind: "image" or "video" for only those. Immich itself only knows the order by date."""
    # What the user has hidden (screenshots) is left out among all the others and in a search on the PC, and not where they were put.
    # shots: the user has asked for them in this search.
    put = album_id or filters.get("folder") or filters.get("tagId") or filters.get("isFavorite") and "where" not in filters
    hidden = () if filters.pop("shots", False) or trash or put else client.hidden
    if client.is_local and hidden:
        filters["hidden"] = hidden
    view = _timeline(client, title, album_id, trash, by, kind, filters)
    if client.is_local or not hidden:
        return view
    return _without_hidden(client, view, view.filters, kind)


def _without_hidden(client, view: View, filters: dict, kind: str) -> View:
    """The view without the pictures whose names the user does not want to see. The timeline in Immich knows no names, but its search does."""
    asked, found = _for_search(filters) | ({"type": kind.upper()} if kind else {}) | ({"withStacked": True} if filters.get("withStacked") else {}), {}
    mine = client.me()["id"]
    for pattern in client.hidden:
        part = max(re.split(r"[*?]", pattern), key=len)         # Immich looks for this anywhere in the name; the rest is seen to here
        page: int | None = 1
        while page:
            result = client.search(part, False, page, config.KIND_PAGE, **asked)
            found |= {d["id"]: d for d in result["items"] if d["ownerId"] == mine and named(pattern, d.get("originalFileName") or "")}
            page = int(result["nextPage"]) if result.get("nextPage") else None
    if not found:
        return view
    months, load = {}, view.load
    for d in found.values():
        if (d.get("stack") or {}).get("primaryAssetId", d["id"]) != d["id"]:
            continue                            # below another one in a stack, and not counted in the timeline
        months.setdefault(d["localDateTime"][:7], []).append(d)
    seen = lambda assets: [a for a in assets if a.id not in found]
    kept = []
    for s in view.sections:
        if s.assets is None and (gone := len(months.get(s.bucket[:7], ()))):
            if gone >= s.count:                 # the search may know of more than the timeline shows
                s.assets = load(s)
            else:
                s.count -= gone
        if s.assets is not None:
            s.assets = seen(s.assets)
            s.count = len(s.assets)
        if s.count:
            kept.append(s)
    view.sections = kept
    if load:
        view.load = lambda s: seen(load(s))
    return view


def _for_search(filters: dict) -> dict:
    """The filters of the timeline, as the search in Immich has them."""
    names = {"albumId": "albumIds", "personId": "personIds", "tagId": "tagIds"}
    return {names[k]: [v] for k, v in filters.items() if k in names} | {
        k: v for k, v in filters.items() if k in ("isFavorite", "visibility", "personIds") and v is not None}


def _timeline(client, title: str, album_id: str | None = None, trash: bool = False, by: str = NEWEST, kind: str = "", filters: dict | None = None) -> View:
    filters = dict(filters or {})
    if trash:
        filters["isTrashed"] = True
    elif album_id:
        filters["albumId"] = album_id
    else:
        filters.setdefault("visibility", "timeline")
        filters["withStacked"] = True if set(filters) == {"visibility"} else None
    asked, filters = filters, dict(filters)
    if "personIds" in filters and not client.is_local:
        return _with_all(client, View(title, [], None, album_id, trash, asked), filters["personIds"], by, kind)
    if kind and not client.is_local:
        return _one_kind(client, View(title, [], None, album_id, trash, asked), filters, by, kind)
    if client.is_local:
        filters |= {"by": by, "kind": kind}
    elif by == OLDEST:
        filters["order"] = "asc"
    sections = [Section(month_title(b["timeBucket"]), b["count"], b["timeBucket"])
                for b in client.buckets(**filters)]
    return View(title, sections, lambda s: assets_from_bucket(client.bucket(s.bucket, **filters)),
                album_id, trash, asked)


def _with_all(client, view: View, persons: list[str], by: str, kind: str) -> View:
    """The pictures in Immich with all of these. Its timeline takes one person at a time, but its search takes several."""
    asked = {"personIds": persons, "visibility": "timeline"} | ({"type": kind.upper()} if kind else {}) | ({"order": "asc"} if by == OLDEST else {})
    mine, months, page = client.me()["id"], {}, 1
    while page:
        result = client.search("", False, page, config.KIND_PAGE, **asked)
        for a in map(asset_from_dto, result["items"]):
            if a.owner == mine:                 # as in the timeline of one person
                months.setdefault(a.taken[:7] + "-01", []).append(a)
        page = int(result["nextPage"]) if result.get("nextPage") else None
    view.sections = [Section(month_title(m), len(found), m, found) for m, found in months.items()]
    return view


def _one_kind(client, view: View, filters: dict, by: str, kind: str) -> View:
    """Only pictures or only videos in Immich. Its timeline cannot tell them apart, but its search can. The videos
    are few, so all of them are listed; the pictures are what is left of the timeline."""
    asked = _for_search(filters)
    if filters.get("isTrashed"):
        asked |= {"withDeleted": True, "trashedAfter": "1970-01-01T00:00:00.000Z"}
    if by == OLDEST:
        filters, asked = filters | {"order": "asc"}, asked | {"order": "asc"}
    mine = "" if "albumIds" in asked else client.me()["id"]
    videos: dict[str, list[Asset]] = {}
    page: int | None = 1
    while page:
        result = client.search("", False, page, config.KIND_PAGE, type="VIDEO", **asked)
        for d in result["items"]:
            a = asset_from_dto(d)
            if mine and a.owner != mine:        # from a partner; the timeline only has the user's own
                continue
            videos.setdefault(a.taken[:7] + "-01", []).append(a)
        page = int(result["nextPage"]) if result.get("nextPage") else None
    if kind == "video":
        view.sections = [Section(month_title(m), len(found), m, found) for m, found in videos.items()]
        return view
    load = lambda bucket: [a for a in assets_from_bucket(client.bucket(bucket, **filters)) if a.is_image]
    for b in client.buckets(**filters):
        left = b["count"] - len(videos.get(b["timeBucket"][:7] + "-01", ()))
        there = None
        if left <= 0:                           # the search may know of more videos than the timeline shows
            there = load(b["timeBucket"])
            left = len(there)
        if left:
            view.sections.append(Section(month_title(b["timeBucket"]), left, b["timeBucket"], there))
    view.load = lambda s: load(s.bucket)
    return view


@_by_colour
def day_view(client, day: str, by: str = NEWEST, kind: str = "", of: str = "", **filters) -> View:
    """Every picture from one day ('2026-12-24'), by the clock where it was taken."""
    if client.is_local:
        found = filter_view(client, day_title(day), by, kind, of, day=day, **filters)
        assets = [a for s in found.sections for a in s.assets]
        return View(found.title, [Section(found.title, len(assets), day, assets)] if assets else [], filters=found.filters)
    d = client.bucket(day[:8] + "01", visibility="timeline", withStacked=True)
    assets = _from_day(d, day, kind)
    if by == OLDEST:
        assets.reverse()
    title = day_title(day)

    def make(hidden: tuple) -> View:
        view = View(title, [Section(title, len(assets), day, assets)] if assets else [])
        return _without_hidden(client, view, {"visibility": "timeline"}, kind) if hidden else view
    return _hiding(client, of, make)


def _from_day(bucket: dict, day: str, kind: str) -> list[Asset]:
    offsets = bucket.get("localOffsetHours") or [0] * len(bucket["id"])
    return [a for a, hours in zip(assets_from_bucket(bucket), offsets)
            if (datetime.fromisoformat(a.taken[:19]) + timedelta(hours=hours or 0)).date().isoformat() == day
            and (not kind or a.is_image == (kind == "image"))]


def _ago(day: str, today: str) -> str:
    """The heading of a day some years ago, as the memories in Immich."""
    years, when = int(today[:4]) - int(day[:4]), day_title(day)
    return (many(years, "1 år siden, {when}", "{n} år siden, {when}", when=when) if years > 0 else
            tr("I dag, {when}", when=when) if not years else when)


@_by_colour
def yearly_view(client, day: str, by: str = NEWEST, kind: str = "", ago: bool = False, of: str = "", **filters) -> View:
    """Every picture from the same day of the year as `day`, with a heading for each year. ago: `day` is today, so say how long ago."""
    heading = (lambda that: _ago(that, day)) if ago else day_title
    title = f"{int(day[8:10])}{'' if language.english else '.'} {MONTHS[int(day[5:7]) - 1]}"
    if client.is_local:
        found = filter_view(client, title, by, kind, of, yearly=day[5:10], **filters)
        for s in found.sections:
            if s.bucket:
                s.title = heading(s.bucket[:8] + day[8:10])
        found.memories = day if ago else ""
        return found
    months = [b["timeBucket"] for b in client.buckets(visibility="timeline", withStacked=True) if b["timeBucket"][5:7] == day[5:7]]

    def in_year(month: str) -> Section:
        that = month[:8] + day[8:10]
        assets = _from_day(client.bucket(month, visibility="timeline", withStacked=True), that, kind)
        return Section(heading(that), len(assets), that, assets[::-1] if by == OLDEST else assets)
    with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
        sections = [s for s in pool.map(in_year, sorted(months, reverse=by != OLDEST)) if s.count]

    def make(hidden: tuple) -> View:
        view = View(title, [replace(s) for s in sections], memories=day if ago else "")
        return _without_hidden(client, view, {"visibility": "timeline"}, kind) if hidden else view
    return _hiding(client, of, make)


def pictures(n: int) -> str:
    return many(n, "1 bilde", "{n} bilder")


def file_size(size: int) -> str:
    if size >= 1e9:
        return decimal(f"{size / 1e9:.1f} GB")
    return decimal(f"{size / 1e6:.1f} MB") if size >= 1e5 else f"{max(1, round(size / 1e3))} kB"


def day_title(day: str) -> str:
    return f"{int(day[8:10])}{'' if language.english else '.'} {MONTHS[int(day[5:7]) - 1]} {day[:4]}"


def clock(time: str) -> str:
    """'18:30' as it is written after a date."""
    return time if language.english else f"kl. {time}"


def _order(client, by: str, kind: str) -> dict:
    if client.is_local:
        return {"by": by, "kind": kind}
    return ({"order": "asc"} if by == OLDEST else {}) | ({"type": kind.upper()} if kind else {})


def videos_view(client, title: str, **shown) -> View:
    """All the videos, whatever else is chosen to be shown."""
    view = timeline_view(client, title, **shown | {"kind": "video"})
    view.filters["only"] = "video"
    return view


def _hiding(client, of: str, make) -> View:
    """make(hidden), without what the user has hidden. of: the picture this was asked from. If that is a hidden one, nothing is hidden."""
    view = make(client.hidden)
    if client.hidden and of and not any(a.id == of for s in view.sections for a in s.assets or ()):
        return make(())
    return view


@_by_colour
def filter_view(client, title: str, by: str = NEWEST, kind: str = "", of: str = "", **filters) -> View:
    """Everything the server finds for e.g. city='Tromsø', newest first unless told otherwise."""
    def make(hidden: tuple) -> View:
        if client.is_local:
            return _filtered(client, title, by, kind, filters | ({"hidden": hidden} if hidden else {}))
        view = _filtered(client, title, by, kind, dict(filters))
        return _without_hidden(client, view, {"visibility": "timeline"}, kind) if hidden else view
    return _hiding(client, of, make)


def _filtered(client, title: str, by: str, kind: str, filters: dict) -> View:
    asked = dict(filters)
    filters |= _order(client, by, kind)
    if not client.is_local:
        filters["visibility"] = "timeline"      # as everywhere else: not those that are archived
    assets: list[Asset] = []
    page: int | None = 1
    size = config.FILTER_LIMIT if client.is_local else config.FILTER_PAGE      # sorting once is enough
    many_at_once = 1                            # a home town may have ten thousand, and most places have a few
    with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
        while page and len(assets) < config.FILTER_LIMIT:
            for result in list(pool.map(lambda n: client.search("", False, n, size, **filters), range(page, page + many_at_once))):
                assets += [asset_from_dto(d) for d in result["items"]]
                page = int(result["nextPage"]) if result.get("nextPage") else None
                if not page:                    # what comes after the last page is empty
                    break
            many_at_once = config.COLOUR_LOADERS
        assets = list({a.id: a for a in assets}.values())       # one that arrived meanwhile pushes another over to the next page
    if page or len(assets) > config.FILTER_LIMIT:
        del assets[config.FILTER_LIMIT:]
        title += tr(" (de {n} nyeste)" if by == NEWEST else " (de {n} første)", n=config.FILTER_LIMIT)
    if by not in (NEWEST, OLDEST):
        return View(title, [Section(title, len(assets), assets=assets)] if assets else [], filters=asked)
    months: dict[str, list[Asset]] = {}
    for a in assets:
        months.setdefault(a.taken[:7] + "-01", []).append(a)
    return View(title, [Section(month_title(m), len(found), m, found) for m, found in months.items()], filters=asked)


def one_view(client, title: str, asset_id: str) -> View:
    d = client.asset(asset_id)
    a = asset_from_dto(d)
    month = a.taken[:7] + "-01"
    return View(title, [Section(month_title(month), 1, month, [a])], trash=bool(d.get("isTrashed")))


@_by_colour
def search_view(client, query: str, smart: bool, limit: int = config.SEARCH_LIMIT, by: str = NEWEST, kind: str = "",
                written: bool = False, described: bool = False, wanted: dict | None = None, where: str = "", **filters) -> View:
    """written: what is written in the pictures, such as on a sign. Only Immich has read them. described: in the captions.
    wanted: see core/wanted.py. where: only in the names, the folders and so on, for the PC."""
    if client.is_local:                 # every hit, month by month
        title = tr("Søk: {query}", query=", ".join(filter(None, (query, told(wanted or {})))))
        return timeline_view(client, title, by=by, kind=kind, query=query, where=where, **filters | local_fields(wanted or {}))
    assets: list[Asset] = []
    page: int | None = 1
    while page and len(assets) < limit:
        result = client.search("" if written or described else query, smart, page, config.SEARCH_PAGE,
                               **({"ocr" if written else "description": query} if query and (written or described) else {})
                               | _order(client, NEWEST if smart else by, kind) | fields(wanted or {}))
        assets += [asset_from_dto(d) for d in result["items"]]
        page = int(result["nextPage"]) if result.get("nextPage") else None
        if smart:                       # ranked by likeness: later pages are mostly noise
            break
    title = tr("Søk: {query}", query=", ".join(filter(None, (query, told(wanted or {})))) or tr("alt"))
    if page and not smart:
        title += tr(" (de {n} første)", n=len(assets))
    return View(title, [Section(title, len(assets), assets=assets)] if assets else [], ranked=smart)
