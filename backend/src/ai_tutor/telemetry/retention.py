"""The janitor: keeps telemetry.db and trace.db small. Runs on the writer thread, never the request path.

Policy (every number is a `[telemetry]` setting):

* `events`: INFO rows older than `events_days` (30) go; WARNING and above stay `events_warning_days` (180).
* `turn_trace`: rows older than `trace_days` (90) go, oldest first, but only while trace.db is over
  `trace_max_mb` (500). A recent row is never purged for size: the cap is a soft budget.
* `turns`, `retrieval_hits`, `turn_memory_used` and `sessions` are tiny and never purged.

After a purge the free pages are returned (`incremental_vacuum`) and the WAL is truncated.
tutor.db and backend.log are not touched: this module never opens them.
"""

import logging
import sqlite3
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ai_tutor.common.logs import log_event

if TYPE_CHECKING:
    from ai_tutor.telemetry.hub import Hub

logger = logging.getLogger("ai_tutor.telemetry")
DAY_MS = 24 * 3600 * 1000
BATCH_ROWS = 500


def run_janitor(hub: "Hub", now_ms: int | None = None) -> dict[str, Any]:
    now = int(time.time() * 1000) if now_ms is None else now_ms
    settings = hub.settings
    result: dict[str, Any] = {"at_ms": now, "events_purged": 0, "trace_purged": 0, "freed_bytes": 0}
    telemetry = hub.connection("telemetry")
    if telemetry is not None and hub.telemetry_path.exists():
        before = _size(hub.telemetry_path)
        cursor = telemetry.execute(
            "DELETE FROM events WHERE (level NOT IN ('WARNING', 'ERROR', 'CRITICAL') AND ts_ms < ?) OR ts_ms < ?",
            (now - settings.events_days * DAY_MS, now - settings.events_warning_days * DAY_MS),
        )
        result["events_purged"] = cursor.rowcount
        _shrink(telemetry)
        result["freed_bytes"] += max(0, before - _size(hub.telemetry_path))
    if hub.trace_path.exists():
        trace = hub.connection("trace")
        if trace is not None:
            before = _size(hub.trace_path)
            result["trace_purged"] = _purge_trace(trace, hub.trace_path, settings.trace_max_mb, now - settings.trace_days * DAY_MS)
            _shrink(trace)
            result["freed_bytes"] += max(0, before - _size(hub.trace_path))
    hub.janitor_last = result
    purged = result["events_purged"] + result["trace_purged"]
    log_event(
        logger, "telemetry.janitor", "Telemetry housekeeping done",
        level=logging.INFO if purged else logging.DEBUG,
        events_purged=result["events_purged"], trace_purged=result["trace_purged"],
        vacuumed_mb=round(result["freed_bytes"] / 1048576, 2),
    )
    return result


def _purge_trace(conn: sqlite3.Connection, path: Path, max_mb: int, older_than_ms: int) -> int:
    purged = 0
    while _logical_bytes(conn) > max_mb * 1048576:
        cursor = conn.execute(
            "DELETE FROM turn_trace WHERE turn_id IN (SELECT turn_id FROM turn_trace "
            "WHERE created_ms < ? ORDER BY created_ms LIMIT ?)",
            (older_than_ms, BATCH_ROWS),
        )
        if cursor.rowcount <= 0:
            break  # what is left is too recent to purge
        purged += cursor.rowcount
    return purged


def _logical_bytes(conn: sqlite3.Connection) -> int:
    """Bytes in use, not the file's: a purge frees pages that the file keeps until vacuumed."""
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    free = conn.execute("PRAGMA freelist_count").fetchone()[0]
    size = conn.execute("PRAGMA page_size").fetchone()[0]
    return int((pages - free) * size)


def _shrink(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA incremental_vacuum")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0
