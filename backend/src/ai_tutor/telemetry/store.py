"""telemetry.db and trace.db: schemas, forward-only migrations and connections.

Both files are SQLite in WAL mode with `auto_vacuum=INCREMENTAL` (set before the first table, the
only moment it can be). A migration is a list entry; a database is brought up to date by running the
entries after its `PRAGMA user_version`, each in its own transaction. Never edit an entry that has
shipped: add a new one.

`telemetry.db` holds no student text. `trace.db` holds the exact text and can be deleted,
excluded or locked down on its own.
"""

import json
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ai_tutor.common.path_redaction import redact_text, redact_value

Migration = str | Callable[[sqlite3.Connection], None]


def scrub_paths(conn: sqlite3.Connection) -> None:
    """Takes folder paths and OS user names out of the rows already stored, then vacuums so
    the old text is not left in free pages. Safe to run again. It runs outside a transaction and
    makes its own: the version is only raised after the vacuum."""
    conn.execute("PRAGMA secure_delete = ON")
    conn.execute("BEGIN IMMEDIATE")
    try:
        for table, (key,) in _SCRUBBED.items():
            texts = [r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[2].upper() == "TEXT" and r[1] != key]
            for column in texts:
                for rowid, value in conn.execute(f'SELECT rowid, "{column}" FROM {table} WHERE "{column}" IS NOT NULL').fetchall():
                    cleaned = _scrubbed(value, as_json=(table, column) == ("events", "payload"))
                    if cleaned != value:
                        conn.execute(f'UPDATE {table} SET "{column}" = ? WHERE rowid = ?', (cleaned, rowid))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("VACUUM")  # in WAL mode it writes through the log: checkpoint after it
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


_SCRUBBED = {"turns": ("turn_id",), "sessions": ("session_id",), "events": ("event_id",)}

# The key columns of every table that syncs to the cloud, in the order the cloud's primary key uses.
SYNC_KEYS: dict[str, tuple[str, ...]] = {
    "turns": ("turn_id",),
    "sessions": ("session_id",),
    "events": ("event_id",),
    "retrieval_hits": ("turn_id", "rank"),
    "turn_memory_used": ("turn_id", "memory_id"),
}


