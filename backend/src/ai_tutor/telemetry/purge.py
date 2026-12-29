"""Deleting a profile's telemetry: local rows, local text, and the cloud copy.

`on_profile_deleted` is the hook's one call. It first writes a tombstone (a hash of the profile
id, never the id) and `purge_pending` to `purge.json`, atomically; from that moment nothing of
that profile is written again, even by a turn that was queued or still running. The hub's writer
then deletes the profile's rows from telemetry.db and trace.db (the ids found in them too, and
every event whose payload names one of them), checkpoints and vacuums with `secure_delete` on,
rewrites the log files without the profile's lines and removes the sync folder's old zips. The
sync worker later deletes the cloud copy and clears `purge_pending`.

Because only hashes are kept, a purge that did not finish (a crash, a locked file) is found again
at the next start by hashing the profile ids still in the databases.
"""

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import threading
from pathlib import Path
from typing import Any

from ai_tutor.telemetry import runtime
from ai_tutor.telemetry.config import DB_FILE, TRACE_FILE

logger = logging.getLogger("ai_tutor.telemetry")

STATE_FILE = "purge.json"
SYNC_DIR = "sync"
LOG_PATTERNS = ("backend.log*", "debug.log*")
CHUNK = 500


def digest(profile_id: str) -> str:
    return hashlib.sha256(("ai-tutor-profile:" + profile_id).encode()).hexdigest()


class PurgeState:
    """The tombstones, `pending` (the cloud copy still has to be deleted) and a counter that
    changes with every deletion, so a sync that began earlier knows its data is stale."""

    def __init__(self, directory: Path, log_dir: Path | None = None) -> None:
        self.directory = directory
        self.log_dir = log_dir
        self._lock = threading.Lock()
        self.tombstones: set[str] = set()
        self.pending = False
        self.epoch = 0
        self._load()

    @property
    def path(self) -> Path:
        return self.directory / STATE_FILE

    @property
    def sync_dir(self) -> Path:
        return self.directory / SYNC_DIR

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.tombstones = {str(t) for t in data.get("tombstones", [])}
            self.pending = bool(data.get("pending", False))
            self.epoch = int(data.get("epoch", 0))
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = json.dumps({"tombstones": sorted(self.tombstones), "pending": self.pending, "epoch": self.epoch})
        with temporary.open("w", encoding="utf-8") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(self.path)

    def blocks(self, profile_id: str | None) -> bool:
        return bool(profile_id) and digest(profile_id) in self.tombstones  # type: ignore[arg-type]

    def blocks_item(self, kind: str, data: dict[str, Any]) -> bool:
        if not self.tombstones:
            return False
        profile_id = data["row"].get("profile_id") if kind == "turn" else data.get("profile_id")
        return self.blocks(profile_id)

    def mark(self, profile_id: str) -> None:
        with self._lock:
            self.tombstones.add(digest(profile_id))
            self.pending = True
            self.epoch += 1
            self._save()

    def clear_pending(self, epoch: int) -> bool:
        """Only if no profile was deleted since `epoch`."""
        with self._lock:
            if self.epoch != epoch:
                return False
            self.pending = False
            self._save()
            return True

    def snapshot(self) -> tuple[bool, int]:
        with self._lock:
            return self.pending, self.epoch


def current() -> PurgeState | None:
    return runtime.state.extras.get("purge")


def on_profile_deleted(profile_id: str) -> None:
    state, hub = current(), runtime.state.hub
    if state is None or hub is None:
        return
    state.mark(profile_id)
    hub.request_purge(profile_id)


# --- on the hub's writer thread ----------------------------------------------------------------


def purge_profile(
    state: PurgeState, telemetry: sqlite3.Connection | None, trace: sqlite3.Connection | None, profile_id: str,
) -> None:
    """Deletes everything of one profile from both databases, the logs and the sync folder."""
    ids = {profile_id}
    if telemetry is not None:
        ids |= _delete_from_telemetry(telemetry, profile_id)
    if trace is not None:
        _delete_from_trace(trace, ids)
    for conn in (telemetry, trace):
        if conn is not None:
            conn.execute("VACUUM")  # in WAL mode it writes through the log: checkpoint after it
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    if state.log_dir is not None:
        _filter_logs(state.log_dir, ids)
    shutil.rmtree(state.sync_dir, ignore_errors=True)


