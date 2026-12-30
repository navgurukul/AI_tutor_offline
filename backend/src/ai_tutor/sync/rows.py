"""Reads the change queue of telemetry.db and turns it into batches for the cloud.

The queue (`sync_queue`, filled by SQLite triggers; see `store.add_sync_queue`) names changed rows,
never holds their contents. A batch is the oldest entries, in order, each with the row as it is
*now*: an upsert carries the whole row, a delete only its key. Entries leave the queue only after
the cloud confirmed the batch (`acknowledge`), and only if they were not changed meanwhile: a row
changed again got a newer entry, which stays.

What is sent is decided here, column by column (`COLUMNS`). A column that is not listed is never
sent: it is left out and its name (never a value) is logged once, so a new column cannot leak by
being added carelessly. `extra` columns go into the cloud's `extra` jsonb. Every text is passed
through the path/token redaction once more and stripped of NUL characters, which Postgres refuses.
"""

import json
import logging
import math
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_tutor.common.path_redaction import redact_text
from ai_tutor.telemetry import store

logger = logging.getLogger("ai_tutor.sync")

MAX_OPS = 200
MAX_BYTES = 400_000

TEXT, INT, REAL, EXTRA = "text", "int", "real", "extra"

# Every column of the five synced tables and how it is sent. A key is first in each table.
COLUMNS: dict[str, dict[str, str]] = {
    "turns": {
        "turn_id": TEXT, "session_id": TEXT, "profile_id": TEXT, "device_id": TEXT, "seq": INT,
        "started_ms": INT, "mode": TEXT, "answered_by": TEXT, "online_attempted": INT,
        "online_error_code": TEXT, "fallback_reason": TEXT, "model": TEXT, "model_chain": TEXT,
        "status": TEXT, "error_code": TEXT, "failed_stage": TEXT, "interaction": TEXT,
        "template_set": TEXT, "question_chars": INT, "answer_chars": INT, "history_messages": INT,
        "history_chars": INT, "history_truncated": INT, "passages_found": INT, "passages_sent": INT,
        "context_chars": INT, "retrieval_ms": INT, "top1_distance": REAL, "memories_injected": INT,
        "memory_chars": INT, "prompt_build_ms": INT, "prompt_tokens": INT, "completion_tokens": INT,
        "cache_hit_tokens": INT, "ttft_ms": INT, "prefill_ms": INT, "generation_ms": INT,
        "load_ms": INT, "total_ms": INT, "tokens_per_sec": REAL, "guardrail_input": TEXT,
        "guardrail_output": TEXT,
    },
    "sessions": {
        "session_id": TEXT, "profile_id": TEXT, "device_id": TEXT, "created_ms": INT,
        "class": INT, "subject": TEXT, "language": TEXT,
    },
    "events": {
        "event_id": INT, "ts_ms": INT, "level": TEXT, "event": TEXT, "profile_id": TEXT,
        "session_id": TEXT, "turn_id": TEXT, "request_id": TEXT, "payload": TEXT,
    },
    "retrieval_hits": {
        "turn_id": TEXT, "rank": INT, "chunk_id": TEXT, "book_id": TEXT, "distance": REAL,
        "sent_in_prompt": INT,
    },
    "turn_memory_used": {"turn_id": TEXT, "memory_id": TEXT},
}

# The laptop's own `device_id` column is the install's id, not the cloud's `device_id`.
RENAMED = {"device_id": "local_device_id"}
# Text columns that are not meant to be redacted again: the ids that make up the keys.
KEY_COLUMNS = {table: set(keys) for table, keys in store.SYNC_KEYS.items()}


