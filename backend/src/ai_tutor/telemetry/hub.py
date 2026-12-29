"""The writer: a bounded queue and one background thread, so a chat turn never waits on a disk.

Callers only `submit()`: it takes a lock for a few microseconds, never blocks and never raises.
When the queue is full the cheapest thing goes first: a DEBUG item, then an INFO one (trace rows
and INFO events), and each drop is counted. Turn rows and WARNING+ events are the last to go.

A database that cannot be opened or written (locked, corrupt, disk full) puts that file in a
degraded state: its items are dropped and counted, and the file is tried again every 30 seconds.
The app and its turns carry on regardless.
"""

import json
import logging
import shutil
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_tutor.common.logs import log_event
from ai_tutor.common.path_redaction import redact_value
from ai_tutor.telemetry import store
from ai_tutor.telemetry.config import DB_FILE, TRACE_FILE, TelemetrySettings

logger = logging.getLogger("ai_tutor.telemetry")

DEBUG_PRIORITY, INFO_PRIORITY, HIGH_PRIORITY = 0, 1, 2
RETRY_S = 30.0
BATCH = 200
DISK_CHECK_S = 30.0


@dataclass(slots=True)
class Item:
    kind: str  # turn | session | event | trace
    priority: int
    data: dict[str, Any]


@dataclass
class Stats:
    written: dict[str, int] = field(default_factory=lambda: dict.fromkeys(("turn", "session", "event", "trace"), 0))
    dropped: dict[str, int] = field(default_factory=lambda: {"debug": 0, "info": 0, "other": 0})
    write_errors: int = 0


