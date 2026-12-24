"""telemetry.db and trace.db: schemas, forward-only migrations and connections.

Both files are SQLite in WAL mode with `auto_vacuum=INCREMENTAL` (set before the first table, the
only moment it can be). A migration is a list entry; a database is brought up to date by running the
entries after its `PRAGMA user_version`, each in its own transaction. Never edit an entry that has
shipped: add a new one.

`telemetry.db` holds no student text. `trace.db` holds the exact text and can be deleted,
excluded or locked down on its own.
"""

import sqlite3
from pathlib import Path

TELEMETRY_MIGRATIONS: list[str] = [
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


def open_writer(path: Path, migrations: list[str]) -> sqlite3.Connection:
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


def migrate(conn: sqlite3.Connection, migrations: list[str]) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise sqlite3.DatabaseError(
            f"database schema {version} is newer than this app knows ({len(migrations)})"
        )
    for number in range(version, len(migrations)):
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _statements(migrations[number]):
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
