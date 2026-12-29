"""Installed apps never keep a student's exact words, and nothing leaves before that is true.

`cleanup_installed` deletes text an earlier build or profile captured: trace.db rows with text,
prompts.jsonl and old full exports. `problems` is the gate the sync worker asks
before every upload: telemetry.db must be migrated (folder paths and user names scrubbed and
vacuumed), no deleted profile may be left in a database, and in an installed app no text file
may exist.
"""

import logging
import shutil
import sqlite3
import tempfile
from pathlib import Path

from ai_tutor.telemetry import purge, store
from ai_tutor.telemetry.config import DB_FILE, TRACE_FILE

logger = logging.getLogger("ai_tutor.telemetry")

PROMPTS_FILE = "prompts.jsonl"
EXPORT_TEMP_PREFIX = "telemetry-export-"
TEXT_COLUMNS = ("student_query", "response_text", "llm_messages", "rag_chunks", "memories_used", "raw_error")


def trace_holds_text(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return True
    try:
        test = " OR ".join(f"{c} IS NOT NULL" for c in TEXT_COLUMNS)
        return conn.execute(f"SELECT 1 FROM turn_trace WHERE {test} LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return True  # unreadable: not known to be clean
    finally:
        conn.close()


def _remove(path: Path) -> bool:
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        logger.warning("could not remove %s", path.name)
        return False


def text_files(directory: Path, log_dir: Path) -> list[Path]:
    """Files an installed app must not have: captured text and local exports."""
    found = [p for p in directory.glob("*.zip")]
    found += list(log_dir.glob(PROMPTS_FILE + "*"))
    found += list(Path(tempfile.gettempdir()).glob(EXPORT_TEMP_PREFIX + "*"))
    return found


def cleanup_installed(directory: Path, log_dir: Path) -> bool:
    """True when nothing a student wrote is left on disk. Runs before telemetry starts writing."""
    ok = True
    trace = directory / TRACE_FILE
    if trace_holds_text(trace):
        for suffix in ("", "-wal", "-shm", "-journal"):
            ok &= _remove(trace.with_name(trace.name + suffix))
    for path in text_files(directory, log_dir):
        ok &= _remove(path)
    ok &= _remove(directory / purge.SYNC_DIR)
    return ok


def problems(directory: Path, log_dir: Path, state: "purge.PurgeState | None", *, packaged: bool) -> list[str]:
    """Why nothing may be uploaded yet; empty when it may."""
    found: list[str] = []
    database = directory / DB_FILE
    if database.exists():
        try:
            conn = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
            finally:
                conn.close()
            if version < store.SCHEMA_VERSION["telemetry"]:
                found.append("the privacy migration of telemetry.db has not run")
        except sqlite3.Error:
            found.append("telemetry.db cannot be read")
    if state is not None:
        found += purge.leftovers(state)
    if packaged:
        if trace_holds_text(directory / TRACE_FILE):
            found.append("trace.db holds text")
        found += [f"{p.name} holds text" for p in text_files(directory, log_dir) if p.exists()]
    return found
