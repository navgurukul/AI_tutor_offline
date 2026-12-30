"""A fake of the telemetry-sync Edge Function, its Postgres functions and Supabase Storage, for the sync tests.

The rows follow what `supabase/migrations/20261230120000_telemetry_rows.sql` does (checked against a real
Postgres by supabase/tests): a batch is applied whole or not at all, a batch whose number is not above the last
one of its source is ignored, an upsert replaces the row, and a profile purge removes the rows and the events
that name the profile's ids, in every source of the laptop.
"""

import copy
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOKEN = "tut_testtoken0123456789abcdef"
KEY_SIZE = {"turns": 1, "sessions": 1, "events": 1, "retrieval_hits": 2, "turn_memory_used": 2}
PK = {
    "turns": ("turn_id",), "sessions": ("session_id",), "events": ("event_id",),
    "retrieval_hits": ("turn_id", "rank"), "turn_memory_used": ("turn_id", "memory_id"),
}
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def digest(profile_id: str) -> str:
    return hashlib.sha256(("ai-tutor-profile:" + profile_id).encode()).hexdigest()


class Refuse(Exception):
    def __init__(self, status: int) -> None:
        self.status = status


class FakeSupabase:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}  # name inside the device folder -> bytes
        self.uploads: list[str] = []  # every PUT, in order
        self.calls: list[dict[str, Any]] = []
        self.batches: list[dict[str, Any]] = []  # every sync_batch that was applied
        self.rows: dict[str, dict[tuple, dict[str, Any]]] = {t: {} for t in KEY_SIZE}  # table -> (source, *key) -> row
        self.sources: dict[str, dict[str, Any]] = {}  # source -> last_batch_id, backfilled
        self.online = True
        self.zip_every_n: Any = 10
        self.token = TOKEN
        self.fail_puts = 0  # the next PUTs answer 500 after reading the body
        self.fail_batches = 0  # the next sync requests answer 500 without applying anything
        self.lose_responses = 0  # the next sync requests are applied, then answer 500
        self.reject: set[tuple[str, str]] = set()  # (table, str(key)) the server will never take: 422
        self.on_put: Any = None  # called with the name before the bytes are stored
        self.on_batch: Any = None  # called with the request body before it is applied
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

    def table(self, name: str) -> dict[tuple, dict[str, Any]]:
        """The cloud's rows of one table by key (the source left out), for comparing with a database."""
        return {key[1:]: row for key, row in self.rows[name].items()}

    def rows_blob(self) -> bytes:
        return json.dumps({t: [list(k) + [r] for k, r in rows.items()] for t, rows in self.rows.items()}, default=str).encode()

    # --- the Postgres functions --------------------------------------------------------------

    def _begin(self, body: dict[str, Any]) -> int:
        source, batch_id = body.get("source_id"), body.get("batch_id")
        if not isinstance(source, str) or not UUID.match(source):
            raise Refuse(400)
        if not isinstance(batch_id, int) or isinstance(batch_id, bool) or batch_id < 1:
            raise Refuse(400)
        return int(self.sources.get(source, {"last_batch_id": 0})["last_batch_id"])

    def _validate(self, ops: Any) -> None:
        if not isinstance(ops, list) or len(ops) > 500:
            raise Refuse(400)
        for op in ops:
            if not isinstance(op, dict) or op.get("t") not in KEY_SIZE or op.get("op") not in ("upsert", "delete"):
                raise Refuse(400)
            key = op.get("key")
            if not isinstance(key, list) or len(key) != KEY_SIZE[op["t"]]:
                raise Refuse(400)
            if op["op"] == "upsert" and not isinstance(op.get("row"), dict):
                raise Refuse(400)

    def _apply(self, body: dict[str, Any]) -> dict[str, Any]:
        self._validate(body.get("ops"))
        last = self._begin(body)
        source, batch_id = body["source_id"], body["batch_id"]
        if batch_id <= last:
            return {"status": "stale", "last_batch_id": last}
        staged = copy.deepcopy(self.rows)  # all or none
        for op in body["ops"]:
            if (op["t"], str(op["key"])) in self.reject:
                raise Refuse(422)
            key = (source, *op["key"])
            staged[op["t"]].pop(key, None)
            if op["op"] == "upsert":
                row = {k: v for k, v in op["row"].items() if k not in ("device_id", "source_id")}
                for name, value in zip(PK[op["t"]], op["key"], strict=True):
                    row[name] = value
                if op["t"] == "events":
                    row["payload_json"] = _json_or_none(row.get("payload"))
                staged[op["t"]][key] = row
        self.rows = staged
        state = self.sources.setdefault(source, {"last_batch_id": 0, "backfilled": False})
        state["last_batch_id"] = batch_id
        state["backfilled"] = state["backfilled"] or bool(body.get("drained"))
        self.batches.append(body)
        return {"status": "applied", "last_batch_id": batch_id, "ops": len(body["ops"])}

    def _purge(self, body: dict[str, Any]) -> dict[str, Any]:
        digests = body.get("digests")
        if not isinstance(digests, list) or not all(isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d) for d in digests):
            raise Refuse(400)
        last = self._begin(body)
        if body["batch_id"] <= last:
            return {"status": "stale", "last_batch_id": last}
        rows = self.rows
        profiles = {
            r.get("profile_id") for t in ("turns", "sessions", "events") for r in rows[t].values()
            if r.get("profile_id") and digest(r["profile_id"]) in digests
        }
        ids = set(profiles)
        for r in rows["turns"].values():
            if r.get("profile_id") in profiles:
                ids |= {r["turn_id"], r.get("session_id")}
        ids |= {r["session_id"] for r in rows["sessions"].values() if r.get("profile_id") in profiles}
        ids.discard(None)
        rows["retrieval_hits"] = {k: r for k, r in rows["retrieval_hits"].items() if r["turn_id"] not in ids}
        rows["turn_memory_used"] = {k: r for k, r in rows["turn_memory_used"].items() if r["turn_id"] not in ids}
        rows["turns"] = {k: r for k, r in rows["turns"].items() if r.get("profile_id") not in profiles and r["turn_id"] not in ids}
        rows["sessions"] = {k: r for k, r in rows["sessions"].items() if r.get("profile_id") not in profiles and r["session_id"] not in ids}
        rows["events"] = {
            k: r for k, r in rows["events"].items()
            if not (r.get("profile_id") in profiles or r.get("session_id") in ids or r.get("turn_id") in ids
                    or any(i in (r.get("payload") or "") for i in ids))
        }
        self.sources[body["source_id"]]["last_batch_id"] = body["batch_id"]
        return {"status": "applied", "last_batch_id": body["batch_id"], "profiles": len(profiles)}

    # --- HTTP --------------------------------------------------------------------------------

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
                        return self._send(200, {"zip_every_n": fake.zip_every_n, "device_id": "dev-1", "protocol": 2})
                    if action in ("sync_batch", "sync_purge"):
                        if fake.fail_batches:
                            fake.fail_batches -= 1
                            return self._send(500)
                        if fake.on_batch is not None:
                            fake.on_batch(body)
                        try:
                            reply = fake._apply(body) if action == "sync_batch" else fake._purge(body)
                        except Refuse as refused:
                            return self._send(refused.status)
                        if fake.lose_responses:
                            fake.lose_responses -= 1
                            return self._send(500)
                        return self._send(200, reply)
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
                    if action == "delete":
                        for name in body["names"]:
                            fake.files.pop(name, None)
                        return self._send(200, {"deleted": body["names"]})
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


def _json_or_none(text: Any) -> Any:
    """What Postgres makes of the payload text: jsonb when it is valid JSON, else null."""

    def refuse(_: str) -> None:
        raise ValueError

    try:
        return json.loads(text, parse_constant=refuse) if isinstance(text, str) and text else None
    except ValueError:
        return None
