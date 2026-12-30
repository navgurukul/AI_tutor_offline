"""The sync function's HTTP calls, with the standard library only (no new dependency on the device)."""

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

TIMEOUT_S = 30.0
UPLOAD_TIMEOUT_S = 300.0


class SyncError(Exception):
    """Something to try again later; the message holds no path or token."""


class Unreachable(SyncError):
    """No answer: offline, DNS, a timeout, or the server is failing."""


class Refused(SyncError):
    """The token is unknown (401) or its laptop was turned off (403)."""


class Rejected(SyncError):
    """The server will never take this request as it is (400, 422): retrying the same one is pointless."""


def _classify(error: BaseException) -> SyncError:
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return Refused(f"refused ({error.code})")
        if error.code >= 500 or error.code in (408, 429):
            return Unreachable(f"server answered {error.code}")
        if error.code in (400, 422):
            return Rejected(f"server answered {error.code}")
        return SyncError(f"server answered {error.code}")
    return Unreachable(type(error).__name__)


class Client:
    def __init__(self, url: str, token: str) -> None:
        self._url = url
        self._token = token

    def call(self, action: str, **fields: Any) -> dict[str, Any]:
        body = json.dumps({"action": action, **fields}).encode()
        request = urllib.request.Request(
            self._url, data=body, method="POST",
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:  # noqa: S310 - https or a test server
                data = json.loads(reply.read().decode() or "{}")
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise _classify(error) from None
        if not isinstance(data, dict):
            raise SyncError("unexpected reply")
        return data

    def config(self) -> dict[str, Any]:
        return self.call("config")

    def upload(self, file: str, path: Path, **fields: Any) -> None:
        """Asks for a signed upload URL for `file` and sends `path` to it."""
        reply = self.call("upload_url", file=file, **fields)
        url = reply.get("url")
        if not isinstance(url, str) or not url:
            raise SyncError("no upload URL")
        self.put(url, path)

    def put(self, url: str, path: Path, headers: Mapping[str, str] | None = None) -> None:
        size = path.stat().st_size
        with path.open("rb") as source:
            request = urllib.request.Request(
                url, data=source, method="PUT",
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(size),
                         "x-upsert": "true", **(headers or {})},
            )
            try:
                with urllib.request.urlopen(request, timeout=UPLOAD_TIMEOUT_S) as reply:  # noqa: S310
                    reply.read()
            except (urllib.error.URLError, OSError) as error:
                raise _classify(error) from None

    def list_files(self) -> list[str]:
        files = self.call("list").get("files", [])
        return [str(f["name"]) for f in files if isinstance(f, dict) and "name" in f]

    def prune_zips(self, keep: int) -> None:
        self.call("prune", keep=keep)

    def delete_files(self, names: list[str]) -> None:
        self.call("delete", names=names)

    def sync_batch(self, source_id: str, batch_id: int, ops: list[dict[str, Any]], drained: bool) -> dict[str, Any]:
        """Rows to write and delete in the cloud, all or none. `status` is `applied`, or `stale` when
        the server already holds a newer batch of this source (then `last_batch_id` says which)."""
        return self.call("sync_batch", source_id=source_id, batch_id=batch_id, ops=ops, drained=drained)

    def sync_purge(self, source_id: str, batch_id: int, digests: list[str]) -> dict[str, Any]:
        """Deletes the cloud rows of deleted profiles, named by their tombstone hashes."""
        return self.call("sync_purge", source_id=source_id, batch_id=batch_id, digests=digests)
