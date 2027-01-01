import time
import urllib.error
import urllib.request
from threading import Event

import httpx
import pytest

from core import transfer
from core.api import ImmichClient, ReadOnlyError
from core.video import VideoRelay

UID = "00000000-0000-0000-0000-000000000001"


def _chunked(chunks: list[bytes]) -> httpx.SyncByteStream:
    """A response with no content-length, like a chunked one from a real server."""
    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            yield from chunks
    return Stream()


def client(handler, read_only=False):
    return ImmichClient("http://immich.test", "secret", read_only, httpx.MockTransport(handler))


def test_export_names_dates_and_collisions(tmp_path):
    def handler(req):
        if req.url.path.endswith("/original"):
            assert req.url.params["edited"] == "true"
            return httpx.Response(200, content=b"data")
        return httpx.Response(200, json={"originalFileName": "..\\..\\evil.jpg", "isEdited": False,
                                         "fileCreatedAt": "2020-01-02T03:04:05.000Z"})
    done, errors = transfer.export(client(handler, True), ["a", "b"], tmp_path, lambda *a: None, Event())
    assert (done, errors) == (2, [])
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == [".._.._evil (2).jpg", ".._.._evil.jpg"]
    assert (tmp_path / names[0]).stat().st_mtime == 1577934245


def test_export_reports_failure_and_leaves_no_partial_file(tmp_path):
    def handler(req):
        if req.url.path.endswith("/original"):
            return httpx.Response(404)
        return httpx.Response(200, json={"originalFileName": "a.jpg", "fileCreatedAt": "2020-01-02T03:04:05Z"})
    done, errors = transfer.export(client(handler), ["a"], tmp_path, lambda *a: None, Event())
    assert done == 0 and len(errors) == 1 and not list(tmp_path.iterdir())


def test_one_big_file_moves_the_bar_while_it_comes(tmp_path):
    big = b"x" * (2 * 1024 * 1024)

    def handler(req):
        if req.url.path.endswith("/original"):
            return httpx.Response(200, content=big, headers={"content-length": str(len(big))})
        return httpx.Response(200, json={"originalFileName": "big.mp4", "fileCreatedAt": "2020-01-02T03:04:05Z"})
    seen = []
    done, errors = transfer.export(client(handler), ["a"], tmp_path,
                                   lambda n, total, name, rate=0.0: seen.append(n), Event())
    assert done == 1 and not errors and (tmp_path / "big.mp4").read_bytes() == big
    assert seen[0] == 0 and seen[-1] == 1               # it starts at the top and ends whole
    assert len(seen) > 2 and any(n != int(n) for n in seen)   # and it moved within the file, not just at the end


def test_a_download_says_how_fast_it_goes(tmp_path):
    """The reports along the way carry the speed, so the dialog can say how fast the file comes."""
    big = b"x" * (1 << 20)
    chunks = [big[i:i + 64 * 1024] for i in range(0, len(big), 64 * 1024)]

    class Slow(httpx.SyncByteStream):
        def __iter__(self):
            for chunk in chunks:
                time.sleep(0.005)
                yield chunk

    def handler(req):
        if req.url.path.endswith("/original"):
            return httpx.Response(200, stream=Slow(), headers={"content-length": str(len(big))})
        return httpx.Response(200, json={"originalFileName": "big.mp4", "fileCreatedAt": "2020-01-02T03:04:05Z"})
    seen = []
    done, errors = transfer.export(client(handler), ["a"], tmp_path,
                                   lambda n, total, name, rate=0.0: seen.append(rate), Event())
    assert done == 1 and not errors
    assert seen[0] == 0.0                              # nothing to compare the first report against
    assert max(seen[1:]) > 0                          # and after that it says how fast it goes