def _delete_from_telemetry(conn: sqlite3.Connection, profile_id: str) -> set[str]:
    previous = conn.execute("PRAGMA secure_delete").fetchone()[0]
    conn.execute("PRAGMA secure_delete = ON")
    try:
        ids = {profile_id}
        ids |= {r[0] for r in conn.execute("SELECT turn_id FROM turns WHERE profile_id = ?", (profile_id,))}
        ids |= {r[0] for r in conn.execute("SELECT session_id FROM turns WHERE profile_id = ?", (profile_id,))}
        ids |= {r[0] for r in conn.execute("SELECT session_id FROM sessions WHERE profile_id = ?", (profile_id,))}
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS purge_ids (id TEXT PRIMARY KEY)")
            conn.execute("DELETE FROM purge_ids")
            conn.executemany("INSERT OR IGNORE INTO purge_ids VALUES (?)", [(i,) for i in ids if i])
            conn.execute("DELETE FROM retrieval_hits WHERE turn_id IN (SELECT id FROM purge_ids)")
            conn.execute("DELETE FROM turn_memory_used WHERE turn_id IN (SELECT id FROM purge_ids)")
            conn.execute("DELETE FROM turns WHERE profile_id = ? OR turn_id IN (SELECT id FROM purge_ids)", (profile_id,))
            conn.execute("DELETE FROM sessions WHERE profile_id = ? OR session_id IN (SELECT id FROM purge_ids)", (profile_id,))
            conn.execute(
                "DELETE FROM events WHERE profile_id = ? OR session_id IN (SELECT id FROM purge_ids)"
                " OR turn_id IN (SELECT id FROM purge_ids)"
                " OR EXISTS (SELECT 1 FROM purge_ids p WHERE instr(events.payload, p.id) > 0)",
                (profile_id,),
            )
            conn.execute("DROP TABLE purge_ids")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        return ids
    finally:
        conn.execute(f"PRAGMA secure_delete = {previous}")


def _delete_from_trace(conn: sqlite3.Connection, ids: set[str]) -> None:
    previous = conn.execute("PRAGMA secure_delete").fetchone()[0]
    conn.execute("PRAGMA secure_delete = ON")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            ordered = sorted(ids)
            for start in range(0, len(ordered), CHUNK):
                part = ordered[start:start + CHUNK]
                marks = ", ".join("?" for _ in part)
                conn.execute(
                    f"DELETE FROM turn_trace WHERE profile_id IN ({marks}) OR session_id IN ({marks}) OR turn_id IN ({marks})",
                    part * 3,
                )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute(f"PRAGMA secure_delete = {previous}")


def _filter_logs(log_dir: Path, ids: set[str]) -> None:
    needles = [i.encode() for i in ids if i]
    for pattern in LOG_PATTERNS:
        for path in log_dir.glob(pattern):
            try:
                with path.open("r+b") as file:
                    lines = file.read().splitlines(keepends=True)
                    kept = [line for line in lines if not any(n in line for n in needles)]
                    if len(kept) != len(lines):
                        file.seek(0)
                        file.write(b"".join(kept))
                        file.truncate()
            except OSError:
                logger.debug("could not filter %s", path.name, exc_info=True)


def known_profile_ids(*conns: sqlite3.Connection | None) -> set[str]:
    found: set[str] = set()
    queries = (
        ("SELECT DISTINCT profile_id FROM turns", "SELECT DISTINCT profile_id FROM sessions",
         "SELECT DISTINCT profile_id FROM events WHERE profile_id IS NOT NULL"),
        ("SELECT DISTINCT profile_id FROM turn_trace WHERE profile_id IS NOT NULL",),
    )
    for conn, group in zip(conns, queries, strict=False):
        if conn is None:
            continue
        for query in group:
            found |= {r[0] for r in conn.execute(query) if r[0]}
    return found


def unfinished(state: PurgeState, *conns: sqlite3.Connection | None) -> list[str]:
    """Profile ids still in the databases although their tombstone exists: a purge that did not finish."""
    return sorted(pid for pid in known_profile_ids(*conns) if state.blocks(pid))


def leftovers(state: PurgeState) -> list[str]:
    """For the sync worker's check before it uploads: what a finished purge would have removed."""
    problems: list[str] = []
    for name in (DB_FILE, TRACE_FILE):
        path = state.directory / name
        if not path.exists():
            continue
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2)
        except sqlite3.Error:
            problems.append(f"{name} cannot be read")
            continue
        try:
            group = [conn] if name == DB_FILE else [None, conn]
            if unfinished(state, *group):
                problems.append(f"{name} still holds a deleted profile")
        except sqlite3.Error:
            problems.append(f"{name} cannot be read")
        finally:
            conn.close()
    return problems
