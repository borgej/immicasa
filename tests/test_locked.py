"""The locked folder in Immich, and the mark for whether the server answers. Against a pretend server."""

import json

import httpx
import pytest

from core.api import ImmichError, NoAnswer
from core.locked import Locked, WrongPin
from tests.test_ui import app, pick, win  # noqa: F401
from ui import window as window_module
from ui.locked import Door, LockedWindow
from ui.render import QImage
from ui.shell import packed


class Vault:
    def __init__(self):
        self.asked, self.open, self.pin, self.inside, self.out = [], False, True, ["a", "b"], False

    def __call__(self, req):
        path, body = req.url.path.removeprefix("/api"), json.loads(req.content or b"{}")
        self.asked.append((req.method, path))
        assert "x-api-key" not in req.headers
        if path == "/auth/login":
            good = body == {"email": "me@example.com", "password": "secret"}
            return httpx.Response(201, json={"accessToken": "t"}) if good else httpx.Response(401, json={"message": "Incorrect email or password"})
        assert req.headers["authorization"] == "Bearer t"
        if path == "/auth/status" and self.out:
            return httpx.Response(401, json={"message": "Invalid user token"})
        if path == "/auth/status":
            return httpx.Response(200, json={"pinCode": self.pin})
        if path == "/auth/session/unlock":
            self.open = body["pinCode"] == "246802"
            return httpx.Response(204) if self.open else httpx.Response(400, json={"message": "Wrong PIN code"})
        if path in ("/auth/session/lock", "/auth/logout"):
            self.open = False
            return httpx.Response(200, json={})
        if not self.open:
            return httpx.Response(401, json={"message": "Elevated permission is required"})
        if path == "/timeline/buckets":
            return httpx.Response(200, json=[{"timeBucket": "2024-07-01", "count": len(self.inside)}] if self.inside else [])
        if path == "/timeline/bucket":
            n = len(self.inside)
            return httpx.Response(200, json={"id": self.inside, "isImage": [True] * n, "ratio": [1.5] * n, "isFavorite": [False] * n, "isTrashed": [False] * n,
                                             "fileCreatedAt": ["2024-07-14T12:00:00.000Z"] * n, "localOffsetHours": [0] * n, "thumbhash": [None] * n,
                                             "duration": [None] * n, "ownerId": ["me"] * n, "visibility": ["locked"] * n})
        if path == "/assets":
            assert body["visibility"] == "timeline"
            self.inside = [i for i in self.inside if i not in body["ids"]]
            return httpx.Response(204)
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(0x3366aa)
        return httpx.Response(200, content=packed(image, "JPG", 90))


@pytest.fixture
def vault():
    return Vault()


def locked(vault) -> Locked:
    return Locked("http://immich.test", httpx.MockTransport(vault))


def opened(vault) -> Locked:
    c = locked(vault)
    c.login("me@example.com", "secret")
    c.unlock("246802")
    return c


def test_the_login_and_the_code(vault):
    c = locked(vault)
    with pytest.raises(ImmichError, match="passord"):
        c.login("me@example.com", "wrong")
    assert not c.logged_in
    c.login("me@example.com", "secret")
    with pytest.raises(WrongPin):
        c.unlock("000000")
    c.unlock("246802")
    assert [a.id for s in c.view().sections for a in s.assets] == ["a", "b"]
    c.lock()
    with pytest.raises(ImmichError) as told:
        c.view()
    assert told.value.status == 401
    vault.pin = False
    with pytest.raises(ImmichError, match="nettleseren"):
        c.unlock("246802")
    c.leave()
    assert vault.asked[-1] == ("POST", "/auth/logout") and not c.logged_in


def test_the_door_forgets_what_is_typed(win, vault):  # noqa: F811
    door = Door(win, locked(vault), win.tasks)
    door.pin.setText("246802")
    door._try()
    assert "Fyll" in door.problem.text() and not vault.asked
    door.email.setText("me@example.com")
    door.password.setText("secret")
    door.pin.setText("111111")
    door._try()
    win.until(lambda: "PIN" in door.problem.text())
    assert door.ok.isEnabled() and door.pin.text() == ""
    door.pin.setText("246802")
    door._try()
    win.until(lambda: door.result() == 1)
    assert door.password.text() == "" and door.pin.text() == ""
    assert "secret" not in "".join(p.read_text("utf-8", "ignore") for p in window_module.settings.data_dir().rglob("*.json"))
    again = Door(win, door.client, win.tasks)                              # logged in: only the code
    assert again.email.isHidden() and again.password.isHidden() and not again.pin.isHidden()


