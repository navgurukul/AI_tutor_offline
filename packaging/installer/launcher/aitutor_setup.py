"""The first start's "Getting the AI Tutor ready" page, in the app's own window.

While the models download, nothing listens on the app's address yet, so the launcher answers
there itself: it serves the built UI, which shows the download, and one JSON status for that
page to poll. When the download is done the launcher stops this server and starts tutor-api on
the same address; the page waits for /health to answer, then reloads into the app. One window,
from the first byte downloaded to the first question.

    GET  /api/setup/status   what the page shows (SetupState.snapshot)
    POST /api/setup/retry    the student chose Try again after the download stopped
    GET  anything else       a file of the built UI, or index.html

Standard library only, like the rest of the launcher.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

STATUS_PATH = "/api/setup/status"
RETRY_PATH = "/api/setup/retry"

# Set here, not looked up: Windows takes these from the registry, where .js is sometimes
# text/plain, and a browser refuses to run a module script served as that.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

log = logging.getLogger("launcher")


class SetupState:
    """What the page shows, shared between the launcher's download thread and the server's.

    `state` is one of: checking (hashing files already on the laptop), downloading, retrying
    (an attempt failed and the next one is under way; `trouble` says why), stopped (the
    download gave up and waits for Try again; `message` says why) or starting (the models are
    in place and the tutor starts)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status: dict[str, object] = {
            "state": "checking", "done_bytes": 0, "total_bytes": 0, "seconds_left": None,
            "item": None, "attempt": 1, "attempts": 1, "trouble": None, "message": None,
        }
        self.retry_asked = threading.Event()

    def update(self, **fields: object) -> None:
        with self._lock:
            self._status.update(fields)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return dict(self._status)


class _HTTPServer(ThreadingHTTPServer):
    # HTTPServer sets SO_REUSEADDR, which on Windows lets a second socket bind a port another
    # program is using: the bind would succeed and the port-taken fallback never happen. POSIX
    # keeps it, so a quick restart can bind through the last run's TIME_WAIT.
    allow_reuse_address = sys.platform != "win32"


class SetupServer:
    """Serves the setup page on 127.0.0.1 until stop(), which frees the port for tutor-api.
    Raises OSError when the port is taken, so the launcher can fall back to its own window."""

    def __init__(self, state: SetupState, web_dir: Path, port: int) -> None:
        handler = type("Handler", (_Handler,), {"state": state, "web_dir": web_dir.resolve()})
        self._server = _HTTPServer(("127.0.0.1", port), handler)
        self._server.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.server_address[1]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._server.serve_forever, name="setup-page",
                                        daemon=True)
        self._thread.start()
        log.info("serving the setup page on port %s", self.port)

    def stop(self) -> None:
        if self._thread is None:
            return
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)
        self._thread = None
        log.info("stopped the setup page; the port is free for tutor-api")


class _Handler(BaseHTTPRequestHandler):
    state: SetupState
    web_dir: Path

    def do_GET(self) -> None:  # noqa: N802 (the http.server name)
        path = urlsplit(self.path).path
        if path == STATUS_PATH:
            self._send(200, json.dumps(self.state.snapshot()).encode(), CONTENT_TYPES[".json"])
        elif path.startswith("/api/") or path in ("/health", "/internal"):
            # tutor-api's routes are not up yet: the page polls /health until they are.
            self._send(404, b'{"status": 404}', CONTENT_TYPES[".json"])
        else:
            self._send_file(path)

    def do_POST(self) -> None:  # noqa: N802
        if urlsplit(self.path).path == RETRY_PATH:
            self.state.retry_asked.set()
            self._send(204, b"", None)
        else:
            self._send(404, b'{"status": 404}', CONTENT_TYPES[".json"])

    def _send_file(self, path: str) -> None:
        target = (self.web_dir / path.lstrip("/")).resolve()
        if not target.is_relative_to(self.web_dir) or not target.is_file():
            target = self.web_dir / "index.html"  # the app routes with #, so any other path is it
        try:
            body = target.read_bytes()
        except OSError:
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        self._send(200, body, CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"))

    def _send(self, code: int, body: bytes, content_type: str | None) -> None:
        self.send_response(code)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # tutor-api serves the same addresses next, so nothing from here may be reused.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 (the base's name)
        log.debug("setup page: " + format, *args)
