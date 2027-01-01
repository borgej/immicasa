"""Immich 4.x REST client. Qt-free and safe to share between threads.

Every request goes through `ImmichClient.request`, which enforces read-only
mode: anything that is not a known read is refused before it reaches the network.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from core.language import tr
from core import config

# Immich uses POST for searches because the query is a JSON body. They change nothing.
# What an API key must be allowed to in Immich for everything here to work: to see the pictures, and to change something there.
# tests/test_api.py knows which request needs which.
TO_SEE = ("album.read", "asset.download", "asset.edit.get", "asset.read", "asset.statistics", "asset.view", "duplicate.read", "face.read", "folder.read",
          "map.read", "person.read", "person.statistics", "server.storage", "tag.read", "user.read")
TO_CHANGE = ("album.create", "albumAsset.create", "albumAsset.delete", "asset.copy", "asset.delete", "asset.edit.create", "asset.edit.delete", "asset.update",
             "asset.upload", "duplicate.delete", "face.create", "face.delete", "face.update", "person.create", "person.merge", "person.update",
             "tag.asset", "tag.create")
READ_ONLY_POSTS = frozenset({"/search/metadata", "/search/smart", "/search/statistics",
                             "/assets/bulk-upload-check"})     # only tells which files it has


class ImmichError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class ReadOnlyError(ImmichError):
    pass


class NoAnswer(ImmichError):
    """The server is not there, or too slow."""


def taken(info: dict) -> str:
    """When the picture was taken according to Immich, as local time with its distance from UTC."""
    utc = (info.get("exifInfo") or {}).get("dateTimeOriginal") or info["fileCreatedAt"]
    utc = datetime.fromisoformat(utc).replace(tzinfo=None)
    local = datetime.fromisoformat(info["localDateTime"]).replace(tzinfo=None)
    minutes = round((local - utc).total_seconds() / 60)
    if abs(minutes) > 14 * 60:                  # not a time zone
        local, minutes = utc, 0
    return local.replace(tzinfo=timezone(timedelta(minutes=minutes))).isoformat(timespec="milliseconds")


def _unreachable(exc: httpx.HTTPError) -> ImmichError:
    return NoAnswer(tr("Serveren brukte for lang tid på å svare.") if isinstance(exc, httpx.TimeoutException) else
                    tr("Får ikke kontakt med serveren."))


def _refused(status: int, detail: str = "") -> ImmichError:
    """detail: what Immich itself says, in English."""
    text = {401: tr("Serveren godtar ikke API-nøkkelen"), 403: tr("API-nøkkelen har ikke lov til dette")}.get(
        status, tr("Serveren sa nei") if status < 500 else tr("Det skjedde en feil på serveren"))
    return ImmichError(f"{text} ({detail or f'HTTP {status}'}).", status)


def answers(server: str) -> bool:
    """Whether there is an Immich server there now. Anyone may ask that, so no key is sent."""
    try:
        return httpx.get(server + "/api/server/ping", timeout=config.CONTACT_WAIT_S).json().get("res") == "pong"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError as exc:                   # a web page, from a router or from a login in front of the server
        raise ImmichError(tr("Adressen svarer, men det er ikke Immich.")) from exc


def is_key(text: str) -> bool:
    """Whether it can be sent at all. A shortened copy often has a character that cannot."""
    return bool(text) and text.isascii() and text.isprintable() and " " not in text


def normalize_server(url: str) -> str:
    """'http://host:8283/photos' (as copied from the browser) -> 'http://host:8283'."""
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError
        server = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        httpx.URL(server).host.encode("idna")   # stricter, also about the port and letters other than a to z
    except (ValueError, httpx.InvalidURL):      # UnicodeError is a ValueError too
        raise ValueError(tr("Adressen til serveren er ikke gyldig.")) from None
    return server


def is_read(method: str, path: str) -> bool:
    method = method.upper()
    return method == "GET" or (method == "POST" and path in READ_ONLY_POSTS)


class ImmichClient:
    is_local = False

    def __init__(self, server: str, api_key: str, read_only: bool = True,
                 transport: httpx.BaseTransport | None = None):
        self.server = normalize_server(server)
        self.read_only = read_only
        # Redirects stay off: following one could hand the API key to another host.
        self._http = httpx.Client(
            base_url=self.server + "/api", headers={"x-api-key": api_key}, follow_redirects=False,
            timeout=httpx.Timeout(config.READ_TIMEOUT, connect=config.CONNECT_TIMEOUT), transport=transport,
            limits=httpx.Limits(max_connections=config.MAX_CONNECTIONS))

    def close(self) -> None:
        self._http.close()

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if self.read_only and not is_read(method, path):
            raise ReadOnlyError(tr("Skrivebeskyttet: ingenting ble endret."))
        try:
            r = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise _unreachable(exc) from exc
        if not r.is_success:
            try:
                detail = r.json().get("message", "")
            except (ValueError, AttributeError):
                detail = ""
            if isinstance(detail, list):
                detail = "; ".join(map(str, detail))
            raise _refused(r.status_code, detail)
        return r

    def _get(self, path: str, **params: Any) -> Any:
        clean = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items() if v is not None}
        return _json(self.request("GET", path, params=clean))

    # ---- reads
    def me(self) -> dict:
        me = self._get("/users/me")
        if not isinstance(me, dict) or "id" not in me:
            raise ImmichError(tr("Adressen svarer, men det er ikke Immich."))
        return me

    def version(self) -> dict: return self._get("/server/version")
    def albums(self) -> list[dict]: return self._get("/albums")
    def features(self) -> dict: return self._get("/server/features")

    def duplicates(self) -> list[dict]:
        """A read, but Immich tidies up on the way: a picture left alone in its group loses its duplicate mark."""
        return self._get("/duplicates")

    def folder_tree(self) -> list[dict]: return []        # only the library on the PC has one

    def tags(self) -> list[dict]: return self._get("/tags")
    def folders(self) -> list[str]: return self._get("/view/folder/unique-paths")
    def folder(self, path: str) -> list[dict]: return self._get("/view/folder", path=path)
    def asset(self, asset_id: str) -> dict: return self._get(f"/assets/{asset_id}")
    def faces(self, asset_id: str) -> list[dict]: return self._get("/faces", id=asset_id)
    def edits(self, asset_id: str) -> list[dict]: return self._get(f"/assets/{asset_id}/edits")["edits"]
    def videos(self) -> int | None:
        return self._get("/assets/statistics", visibility="timeline").get("videos")

    def towns(self) -> list[dict]:
        """country, city and count, for all pictures that have a place."""
        found = Counter((m.get("country") or "", m["city"]) for m in self.markers() if m.get("city"))
        return [{"country": country, "city": city, "count": n} for (country, city), n in found.items()]

    def cameras(self) -> list[dict]:
        """make and model. Immich does not say how many pictures each has."""
        ask = lambda **about: [x for x in self._get("/search/suggestions", includeNull=True, **about) if x]     # refused without includeNull
        makes = ask(type="camera-make")
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            models = list(pool.map(lambda make: ask(type="camera-model", make=make), makes))
        return [{"make": make, "model": model, "count": None} for make, some in zip(makes, models) for model in some or [""]]

    def suggestions(self, kind: str, **about: str) -> list[str]:
        """The places or cameras there are. about: only those within this one."""
        return [x for x in self._get("/search/suggestions", type=kind, includeNull=True, **about) if x]

    def storage(self) -> tuple[int, int | None] | None:
        """Used, and how much there is room for: that which belongs to the user, or the disk for whoever runs the server."""
        me = self.me()
        if me.get("quotaSizeInBytes") is None and me.get("isAdmin"):
            disk = self._get("/server/storage")
            return disk["diskUseRaw"], disk["diskSizeRaw"]
        used = me.get("quotaUsageInBytes")
        return None if used is None else (used, me.get("quotaSizeInBytes"))

    def markers(self) -> list[dict]: return self._get("/map/markers")
    def located(self) -> list[tuple[str, float, float, str]]:
        """Id, place and a name for the thumbnail. Immich does not say when they changed, or when they were taken."""
        return [(m["id"], m["lat"], m["lon"], "map-" + m["id"]) for m in self.markers() if m["lat"] or m["lon"]]

    def buckets(self, **filters: Any) -> list[dict]: return self._get("/timeline/buckets", **filters)

    def bucket(self, time_bucket: str, **filters: Any) -> dict:
        return self._get("/timeline/bucket", timeBucket=time_bucket, **filters)

    def people(self, hidden: bool = False) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            data = self._get("/people", page=page, size=500, withHidden=str(hidden).lower())
            out += data["people"]
            if not data.get("hasNextPage"):
                return out
            page += 1

    hidden: tuple[str, ...] = ()                # names that are left out of the timeline: see core/library.py

    def search(self, query: str, smart: bool = True, page: int = 1, size: int = config.SEARCH_PAGE, **filters: Any) -> dict:
        body = {"page": page, "size": size, **filters}
        if smart:
            body |= {"query": query} if query else {}           # not when it is like another picture: queryAssetId
        elif query:
            body["originalFileName"] = query
        found = self.request("POST", "/search/smart" if smart else "/search/metadata", json=body)
        return _json(found)["assets"]

    def thumbnail(self, asset_id: str, size: str = "thumbnail", edited: bool = True) -> bytes:
        """The server leaves out the user's edits unless asked for them."""
        return self.request("GET", f"/assets/{asset_id}/thumbnail",
                            params={"size": size, "edited": str(edited).lower()}).content

    def original(self, asset_id: str) -> bytes:
        """The file as it was uploaded, without edits."""
        return self.request("GET", f"/assets/{asset_id}/original", params={"edited": "false"},
                            timeout=httpx.Timeout(config.UPLOAD_TIMEOUT, connect=config.CONNECT_TIMEOUT)).content

    def person_count(self, person_id: str) -> int: return self._get(f"/people/{person_id}/statistics")["assets"]

    def kind_counts(self, person_ids: list[str], kind: str) -> dict[str, int]:
        """How many pictures ("image"), or videos ("video"), there are of each of them."""
        def one(ident: str) -> int:
            return self.request("POST", "/search/statistics", json={"personIds": [ident], "type": kind.upper(), "visibility": "timeline"}).json()["total"]
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            return dict(zip(person_ids, pool.map(one, person_ids)))

    def media_types(self) -> set[str]:
        d = self._get("/server/media-types")
        return {x.lower() for x in d["image"] + d["video"]}

    def has(self, sums: dict[str, str]) -> dict[str, bool]:
        """sums: SHA-1 by any name. Those Immich has, and whether each lies in its trash."""
        if not sums:
            return {}
        found = self.request("POST", "/assets/bulk-upload-check", json={"assets": [{"id": name, "checksum": sha} for name, sha in sums.items()]})
        return {r["id"]: bool(r.get("isTrashed")) for r in _json(found)["results"]
                if r["action"] == "reject" and r.get("reason") == "duplicate"}

    def edited_suffix(self, asset_id: str) -> str:
        """File type of the edited version, e.g. '.jpg' for an edited HEIC."""
        with self._http.stream("GET", f"/assets/{asset_id}/original", params={"edited": "true"}) as r:
            kind = r.headers.get("content-type", "").split(";")[0]
        return {"image/jpeg": ".jpg", "image/webp": ".webp", "image/png": ".png"}.get(kind, "")

    def download(self, asset_id: str, path, cancel, got=None) -> bool:
        """Stream the full picture to `path`. False if cancelled.
        got(here, whole) tells how much has come while it comes, so a single big file can move the bar too."""
        try:
            with self._http.stream("GET", f"/assets/{asset_id}/original", params={"edited": "true"}) as r:
                if not r.is_success:
                    raise _refused(r.status_code)
                whole = int(r.headers.get("content-length") or 0)
                step = whole // 64 or 512 * 1024          # about 64 reports over the whole file, not one per chunk
                here, nxt = 0, step
                with open(path, "wb") as out:
                    for chunk in r.iter_bytes(512 * 1024):
                        if cancel.is_set():
                            return False
                        out.write(chunk)
                        here += len(chunk)
                        if got and whole and here >= nxt:
                            got(here, whole)
                            nxt = here + step
                if got and whole and here >= whole:
                    got(whole, whole)
                return True
        except httpx.HTTPError as exc:
            raise _unreachable(exc) from exc

    def stream_video(self, asset_id: str, headers: dict):
        return self._http.stream("GET", f"/assets/{asset_id}/video/playback", headers=headers)

    def person_thumbnail(self, person_id: str) -> bytes:
        return self.request("GET", f"/people/{person_id}/thumbnail").content

    # ---- writes (refused in read-only mode)
    def update_assets(self, ids: list[str], **changes: Any) -> None:
        self.request("PATCH", "/assets", json={"ids": ids, **changes})

    def places_of(self, ids: list[str]) -> dict[str, tuple[float, float] | None]:
        def one(ident: str) -> tuple[float, float] | None:
            x = self.asset(ident).get("exifInfo") or {}
            lat, lon = x.get("latitude"), x.get("longitude")
            return None if lat is None or lon is None else (lat, lon)
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            return dict(zip(ids, pool.map(one, ids)))

    def put_places(self, places: dict[str, tuple[float, float] | None]) -> None:
        """Those with None are left alone: Immich can move a picture, but not take its place away."""
        together: dict[tuple, list[str]] = {}
        for ident, spot in places.items():
            if spot:
                together.setdefault(spot, []).append(ident)
        for (lat, lon), ids in together.items():
            self.update_assets(ids, latitude=lat, longitude=lon)

    def moments_of(self, ids: list[str]) -> dict[str, str]:
        """When these were taken, in local time with its distance from UTC."""
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            return dict(zip(ids, pool.map(lambda i: taken(self.asset(i)), ids)))

    def put_moments(self, moments: dict[str, str]) -> None:
        """Immich keeps them beside the files, which are not changed. It lists the pictures by the new time a little later: that
        is waited for, but not for long. All of them at once, so the waiting does not add up."""
        together: dict[str, list[str]] = {}
        for ident, moment in moments.items():
            together.setdefault(moment, []).append(ident)
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            for _done in pool.map(lambda m: self.update_assets(together[m], dateTimeOriginal=m), together):
                pass
        end = time.monotonic() + config.DRAWN_WAIT

        def settled(ident: str, moment: str) -> None:
            while self.asset(ident)["localDateTime"][:19] != moment[:19] and time.monotonic() < end:
                time.sleep(config.DRAWN_ASK)
        with contextlib.suppress(ImmichError):  # they are changed, whatever happens now
            with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
                list(pool.map(lambda pair: settled(*pair), moments.items()))

    def trash_assets(self, ids: list[str]) -> None:
        self.request("DELETE", "/assets", json={"ids": ids, "force": False})

    def restore_assets(self, ids: list[str]) -> None:
        self.request("POST", "/trash/restore/assets", json={"ids": ids})

    def resolve_duplicates(self, groups: list[tuple[str, list[str], list[str]]]) -> list[dict]:
        """groups: (id, keep, trash). With one kept, Immich gives it the albums, star and tags of the others."""
        return self.request("POST", "/duplicates/resolve", json={"groups": [
            {"duplicateId": i, "keepAssetIds": keep, "trashAssetIds": trash} for i, keep, trash in groups]}).json()

    def create_album(self, name: str, ids: list[str]) -> dict:
        return self.request("POST", "/albums", json={"albumName": name, "assetIds": ids}).json()

    def add_to_album(self, album_id: str, ids: list[str]) -> list[dict]:
        return self.request("PUT", f"/albums/{album_id}/assets", json={"ids": ids}).json()

    def remove_from_album(self, album_id: str, ids: list[str]) -> list[dict]:
        return self.request("DELETE", f"/albums/{album_id}/assets", json={"ids": ids}).json()

    def set_edits(self, asset_id: str, edits: list[dict]) -> None:
        if edits:
            self.request("PUT", f"/assets/{asset_id}/edits", json={"edits": edits})
        else:
            self.request("DELETE", f"/assets/{asset_id}/edits")

    def upload_asset(self, name: str, fh, mime: str, created: str, sha1: str, sidecar: bytes | None = None) -> dict:
        files = {"assetData": (name, fh, mime)}
        said = {"fileCreatedAt": created, "fileModifiedAt": created}
        if not sidecar:
            said["filename"] = name             # Immich 4 takes this as the name of the sidecar as well, and then refuses it
        if sidecar:
            files["sidecarData"] = (name + ".xmp", sidecar, "application/xml")
        return self.request("POST", "/assets", headers={"x-immich-checksum": sha1},
                            data=said,
                            files=files,
                            timeout=httpx.Timeout(config.UPLOAD_TIMEOUT, connect=config.CONNECT_TIMEOUT)).json()

    def store_copy(self, info: dict, name: str, data: bytes, mime: str) -> tuple[str, bool]:
        """An edited copy of the picture `info`. Returns its id, and whether Immich had the same copy already."""
        new = self.upload_asset(name, io.BytesIO(data), mime, info["fileCreatedAt"], hashlib.sha1(data).hexdigest())
        return new["id"], new.get("status") == "duplicate"

    def copy_details(self, source: str, target: str, instead: bool = False) -> None:
        """Same albums and star. Not shared links, unless it takes the place of the other: an edited copy is not published by itself."""
        self.request("PUT", "/assets/copy", json={"sourceId": source, "targetId": target, "albums": True,
                     "favorite": True, "sharedLinks": instead, "stack": instead, "sidecar": False})

    def labels_of(self, ids: list[str]) -> dict[str, int]:
        """The labels on these pictures, and on how many of them each is. Several questions to the server at once."""
        with ThreadPoolExecutor(config.COLOUR_LOADERS) as pool:
            found: dict[str, int] = {}
            for tags in pool.map(lambda i: self.asset(i).get("tags") or [], ids):
                for tag in tags:
                    found[tag["value"]] = found.get(tag["value"], 0) + 1
        return found

    def change_labels(self, ids: list[str], add: list[str], remove: list[str]) -> None:
        if add:
            tags = self.request("PUT", "/tags", json={"tags": add}).json()
            self.request("PUT", "/tags/assets", json={"tagIds": [t["id"] for t in tags], "assetIds": ids})
        if remove:
            for tag in self.tags():
                if tag["value"] in remove:      # off these pictures; the label itself stays
                    self.request("DELETE", f"/tags/{tag['id']}/assets", json={"ids": ids})

    def create_person(self, name: str) -> str:
        return self.request("POST", "/people", json={"name": name}).json()["id"]

    def name_person(self, person_id: str, name: str) -> None:
        self.request("PATCH", f"/people/{person_id}", json={"name": name})

    def show_with(self, person_id: str, asset_id: str) -> None:
        """The person is shown with the face in this picture. Immich cuts it out in its own time."""
        self.request("PATCH", f"/people/{person_id}", json={"featureFaceAssetId": asset_id})

    def hide_persons(self, person_ids: list[str], hidden: bool = True) -> None:
        self._all_well(self.request("PUT", "/people", json={"people": [{"id": i, "isHidden": hidden} for i in person_ids]}))

    def join(self, person_id: str, other: str) -> None:
        """They are the same person: `other` stays, with all the pictures. It cannot be undone."""
        self._all_well(self.request("POST", f"/people/{other}/merge", json={"ids": [person_id]}))

    @staticmethod
    def _all_well(answer: httpx.Response) -> None:
        """Immich says yes to the whole, and no to each."""
        if not all(r.get("success", True) for r in answer.json() or []):
            raise ImmichError(tr("Immich kunne ikke endre alle personene."))

    def add_face(self, asset_id: str, person_id: str, box: tuple[int, int, int, int], size: tuple[int, int]) -> None:
        """box: x, y, width, height on the picture as shown (with edits), which is `size` pixels."""
        x, y, w, h = box
        self.request("POST", "/faces", json={"assetId": asset_id, "personId": person_id, "x": x, "y": y, "width": w,
                     "height": h, "imageWidth": size[0], "imageHeight": size[1]})

    def move_face(self, face_id: str, person_id: str) -> None:
        self.request("PUT", f"/faces/{person_id}", json={"id": face_id})

    def remove_face(self, face_id: str) -> None:
        self.request("DELETE", f"/faces/{face_id}", json={"force": False})
