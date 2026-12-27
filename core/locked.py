"""The locked folder in Immich. An API key may put pictures there, but not see them or take them out: that needs the user's own
login and PIN code. Neither is kept anywhere. The login lives as long as this object, and Immich locks again by itself after a while."""

from __future__ import annotations

import threading

import httpx

from core.api import ImmichClient, ImmichError
from core.language import tr
from core.library import Section, View, assets_from_bucket, month_title


class WrongPin(ImmichError):
    pass


class Locked(ImmichClient):
    def __init__(self, server: str, transport: httpx.BaseTransport | None = None):
        super().__init__(server, "", read_only=False, transport=transport)
        del self._http.headers["x-api-key"]
        self.logged_in, self._moving = False, threading.Lock()

    def login(self, email: str, password: str) -> None:
        try:
            said = self.request("POST", "/auth/login", json={"email": email, "password": password}).json()
        except ImmichError as exc:
            raise ImmichError(tr("Feil e-post eller passord."), exc.status) if exc.status in (400, 401) else exc from None
        self._http.headers["Authorization"] = "Bearer " + said["accessToken"]
        self._http.cookies.clear()
        self.logged_in = True

    def unlock(self, pin: str) -> None:
        try:
            has_code = self._get("/auth/status").get("pinCode")
        except ImmichError as exc:
            if exc.status == 401:               # logged out in Immich meanwhile
                self.logged_in = False
                self._http.headers.pop("Authorization", None)
                raise ImmichError(tr("Innloggingen gjelder ikke lenger. Logg inn på nytt."), 401) from None
            raise
        if not has_code:
            raise ImmichError(tr("Du har ikke laget en PIN-kode ennå. Åpne den låste mappen i Immich i nettleseren og lag en der."))
        try:
            self.request("POST", "/auth/session/unlock", json={"pinCode": pin})
        except ImmichError as exc:
            raise WrongPin(tr("Feil PIN-kode."), exc.status) if exc.status in (400, 401) else exc from None

    def view(self) -> View:
        months = [(b["timeBucket"], assets_from_bucket(self.bucket(b["timeBucket"], visibility="locked"))) for b in self.buckets(visibility="locked")]
        return View(tr("Låst mappe"), [Section(month_title(m), len(found), m, found) for m, found in months])

    def take_out(self, ids: list[str]) -> None:
        with self._moving:
            self.update_assets(ids, visibility="timeline")

    def lock(self) -> None:
        with self._moving:                      # what is on its way out gets there first
            if self.logged_in:
                self.request("POST", "/auth/session/lock")

    def leave(self) -> None:
        """The login is of no use to anybody after this."""
        try:
            if self.logged_in:
                self.request("POST", "/auth/logout")
        except ImmichError:                     # the server is gone, and the login is forgotten here all the same
            pass
        finally:
            self.logged_in = False
            self.close()
