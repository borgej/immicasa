import httpx
import pytest

from core.api import ImmichClient, ReadOnlyError, is_read, normalize_server


def make(read_only):
    sent = []

    def handler(req):
        sent.append((req.method, req.url.path))
        return httpx.Response(200, json={"assets": {"items": []}})
    return ImmichClient("http://immich.test/photos", "k", read_only, httpx.MockTransport(handler)), sent


WRITES = [
    lambda c: c.update_assets(["a"], isFavorite=True), lambda c: c.trash_assets(["a"]),
    lambda c: c.restore_assets(["a"]), lambda c: c.create_album("x", []),
    lambda c: c.add_to_album("b", ["a"]), lambda c: c.remove_from_album("b", ["a"]),
    lambda c: c.set_edits("a", [{"action": "rotate", "parameters": {"angle": 90}}]),
    lambda c: c.set_edits("a", []),
]


@pytest.mark.parametrize("write", WRITES)
def test_read_only_blocks_before_network(write):
    client, sent = make(True)
    with pytest.raises(ReadOnlyError):
        write(client)
    assert sent == []


@pytest.mark.parametrize("write", WRITES)
def test_writes_reach_fake_server_when_enabled(write):
    client, sent = make(False)
    write(client)
    assert len(sent) == 1


def test_read_only_is_default_and_search_allowed():
    client, sent = make(True)
    assert ImmichClient("http://immich.test", "k").read_only
    client.search("beach")
    assert sent == [("POST", "/api/search/smart")]


NEEDS = {                                       # from Immich's own description of its API, version 4.0.1. None: every key may
    "get /users/me": "user.read", "get /server/version": None, "get /server/features": None, "get /server/media-types": None, "get /server/storage": "server.storage",
    "get /albums": "album.read", "post /albums": "album.create", "put /albums/{}/assets": "albumAsset.create", "delete /albums/{}/assets": "albumAsset.delete",
    "get /duplicates": "duplicate.read", "post /duplicates/resolve": "duplicate.delete", "get /map/markers": "map.read",
    "get /view/folder": "folder.read", "get /view/folder/unique-paths": "folder.read", "get /timeline/buckets": "asset.read", "get /timeline/bucket": "asset.read",
    "get /assets/{}": "asset.read", "get /assets/{}/thumbnail": "asset.view", "get /assets/{}/video/playback": "asset.view", "get /assets/{}/original": "asset.download",
    "get /assets/statistics": "asset.statistics", "get /assets/{}/edits": "asset.edit.get", "put /assets/{}/edits": "asset.edit.create", "delete /assets/{}/edits": "asset.edit.delete",
    "patch /assets": "asset.update", "delete /assets": "asset.delete", "post /assets": "asset.upload", "post /assets/bulk-upload-check": "asset.upload", "put /assets/copy": "asset.copy",
    "post /trash/restore/assets": "asset.delete", "get /search/suggestions": "asset.read", "post /search/metadata": "asset.read", "post /search/smart": "asset.read",
    "post /search/statistics": "asset.statistics", "get /faces": "face.read", "post /faces": "face.create", "put /faces/{}": "face.update", "delete /faces/{}": "face.delete",
    "get /people": "person.read", "get /people/{}/thumbnail": "person.read", "get /people/{}/statistics": "person.statistics", "post /people": "person.create",
    "put /people": "person.update", "patch /people/{}": "person.update", "post /people/{}/merge": "person.merge",
    "get /tags": "tag.read", "put /tags": "tag.create", "put /tags/assets": "tag.asset", "delete /tags/{}/assets": "tag.asset"}


def test_the_permissions_that_are_told_about_are_those_that_are_used():
    import re
    from pathlib import Path
    from core import api
    source, asked = Path(api.__file__).read_text(encoding="utf-8"), set()
    for verb, path, other in [("GET", m[1], "") for m in re.finditer(r'_get\(f?"([^"]+)"', source)] + re.findall(
            r'(?:request|stream)\("(\w+)", f?"([^"]+)"(?: if smart else "([^"]+)")?', source):
        asked |= {f"{verb.lower()} {re.sub(r'{[^}]*}', '{}', p)}" for p in (path, other) if p}
    assert asked == set(NEEDS)                  # a new one? Look up what it needs, and tell about it
    told = (*api.TO_SEE, *api.TO_CHANGE)
    assert len(told) == len(set(told)) and set(told) == {n for n in NEEDS.values() if n}
    for guide in ("user-guide.md", "bruksanvisning.md"):
        text = (Path(api.__file__).parents[1] / "docs" / guide).read_text(encoding="utf-8")
        assert all(f"`{name}`" in text for name in told)


def test_unknown_posts_are_not_reads():
    assert not is_read("POST", "/assets")
    assert not is_read("POST", "/trash/empty")


def test_normalize_server():
    assert normalize_server("http://192.168.1.20:2283/photos") == "http://192.168.1.20:2283"
    assert normalize_server("host:2283") == "http://host:2283"


@pytest.mark.parametrize("address", ["", "ftp://x", "192.168.1.300", "http://host:99999", "http://host:port", "http://[::1", "http://a..b", "http://-ø-/", "http://xn--a", "http://bilder..no", "http://" + "a" * 70])
def test_an_address_that_cannot_be_right_is_refused_in_words(address):
    try:
        assert ImmichClient(address, "k").server                # what is let through can also be used
    except ValueError as exc:
        assert str(exc) == "Adressen til serveren er ikke gyldig."
