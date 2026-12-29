"""A fake of the telemetry-sync Edge Function and Supabase Storage, for the sync tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOKEN = "tut_testtoken0123456789abcdef"


class FakeSupabase:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}  # name inside the device folder -> bytes
        self.uploads: list[str] = []  # every PUT, in order
        self.calls: list[dict[str, Any]] = []
        self.online = True
        self.zip_every_n: Any = 10
        self.token = TOKEN
        self.fail_puts = 0  # the next PUTs answer 500 after reading the body
        self.on_put: Any = None  # called with the name before the bytes are stored
        self.lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def zips(self) -> list[str]:
        return sorted(n for n in self.files if n.startswith("export-"))

    def blob(self) -> bytes:
        return b"\n".join(self.files.values())

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, status: int, body: dict[str, Any] | None = None) -> None:
                data = json.dumps(body or {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if not fake.online:
                    return self._send(503)
                if self.headers.get("Authorization") != f"Bearer {fake.token}":
                    return self._send(401)
                with fake.lock:
                    fake.calls.append(body)
                    action = body.get("action")
                    if action == "config":
                        return self._send(200, {"zip_every_n": fake.zip_every_n, "device_id": "dev-1"})
                    if action == "upload_url":
                        name = "telemetry.db" if body["file"] == "telemetry.db" else f"export-{body['timestamp']}.zip"
                        return self._send(200, {"url": f"{fake.url}/put/{name}", "path": f"dev-1/{name}"})
                    if action == "list":
                        return self._send(200, {"files": [{"name": n} for n in sorted(fake.files)]})
                    if action == "prune":
                        keep = int(body["keep"])
                        old = fake.zips[:-keep] if keep else fake.zips
                        for name in old:
                            del fake.files[name]
                        return self._send(200, {"deleted": old})
                self._send(400)

            def do_PUT(self) -> None:  # noqa: N802
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                name = self.path.rsplit("/", 1)[-1]
                if not fake.online:
                    return self._send(503)
                with fake.lock:
                    fake.uploads.append(name)
                    if fake.fail_puts:
                        fake.fail_puts -= 1
                        return self._send(500)
                    if fake.on_put is not None:
                        fake.on_put(name)
                    if name.startswith("export-") and name in fake.files:
                        return self._send(409)  # a zip is never overwritten
                    fake.files[name] = data
                self._send(200)

        return Handler