def test_a_chunked_download_without_a_length_still_ends_whole(tmp_path):
    big = b"x" * (2 * 1024 * 1024)

    def handler(req):
        if req.url.path.endswith("/original"):
            chunks = [big[i:i + 4096] for i in range(0, len(big), 4096)]
            return httpx.Response(200, stream=_chunked(chunks))
        return httpx.Response(200, json={"originalFileName": "big.mp4", "fileCreatedAt": "2020-01-02T03:04:05Z"})
    seen = []
    done, errors = transfer.export(client(handler), ["a"], tmp_path,
                                   lambda n, total, name: seen.append(n), Event())
    assert done == 1 and not errors and (tmp_path / "big.mp4").read_bytes() == big
    assert seen == [0, 1]                              # no size: the bar jumps straight to the end, never past it


def test_one_big_upload_moves_the_bar_while_it_goes(tmp_path):
    big = b"x" * (2 * 1024 * 1024)
    f = tmp_path / "big.mp4"
    f.write_bytes(big)
    seen = []

    def handler(req):
        req.read()
        return httpx.Response(200, json={"id": "x", "status": "created"})
    assert transfer.send(client(handler), f, got=lambda d, t: seen.append((d, t))) == ("new", "x")
    assert seen[-1] == (len(big), len(big)) and len(seen) > 2   # whole at the end, and reports along the way
    assert any(d != t for d, t in seen)


def test_upload(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"one")
    (tmp_path / "b.txt").write_bytes(b"no")
    seen = []

    def handler(req):
        body = req.read()
        if req.method == "GET":
            return httpx.Response(200, json={"isTrashed": False})
        seen.append((req.method, req.url.path, req.headers["x-immich-checksum"]))
        assert b'name="assetData"; filename="a.jpg"' in body and b"fileCreatedAt" in body
        return httpx.Response(200, json={"id": "x", "status": "duplicate"})
    files = transfer.find_media([str(tmp_path)], {".jpg"})
    assert [p.name for p in files] == ["a.jpg"]
    assert transfer.send(client(handler), files[0]) == ("known", "x")
    assert seen == [("POST", "/api/assets", "fe05bcdcdc4928012781a5f1a2a77cbb5398e106")]
    with pytest.raises(ReadOnlyError):
        transfer.send(client(handler, True), files[0])
    assert len(seen) == 1 and (tmp_path / "a.jpg").read_bytes() == b"one"


@pytest.mark.parametrize("answer, wanted", (([{"id": "x", "success": True}], "new"),
                                            ([{"id": "x", "success": False, "error": "duplicate"}], "new"),
                                            ([{"id": "x", "success": False, "error": "no_permission"}], None)))
def test_upload_to_an_album(tmp_path, answer, wanted):
    (tmp_path / "a.jpg").write_bytes(b"one")

    def handler(req):
        if req.url.path.endswith("/albums/al/assets"):
            return httpx.Response(200, json=answer)
        return httpx.Response(201, json={"id": "x", "status": "created"})
    if wanted:
        assert transfer.send(client(handler), tmp_path / "a.jpg", "al") == (wanted, "x")
    else:
        with pytest.raises(ValueError, match="ikke i albumet"):
            transfer.send(client(handler), tmp_path / "a.jpg", "al")


@pytest.mark.parametrize("name,safe", [("a/b.jpg", "a_b.jpg"), ("CON.jpg", "_CON.jpg"), ("..", "bilde")])
def test_safe_name(name, safe):
    assert transfer.safe_name(name) == safe


def test_video_relay_adds_key_and_needs_the_secret_address():
    def handler(req):
        assert req.headers["x-api-key"] == "secret" and req.headers["range"] == "bytes=0-3"
        return httpx.Response(206, content=iter([b"film"]),
                              headers={"content-range": "bytes 0-3/9", "content-length": "4"})
    relay = VideoRelay(client(handler, True))
    try:
        url = relay.url(UID)
        assert "secret" not in url and url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-3"})) as r:
            assert r.status == 206 and r.read() == b"film"
        base = url.rsplit("/", 2)[0]
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/wrong/{UID}")
    finally:
        relay.close()
