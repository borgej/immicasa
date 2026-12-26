"""Qt's player cannot send the API key header, so it plays from a tiny relay on
127.0.0.1 that adds it. The address has a random part; the key never leaves here."""

from __future__ import annotations

import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_PASS = ("content-type", "content-length", "content-range", "accept-ranges")


class VideoRelay:
    def __init__(self, client):
        token = secrets.token_urlsafe(24)
        pattern = re.compile(rf"/{re.escape(token)}/([0-9a-f-]{{36}})")

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                m = pattern.fullmatch(self.path)
                if not m:
                    return self.send_error(404)
                headers = {"Range": self.headers["Range"]} if self.headers.get("Range") else {}
                started = False
                try:
                    with client.stream_video(m[1], headers) as r:
                        started = True
                        self.send_response(r.status_code)
                        for name in _PASS:
                            if name in r.headers:
                                self.send_header(name, r.headers[name])
                        self.send_header("Connection", "close")
                        self.end_headers()
                        for chunk in r.iter_raw(256 * 1024):
                            self.wfile.write(chunk)
                except Exception:           # after the start: the player seeks by hanging up
                    if not started:
                        self.send_error(502)
                self.close_connection = True

            def log_message(self, *_a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._base = f"http://127.0.0.1:{self._server.server_port}/{token}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def url(self, asset_id: str) -> str:
        return self._base + asset_id

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