def add_sync_queue(conn: sqlite3.Connection) -> None:
    """The change queue the sync worker drains (ai_tutor/sync/rows.py).

    `sync_queue` holds one entry per changed row: its table, its key and whether the cloud copy has
    to be written or deleted. A row changed again replaces its entry, so the queue never holds more
    than one entry per row, however long the laptop is offline, and a delete is never merged away.
    Entries hold keys only, never row contents: the worker reads the row when it sends. The triggers
    see every write, including the janitor's purges and a profile's deletion. Rows already in the
    database are queued once here (the backfill). `sync_meta.source_id` names this database file:
    a database created anew gets a new one, so its rows never overwrite or delete older cloud rows.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("CREATE TABLE sync_meta (source_id TEXT NOT NULL)")
        conn.execute("INSERT INTO sync_meta VALUES (?)", (str(uuid.uuid4()),))
        conn.execute(
            "CREATE TABLE sync_queue ("
            " sequence INTEGER PRIMARY KEY AUTOINCREMENT,"
            " table_name TEXT NOT NULL,"
            " row_key TEXT NOT NULL,"
            " operation TEXT NOT NULL CHECK (operation IN ('upsert', 'delete')),"
            " UNIQUE (table_name, row_key))"
        )
        for table, keys in SYNC_KEYS.items():
            def key(prefix: str, keys: tuple[str, ...] = keys) -> str:
                return "json_array(" + ", ".join(prefix + name for name in keys) + ")"

            def replace(prefix: str, operation: str, table: str = table) -> str:
                value = key(prefix)
                return (
                    f"DELETE FROM sync_queue WHERE table_name = '{table}' AND row_key = {value}; "
                    f"INSERT INTO sync_queue (table_name, row_key, operation) VALUES ('{table}', {value}, '{operation}'); "
                )

            moved = " OR ".join(f"OLD.{name} IS NOT NEW.{name}" for name in keys)
            conn.execute(f"CREATE TRIGGER sync_{table}_insert AFTER INSERT ON {table} BEGIN {replace('NEW.', 'upsert')}END")
            conn.execute(f"CREATE TRIGGER sync_{table}_delete AFTER DELETE ON {table} BEGIN {replace('OLD.', 'delete')}END")
            conn.execute(
                f"CREATE TRIGGER sync_{table}_update AFTER UPDATE ON {table} BEGIN "
                f"DELETE FROM sync_queue WHERE table_name = '{table}' AND row_key = {key('OLD.')} AND ({moved}); "
                f"INSERT INTO sync_queue (table_name, row_key, operation) SELECT '{table}', {key('OLD.')}, 'delete' WHERE {moved}; "
                f"{replace('NEW.', 'upsert')}END"
            )
            conn.execute(
                f"INSERT INTO sync_queue (table_name, row_key, operation) SELECT '{table}', {key('')}, 'upsert' FROM {table}"
            )
        conn.execute(f"PRAGMA user_version = {len(TELEMETRY_MIGRATIONS)}")  # with the backfill: all or nothing
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _scrubbed(value: Any, *, as_json: bool) -> Any:
    if not isinstance(value, str):
        return value
    if as_json:
        try:
            return json.dumps(redact_value(json.loads(value)), default=str, ensure_ascii=False)
        except ValueError:
            pass
    return redact_text(value)


TELEMETRY_MIGRATIONS: list[Migration] = [
    """
    CREATE TABLE turns (
        turn_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        device_id TEXT,
        seq INTEGER,
        started_ms INTEGER NOT NULL,
        mode TEXT NOT NULL,
        answered_by TEXT NOT NULL,
        online_attempted INTEGER NOT NULL,
        online_error_code TEXT,
        fallback_reason TEXT,
        model TEXT NOT NULL,
        model_chain TEXT,
        status TEXT NOT NULL,
        error_code TEXT,
        failed_stage TEXT,
        interaction TEXT,
        template_set TEXT,
        question_chars INTEGER,
        answer_chars INTEGER,
        history_messages INTEGER,
        history_chars INTEGER,
        history_truncated INTEGER,
        passages_found INTEGER,
        passages_sent INTEGER,
        context_chars INTEGER,
        retrieval_ms INTEGER,
        top1_distance REAL,
        memories_injected INTEGER,
        memory_chars INTEGER,
        prompt_build_ms INTEGER,
        prompt_tokens INTEGER,
        completion_tokens INTEGER,
        cache_hit_tokens INTEGER,
        ttft_ms INTEGER,
        prefill_ms INTEGER,
        generation_ms INTEGER,
        load_ms INTEGER,
        total_ms INTEGER NOT NULL,
        tokens_per_sec REAL,
        guardrail_input TEXT,
        guardrail_output TEXT
    );
    CREATE INDEX turns_started ON turns(started_ms);
    CREATE INDEX turns_session ON turns(session_id, seq);
    CREATE INDEX turns_profile ON turns(profile_id, started_ms);

    CREATE TABLE retrieval_hits (
        turn_id TEXT NOT NULL,
        rank INTEGER NOT NULL,
        chunk_id TEXT NOT NULL,
        book_id TEXT,
        distance REAL,
        sent_in_prompt INTEGER NOT NULL,
        PRIMARY KEY (turn_id, rank)
    );

    CREATE TABLE turn_memory_used (
        turn_id TEXT NOT NULL,
        memory_id TEXT NOT NULL,
        PRIMARY KEY (turn_id, memory_id)
    );

    CREATE TABLE sessions (
        session_id TEXT PRIMARY KEY,
        profile_id TEXT NOT NULL,
        device_id TEXT,
        created_ms INTEGER NOT NULL,
        class INTEGER,
        subject TEXT,
        language TEXT
    );
    CREATE INDEX sessions_profile ON sessions(profile_id, created_ms);

    CREATE TABLE events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_ms INTEGER NOT NULL,
        level TEXT NOT NULL,
        event TEXT NOT NULL,
        profile_id TEXT,
        session_id TEXT,
        turn_id TEXT,
        request_id TEXT,
        payload TEXT
    );
    CREATE INDEX events_ts ON events(ts_ms);
    CREATE INDEX events_turn ON events(turn_id);
    CREATE INDEX events_session ON events(session_id);
    """,
    scrub_paths,  # privacy: no folder paths or OS user names in what was stored before
    add_sync_queue,  # the change queue and its triggers, with the backfill of the rows already here
]

TRACE_MIGRATIONS: list[str] = [
    """
    CREATE TABLE turn_trace (
        turn_id TEXT PRIMARY KEY,
        created_ms INTEGER NOT NULL,
        profile_id TEXT,
        session_id TEXT,
        student_query TEXT,
        response_text TEXT,
        llm_messages TEXT,
        rag_chunks TEXT,
        memories_used TEXT,
        history_message_ids TEXT,
        template_set TEXT,
        template_version TEXT,
        model TEXT,
        model_params TEXT,
        finish_reason TEXT,
        raw_error TEXT,
        skip_reason TEXT
    );
    CREATE INDEX turn_trace_created ON turn_trace(created_ms);
    """,
]

SCHEMA_VERSION = {"telemetry": len(TELEMETRY_MIGRATIONS), "trace": len(TRACE_MIGRATIONS)}


def open_writer(path: Path, migrations: "list[Migration] | list[str]") -> sqlite3.Connection:
    """Creates or upgrades the database and returns a connection for the writer thread."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    conn = sqlite3.connect(path, timeout=2.0, check_same_thread=False, isolation_level=None)
    try:
        if fresh:
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")  # only takes effect before any table
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 2000")
        migrate(conn, migrations)
    except BaseException:
        conn.close()
        raise
    return conn


def migrate(conn: sqlite3.Connection, migrations: "list[Migration] | list[str]") -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise sqlite3.DatabaseError(
            f"database schema {version} is newer than this app knows ({len(migrations)})"
        )
    for number in range(version, len(migrations)):
        entry = migrations[number]
        if callable(entry):
            entry(conn)
            conn.execute(f"PRAGMA user_version = {number + 1}")
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _statements(entry):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number + 1}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def open_reader(path: Path) -> sqlite3.Connection:
    """A read-only connection for the API; it cannot create or change anything."""
    conn = sqlite3.connect(
        f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2.0, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 2000")
    return conn


def _statements(script: str) -> list[str]:
    return [part.strip() for part in script.split(";") if part.strip()]