def test_nothing_from_the_folder_reaches_the_disk(win, vault, monkeypatch):  # noqa: F811
    monkeypatch.setattr("tempfile.NamedTemporaryFile", lambda *_a, **_k: pytest.fail("on the disk"))
    files = lambda: {p.name for p in window_module.settings.data_dir().rglob("*") if p.is_file()}
    w = LockedWindow(win, opened(vault), win.tasks, 160)
    w.setAttribute(window_module.Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    win.until(lambda: len(w.box.loaded_assets()) == 2 and w.thumbs.get(w.box.loaded_assets()[0].cache_key))
    a, b = w.box.loaded_assets()
    w._open(a)
    win.until(lambda: not w.picture.image.isNull() and ("GET", "/assets/a/thumbnail") in vault.asked)
    w._step(1)
    assert w.asset.id == "b"
    w._take_out()
    win.until(lambda: len(w.box.loaded_assets()) == 1)
    assert w.changed and vault.inside == ["a"] and w.asset is None
    inside = {a.cache_key, b.cache_key}
    win.until(files)                                            # those from the main window are kept
    assert not inside & files() and not inside & set(win.thumbs._memory) and not any("tmp" in f for f in files() if f.startswith((a.id + "-", b.id + "-")))
    vault.open = False                                          # Immich locks it by itself
    w._open(w.box.loaded_assets()[0])
    win.until(lambda: not w.isVisible())
    assert w.expired


def test_putting_pictures_in_leaves_nothing_behind(win):  # noqa: F811
    win._toggle_read_only(False)
    a, *_ = win.box.loaded_assets()
    win.until(lambda: win.thumbs.get(a.cache_key))
    pick(win, a.id)
    sent = []
    win.client.update_assets = lambda ids, **c: sent.append((ids, c))
    win.lock_away()
    win.until(lambda: a.id not in [x.id for x in win.box.loaded_assets()])
    assert (win.thumbs._dir / "zz").parent.exists() and not list((win.thumbs._dir / a.id[:2]).glob(a.id + "-*"))
    assert sent == [([a.id], {"visibility": "locked"})]
    assert win.thumbs.get(a.cache_key) is None and not (win.thumbs._dir / a.cache_key[:2] / a.cache_key).exists()


def test_the_mark_tells_whether_the_server_answers(win, monkeypatch):  # noqa: F811
    b = win.switch.buttons["immich"]
    win.until(lambda: b.there is True)
    monkeypatch.setattr(window_module, "answers", lambda _s: False)
    win._ask_contact()
    win.until(lambda: b.there is False)
    assert "ikke kontakt" in b.toolTip() and b.accessibleDescription() == b.toolTip()
    win._key_refused = True                                     # it is there, but does not let us in
    monkeypatch.setattr(window_module, "answers", lambda _s: True)
    win._ask_contact()
    win.until(lambda: not win.tasks.pool.activeThreadCount())
    assert b.there is False
    win.immich, win.conf["server"] = None, ""
    win._ask_contact()
    assert b.there is None


def test_a_login_that_is_no_longer_valid_can_be_renewed(win, vault):  # noqa: F811
    c = opened(vault)
    door = Door(win, c, win.tasks)
    vault.out = True
    door.pin.setText("246802")
    door._try()
    win.until(lambda: "på nytt" in door.problem.text())
    assert not c.logged_in and not door.email.isHidden() and not door.password.isHidden()


def test_cancelling_while_it_opens_locks_it_again(win, vault):  # noqa: F811
    c = opened(vault)
    door = Door(win, c, win.tasks)
    door.pin.setText("246802")
    door._try()
    door.reject()
    door.deleteLater()
    win.until(lambda: ("POST", "/auth/session/lock") in vault.asked)
    assert not vault.open


def test_read_only_holds_in_the_folder_too(win, vault):  # noqa: F811
    w = LockedWindow(win, opened(vault), win.tasks, 160, read_only=True)
    win.until(lambda: len(w.box.loaded_assets()) == 2)
    w.box.select_all()
    w._take_out()
    assert not w.b_out.isEnabled() and ("PATCH", "/assets") not in vault.asked
    w.reject()


def test_another_account_does_not_get_the_login(win, vault):  # noqa: F811
    win.locked_client = c = opened(vault)
    win._adopt(win.immich, *win._server)
    assert win.locked_client is c
    win._adopt(win.immich, win._server[0], "another key")
    assert win.locked_client is None
    win.until(lambda: not c.logged_in)


def test_pictures_are_read_in_memory_by_many_at_once(app):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor

    from ui.render import in_memory, unpacked
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(0x3366aa)
    kinds = [packed(image, k, 90) for k in ("JPG", "PNG", "WEBP")]
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda n: (in_memory if n % 3 else unpacked)(kinds[n % len(kinds)] if n % 2 else kinds[0]), range(900)))
    assert all((i.width(), i.height()) == (300, 200) for i in found)
    assert in_memory(b"").isNull() and in_memory(b"nothing").isNull()
