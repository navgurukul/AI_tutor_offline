"""Reading the trace, reporting health, and the export zip.

The export is built from consistent snapshots: each database is copied with `VACUUM INTO` (never
by copying the file under a writer, and without the free pages that may still hold deleted rows),
the copy is checked with `PRAGMA integrity_check`, and every table found in the copy's
`sqlite_master` is written as CSV. `redacted` holds telemetry.db only. `full` adds trace.db,
tutor.db and the log files (without a deleted profile's lines, and with no folder path, user name
or token). The sync worker uploads a `full` export. It is reachable on this computer only.
Nothing from the environment, no token and no key ever goes in.
"""

import csv
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ai_tutor.common.errors import TutorError
from ai_tutor.common.path_redaction import redact_text, redact_value
from ai_tutor.telemetry import store
from ai_tutor.telemetry.config import DB_FILE, TRACE_FILE

if TYPE_CHECKING:
    from ai_tutor.telemetry.lifecycle import Telemetry

JSON_COLUMNS = ("llm_messages", "rag_chunks", "memories_used", "history_message_ids", "model_params")
LOG_PATTERNS = ("backend.log*", "debug.log*")


def read_trace(path: Path, turn_id: str, include: bool) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """(trace_status, trace). The status says whether text was kept and never contains any."""
    if not path.exists():
        return {"captured": False, "skip_reason": "not_recorded"}, None
    try:
        conn = store.open_reader(path)
    except sqlite3.Error:
        return {"captured": False, "skip_reason": "trace_unavailable"}, None
    try:
        row = conn.execute("SELECT * FROM turn_trace WHERE turn_id = ?", (turn_id,)).fetchone()
    except sqlite3.Error:
        return {"captured": False, "skip_reason": "trace_unavailable"}, None
    finally:
        conn.close()
    if row is None:
        return {"captured": False, "skip_reason": "not_recorded"}, None
    status = {"captured": row["skip_reason"] is None, "skip_reason": row["skip_reason"]}
    if not include:
        return status, None
    trace = {key: row[key] for key in row.keys()}
    for key in JSON_COLUMNS:
        if trace[key] is not None:
            trace[key] = json.loads(trace[key])
    return status, trace


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def health(telemetry: "Telemetry") -> dict[str, Any]:
    hub, settings = telemetry.hub, telemetry.settings
    degraded = hub.degraded()
    dropped = dict(hub.stats.dropped)

    def state(name: str, path: Path) -> str:
        if degraded[name]:
            return "degraded"
        return "ok" if path.exists() else "not_created_yet"

    databases = {
        "telemetry": {"state": state("telemetry", hub.telemetry_path), "size_bytes": _size(hub.telemetry_path),
                      "budget_bytes": settings.telemetry_budget_mb * 1048576, "error": degraded["telemetry"]},
        "trace": {"state": state("trace", hub.trace_path), "size_bytes": _size(hub.trace_path),
                  "budget_bytes": settings.trace_max_mb * 1048576, "error": degraded["trace"]},
    }
    bad = any(d["state"] == "degraded" for d in databases.values()) or sum(dropped.values()) > 0
    return {
        "status": "degraded" if bad else "ok",
        "enabled": True,
        "trace_capture": settings.trace_capture,
        "databases": databases,
        "queue": {"depth": hub.depth(), "capacity": settings.queue_size, "dropped": dropped,
                  "written": dict(hub.stats.written), "write_errors": hub.stats.write_errors},
        "retention": {"last_run": hub.janitor_last, "interval_s": settings.janitor_interval_s},
        "disk": {"free_mb": hub.free_disk_mb, "threshold_mb": settings.min_free_disk_mb, "trace_paused": hub.trace_paused},
        "sync": telemetry.sync.status() if telemetry.sync is not None else None,
    }


# --- the zip ---------------------------------------------------------------------------------


def _snapshot(source: Path, target: Path) -> None:
    """A compact copy: `VACUUM INTO` writes only live rows, so a deleted student's rows that are
    still in free pages of the source are not in the copy (the backup API would copy them)."""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        src.execute("VACUUM INTO ?", (str(target),))
    finally:
        src.close()
    dst = sqlite3.connect(target)
    try:
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise TutorError("EXPORT_FAILED", f"The snapshot of {source.name} failed its integrity check.", status=500)
    finally:
        dst.close()


def snapshot(source: Path, target: Path) -> None:
    """For the sync worker: the same compact, checked copy of one database."""
    _snapshot(source, target)


def _clean_log(source: Path, target: Path, purged: Any) -> None:
    """The log without the deleted profiles' lines, and with no folder path, user name or token."""
    with source.open(encoding="utf-8", errors="replace") as lines, target.open("w", encoding="utf-8") as out:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                out.write(redact_text(line))
                continue
            if purged is not None and isinstance(entry, dict) and purged.blocks(entry.get("profile_id")):
                continue
            out.write(json.dumps(redact_value(entry), ensure_ascii=False, default=str) + "\n")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _cell(value: Any) -> Any:
    return value.hex() if isinstance(value, bytes) else value


def build_zip(telemetry: "Telemetry", scope: str, parent: Path | None = None) -> Path:
    """Writes the export to a temporary file and returns its path. Runs off the event loop.
    `parent` is where the temporary folder is made (the sync worker's own folder)."""
    if parent is not None:
        parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="telemetry-export-", dir=parent))
    try:
        sources: list[tuple[str, Path]] = [("telemetry", telemetry.hub.telemetry_path)]
        if scope == "full":
            sources += [("trace", telemetry.hub.trace_path), ("tutor", telemetry.tutor_db)]
        manifest: dict[str, Any] = {
            "scope": scope, "device_id": telemetry.device_id, "app_version": telemetry.app_version,
            "schema_versions": {}, "tables": {}, "files": {},
        }
        zip_path = work / "export.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            def add(name: str, path: Path) -> None:
                archive.write(path, name)
                manifest["files"][name] = {"sha256": _sha256(path), "bytes": path.stat().st_size}

            for label, source in sources:
                if not source.exists():
                    continue
                copy = work / f"{label}.db"
                _snapshot(source, copy)
                conn = sqlite3.connect(copy)
                try:
                    manifest["schema_versions"][label] = conn.execute("PRAGMA user_version").fetchone()[0]
                    manifest["tables"][label] = {}
                    for table in _tables(conn):
                        cursor = conn.execute(f'SELECT * FROM "{table}"')
                        csv_path = work / f"{label}.{table}.csv"
                        rows = 0
                        with csv_path.open("w", newline="", encoding="utf-8") as file:
                            writer = csv.writer(file)
                            writer.writerow([d[0] for d in cursor.description])
                            for row in cursor:
                                writer.writerow([_cell(v) for v in row])
                                rows += 1
                        manifest["tables"][label][table] = rows
                        add(f"{label}/{table}.csv", csv_path)
                finally:
                    conn.close()
                add(f"{label}/{label}.db", copy)
            if scope == "full" and telemetry.log_dir.exists():
                purged = telemetry.hub.purge
                for pattern in LOG_PATTERNS:
                    for log in sorted(telemetry.log_dir.glob(pattern)):
                        cleaned = work / f"log-{log.name}"
                        _clean_log(log, cleaned, purged)
                        add(f"logs/{log.name}", cleaned)
            archive.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
        return zip_path
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def stream_and_delete(path: Path) -> Iterator[bytes]:
    try:
        with path.open("rb") as file:
            for block in iter(lambda: file.read(1 << 16), b""):
                yield block
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)


__all__ = ["DB_FILE", "TRACE_FILE", "build_zip", "health", "read_trace", "stream_and_delete"]