def unclassified(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Columns in the database that `COLUMNS` does not list, per table."""
    found: dict[str, list[str]] = {}
    for table in COLUMNS:
        names = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        missing = [name for name in names if name not in COLUMNS[table]]
        if missing:
            found[table] = missing
    return found


@dataclass
class Op:
    sequence: int
    table: str
    key: list[Any]
    operation: str
    row: dict[str, Any] | None = None

    def wire(self) -> dict[str, Any]:
        body: dict[str, Any] = {"t": self.table, "op": self.operation, "key": self.key}
        if self.row is not None:
            body["row"] = self.row
        return body


@dataclass
class Batch:
    source_id: str
    ops: list[Op]
    drained: bool = False  # the queue held nothing else when this batch was read


def _strip(text: str) -> str:
    return text.replace("\x00", "")


def _clean_text(text: str, *, redact: bool) -> str:
    return redact_text(_strip(text)) if redact else _strip(text)


def prepare(table: str, row: dict[str, Any], warned: set[str]) -> dict[str, Any]:
    """The row as the cloud takes it: known columns typed, unknown ones left out, odd values in `extra`."""
    kinds = COLUMNS[table]
    keys = KEY_COLUMNS[table]
    out: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for name, value in row.items():
        kind = kinds.get(name)
        if kind is None:
            tag = f"{table}.{name}"
            if tag not in warned:
                warned.add(tag)
                logger.warning("column %s of telemetry.db is not classified for sync; it is not sent", tag)
            continue
        target = RENAMED.get(name, name)
        if value is None:
            out[target] = None
        elif kind == EXTRA:
            extra[name] = _extra_value(value)
        elif kind == TEXT and isinstance(value, str):
            out[target] = _clean_text(value, redact=name not in keys)
        elif kind == INT and isinstance(value, int):
            out[target] = int(value)
        elif kind == REAL and isinstance(value, (int, float)) and math.isfinite(value):
            out[target] = float(value)
        elif isinstance(value, float):  # NaN or infinity: Postgres has no use for them in a typed column
            out[target] = None
        else:  # a value of the wrong type (SQLite allows it): kept apart rather than failing the batch
            out[target] = None
            extra[name] = _extra_value(value)
    if extra:
        out["extra"] = extra
    return out


def _extra_value(value: Any) -> Any:
    if isinstance(value, str):
        return _clean_text(value, redact=True)
    if isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return "<unsupported>"


def clean_key(key: list[Any]) -> list[Any]:
    return [_strip(item) if isinstance(item, str) else item for item in key]


class Outbox:
    """The queue of one telemetry.db. Every method opens and closes its own short connection."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _reader(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 2000")
        return conn

    def _writer(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=2.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 2000")
        return conn

    def source_id(self) -> str:
        conn = self._reader()
        try:
            return str(conn.execute("SELECT source_id FROM sync_meta").fetchone()[0])
        finally:
            conn.close()

    def pending(self, skip: Collection[int] = ()) -> int:
        """Entries waiting, not counting those set aside (`skip`: a row the cloud refused)."""
        conn = self._reader()
        try:
            marks = ", ".join("?" for _ in skip)
            where = f" WHERE sequence NOT IN ({marks})" if skip else ""
            return int(conn.execute(f"SELECT COUNT(*) FROM sync_queue{where}", list(skip)).fetchone()[0])
        finally:
            conn.close()

    def unclassified(self) -> dict[str, list[str]]:
        conn = self._reader()
        try:
            return unclassified(conn)
        finally:
            conn.close()

    def read(self, warned: set[str], skip: Collection[int] = (), *, max_ops: int | None = None) -> Batch:
        """The oldest entries with their rows, all read in one snapshot.

        `drained` is true when the batch holds every entry there is, so that once the cloud confirms
        it the cloud copy equals the local database as of this snapshot."""
        limit = MAX_OPS if max_ops is None else max_ops
        conn = self._reader()
        try:
            conn.execute("BEGIN")
            source = str(conn.execute("SELECT source_id FROM sync_meta").fetchone()[0])
            ops: list[Op] = []
            size = 0
            left_out = 0
            for entry in conn.execute(
                "SELECT sequence, table_name, row_key, operation FROM sync_queue ORDER BY sequence"
            ):
                sequence = int(entry["sequence"])
                if sequence in skip or len(ops) >= limit or (ops and size >= MAX_BYTES):
                    left_out += 1
                    continue
                table, key = str(entry["table_name"]), json.loads(entry["row_key"])
                op = self._op(conn, sequence, table, key, str(entry["operation"]), warned)
                size += len(json.dumps(op.wire()))
                ops.append(op)
            return Batch(source, ops, drained=left_out == 0)
        finally:
            conn.close()

    @staticmethod
    def _op(conn: sqlite3.Connection, sequence: int, table: str, key: list[Any], operation: str, warned: set[str]) -> Op:
        if table not in COLUMNS:
            raise ValueError("unknown table in the queue")
        if operation == "upsert":
            where = " AND ".join(f'"{name}" = ?' for name in store.SYNC_KEYS[table])
            found = conn.execute(f"SELECT * FROM {table} WHERE {where}", key).fetchone()
            if found is not None:
                return Op(sequence, table, clean_key(key), "upsert", prepare(table, dict(found), warned))
            operation = "delete"  # cannot happen (a delete replaces the entry), and a delete is the safe answer
        return Op(sequence, table, clean_key(key), operation)

    def acknowledge(self, ops: list[Op]) -> None:
        """Takes the confirmed entries out, unless a row changed since (then its entry is newer)."""
        conn = self._writer()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("DELETE FROM sync_queue WHERE sequence = ?", [(op.sequence,) for op in ops])
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()
