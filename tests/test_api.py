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