class Hub:
    def __init__(
        self,
        settings: TelemetrySettings,
        directory: Path,
        *,
        janitor: Callable[["Hub"], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.directory = directory
        self.stats = Stats()
        self.trace_paused = False  # the disk is nearly full: no new trace rows
        self.free_disk_mb: int | None = None
        self.janitor_last: dict[str, Any] | None = None
        self._janitor = janitor
        self._clock = clock
        self._cond = threading.Condition()
        self._queues: tuple[deque[Item], ...] = (deque(), deque(), deque())
        self._size = 0
        self._stop = False
        self._writing = False  # a batch has left the queue and is not yet written
        self._thread: threading.Thread | None = None
        self._conns: dict[str, sqlite3.Connection | None] = {"telemetry": None, "trace": None}
        self._retry_at: dict[str, float] = {"telemetry": 0.0, "trace": 0.0}
        self._degraded: dict[str, str | None] = {"telemetry": None, "trace": None}
        self._next_disk_check = 0.0
        self._next_janitor = 0.0
        self.purge: Any = None  # telemetry.purge.PurgeState: the deleted profiles nothing may be written for
        self._purges: list[str] = []  # profiles whose rows the writer still has to delete
        self._purging = False
        self._purge_retry_at = 0.0
        self._purge_failed = False

    # --- the caller's side -------------------------------------------------------------------

    @property
    def telemetry_path(self) -> Path:
        return self.directory / DB_FILE

    @property
    def trace_path(self) -> Path:
        return self.directory / TRACE_FILE

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="telemetry-writer", daemon=True)
        self._thread.start()

    def event(self, event: str, level: int, fields: dict[str, object]) -> None:
        """A registry event at INFO or above, as the logging hook hands it over."""
        if level < logging.INFO:
            return
        payload = dict(fields)
        ids = {name: payload.pop(name, None) for name in ("profile_id", "session_id", "turn_id", "request_id")}
        from ai_tutor.common import logs  # the context ids of the code that logged

        for name, variable in (
            ("profile_id", logs.profile_id), ("session_id", logs.session_id),
            ("turn_id", logs.turn_id), ("request_id", logs.request_id),
        ):
            ids[name] = ids[name] or variable.get()
        priority = HIGH_PRIORITY if level >= logging.WARNING else INFO_PRIORITY
        self.submit(Item("event", priority, {
            "ts_ms": int(time.time() * 1000),
            "level": logging.getLevelName(level),
            "event": event,
            **ids,
            "payload": payload,
        }))

    def submit(self, item: Item) -> bool:
        """Queues the item; False when it (or nothing) was dropped. Never blocks, never raises."""
        try:
            if self.purge is not None and self.purge.blocks_item(item.kind, item.data):
                return False
            with self._cond:
                if self._stop:
                    return False
                if self._size >= self.settings.queue_size and not self._make_room(item.priority):
                    self._count_drop(item.priority)
                    return False
                self._queues[item.priority].append(item)
                self._size += 1
                self._cond.notify()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _make_room(self, priority: int) -> bool:
        for lower in range(priority):  # DEBUG first, then INFO; never an item of the same rank
            queue = self._queues[lower]
            if queue:
                queue.popleft()
                self._size -= 1
                self._count_drop(lower)
                return True
        return False

    def _count_drop(self, priority: int) -> None:
        self.stats.dropped[("debug", "info", "other")[priority]] += 1

    def depth(self) -> int:
        return self._size

    def request_purge(self, profile_id: str) -> None:
        """Asks the writer to delete a profile's rows. Never dropped, whatever the queue holds."""
        with self._cond:
            self._purges.append(profile_id)
            self._cond.notify()

    def purges_done(self) -> bool:
        with self._cond:
            return not self._purges and not self._purging

    def flush(self, timeout: float = 10.0) -> bool:
        """Waits until everything queued so far is written (or dropped). For tests and shutdown."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._cond:
                if self._size == 0 and not self._writing and not self._purges and not self._purging:
                    return True
            time.sleep(0.01)
        return False

    def degraded(self) -> dict[str, str | None]:
        return dict(self._degraded)

    def trace_allowed(self) -> bool:
        return not self.trace_paused and self._degraded["trace"] is None

    def stop(self, timeout: float = 5.0) -> None:
        """Writes what is queued and stops. A writer that cannot finish in `timeout` is left."""
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        for name, conn in self._conns.items():
            if conn is not None:
                try:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    conn.close()
                except sqlite3.Error:
                    pass
                self._conns[name] = None

    # --- the writer thread -------------------------------------------------------------------

    def _run(self) -> None:
        try:
            self._connect("telemetry")
            self._reconcile()
            while True:
                taken = self._take()
                if taken is None:
                    return
                batch, purges = taken
                try:
                    if batch:
                        self._write(batch)
                    for profile_id in purges:
                        self._purge(profile_id)
                finally:
                    self._writing = False
                    self._purging = False
                self._housekeeping()
        except Exception:  # noqa: BLE001
            logger.debug("telemetry writer stopped", exc_info=True)

    def _take(self) -> tuple[list[Item], list[str]] | None:
        with self._cond:
            if not self._size and not self._purges and not self._stop:
                self._cond.wait(0.5)
            if not self._size and not self._purges:
                return None if self._stop else ([], [])
            batch: list[Item] = []
            for queue in reversed(self._queues):  # turn rows and warnings first
                while queue and len(batch) < BATCH:
                    batch.append(queue.popleft())
                    self._size -= 1
            purges, self._purges = self._purges, []
            self._writing = bool(batch)
            self._purging = bool(purges)
            return batch, purges

    def _reconcile(self) -> None:
        """A deletion that did not finish before the app stopped is found by its tombstone."""
        state = self.purge
        if state is None or not state.tombstones:
            return
        try:
            from ai_tutor.telemetry import purge

            telemetry = self._connect("telemetry")
            trace = self._connect("trace") if self.trace_path.exists() else None
            for profile_id in purge.unfinished(state, telemetry, trace):
                self._purge(profile_id)
        except Exception:  # noqa: BLE001
            logger.debug("telemetry purge check failed", exc_info=True)

    def _purge(self, profile_id: str) -> None:
        from ai_tutor.telemetry import purge

        try:
            telemetry = self._connect("telemetry")
            trace = self._connect("trace") if self.trace_path.exists() else None
            if telemetry is None:
                raise sqlite3.OperationalError("telemetry.db is not open")
            purge.purge_profile(self.purge, telemetry, trace, profile_id)
        except Exception as error:  # noqa: BLE001
            self._failed("telemetry", error)  # found again by its tombstone: at the next start, or in 30 s
            self._purge_retry_at = self._clock() + RETRY_S
            self._purge_failed = True
            logger.warning("the telemetry of a deleted profile could not be removed yet: %s", type(error).__name__)

    def _write(self, batch: list[Item]) -> None:
        by_db: dict[str, list[Item]] = {"telemetry": [], "trace": []}
        for item in batch:
            if self.purge is not None and self.purge.blocks_item(item.kind, item.data):
                continue  # queued before its profile was deleted
            by_db["trace" if item.kind == "trace" else "telemetry"].append(item)
        for name, items in by_db.items():
            if not items:
                continue
            conn = self._connect(name)
            if conn is None:
                for item in items:
                    self._count_drop(item.priority)
                continue
            try:
                conn.execute("BEGIN IMMEDIATE")
                for item in items:
                    _WRITERS[item.kind](conn, item.data)
                conn.execute("COMMIT")
                for item in items:
                    self.stats.written[item.kind] += 1
            except Exception as error:  # noqa: BLE001
                self._failed(name, error)
                for item in items:
                    self._count_drop(item.priority)

    def _connect(self, name: str) -> sqlite3.Connection | None:
        conn = self._conns[name]
        if conn is not None:
            return conn
        if self._clock() < self._retry_at[name]:
            return None
        path = self.telemetry_path if name == "telemetry" else self.trace_path
        migrations = store.TELEMETRY_MIGRATIONS if name == "telemetry" else store.TRACE_MIGRATIONS
        try:
            conn = store.open_writer(path, migrations)
        except Exception as error:  # noqa: BLE001
            self._failed(name, error)
            return None
        self._conns[name] = conn
        if self._degraded[name] is not None:
            log_event(logger, "telemetry.degraded", f"{path.name} is writable again", level=logging.INFO, reason="recovered")
        self._degraded[name] = None
        return conn

    def _failed(self, name: str, error: BaseException) -> None:
        self.stats.write_errors += 1
        conn, self._conns[name] = self._conns[name], None
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._retry_at[name] = self._clock() + RETRY_S
        first = self._degraded[name] is None
        self._degraded[name] = type(error).__name__
        if first:  # once per episode, never the exception's message
            log_event(
                logger, "telemetry.degraded",
                f"{name} database is not writable; its data is dropped until it is",
                level=logging.WARNING, reason=name, error=type(error).__name__,
            )

    def _housekeeping(self) -> None:
        now = self._clock()
        if self._purge_failed and now >= self._purge_retry_at:
            self._purge_failed = False
            self._reconcile()
        if now >= self._next_disk_check:
            self._next_disk_check = now + DISK_CHECK_S
            self.check_disk()
        if self._janitor is not None and now >= self._next_janitor:
            self._next_janitor = now + self.settings.janitor_interval_s
            try:
                self._janitor(self)
            except Exception:  # noqa: BLE001
                logger.debug("janitor failed", exc_info=True)

    def check_disk(self) -> None:
        try:
            free_mb = shutil.disk_usage(self.directory if self.directory.exists() else self.directory.parent).free // (1024 * 1024)
        except OSError:
            return
        self.free_disk_mb = int(free_mb)
        low = free_mb < self.settings.min_free_disk_mb
        if low != self.trace_paused:  # one WARNING per transition
            self.trace_paused = low
            if low:
                log_event(logger, "telemetry.disk_low", "Free disk is low: trace capture is paused",
                          free_mb=int(free_mb), threshold_mb=self.settings.min_free_disk_mb)
            else:
                log_event(logger, "telemetry.disk_ok", "Free disk recovered: trace capture resumed",
                          free_mb=int(free_mb))

    def connection(self, name: str) -> sqlite3.Connection | None:
        """For the janitor, which runs on the writer thread."""
        return self._connect(name)


def _turn(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    row = data["row"]
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT OR REPLACE INTO turns ({columns}) VALUES ({marks})", list(row.values()))
    turn_id = row["turn_id"]
    conn.execute("DELETE FROM retrieval_hits WHERE turn_id = ?", (turn_id,))
    conn.execute("DELETE FROM turn_memory_used WHERE turn_id = ?", (turn_id,))
    conn.executemany(
        "INSERT OR REPLACE INTO retrieval_hits VALUES (?, ?, ?, ?, ?, ?)",
        [(turn_id, h["rank"], h["chunk_id"], h["book_id"], h["distance"], int(h["sent"])) for h in data["hits"]],
    )
    conn.executemany(
        "INSERT OR IGNORE INTO turn_memory_used VALUES (?, ?)",
        [(turn_id, memory_id) for memory_id in data["memory_ids"]],
    )


def _session(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO sessions VALUES (:session_id, :profile_id, :device_id, :created_ms, :class_level, :subject, :language)",
        data,
    )


def _event(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO events (ts_ms, level, event, profile_id, session_id, turn_id, request_id, payload)"
        " VALUES (:ts_ms, :level, :event, :profile_id, :session_id, :turn_id, :request_id, :payload)",
        {**data, "payload": json.dumps(redact_value(data["payload"]), default=str, ensure_ascii=False)},
    )


def _trace(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    def dump(value: Any) -> str | None:
        return None if value is None else json.dumps(value, default=str, ensure_ascii=False)

    conn.execute(
        "INSERT OR REPLACE INTO turn_trace VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            data["turn_id"], data["created_ms"], data["profile_id"], data["session_id"],
            data["student_query"], data["response_text"], dump(data["llm_messages"]),
            dump(data["rag_chunks"]), dump(data["memories_used"]), dump(data["history_message_ids"]),
            data["template_set"], data["template_version"], data["model"], dump(data["model_params"]),
            data["finish_reason"], data["raw_error"], data["skip_reason"],
        ),
    )


_WRITERS: dict[str, Callable[[sqlite3.Connection, dict[str, Any]], None]] = {
    "turn": _turn, "session": _session, "event": _event, "trace": _trace,
}
