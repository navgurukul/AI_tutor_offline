"""Persistent JSONL records for STT sessions.

The application runs one Uvicorn worker and one recognition stream at a time. The
process-wide lock serializes session writers and rotation within that process; this
file writer must not be shared by multiple backend worker processes.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Mapping

DEFAULT_LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
_WRITE_LOCK = threading.Lock()
MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3


def default_log_path() -> Path:
    """Beside tutor-api's other logs: AITUTOR_LOG_DIR (02 §8), else backend/logs in a checkout.
    The installed app is read-only to students, so it must never fall back to its own folder."""
    return Path(os.environ.get("AITUTOR_LOG_DIR") or DEFAULT_LOG_DIR) / "stt_latency.jsonl"


def _rotate(target: Path) -> None:
    """Rotate one JSONL file while holding the process-wide writer lock."""
    oldest = target.with_name(f"{target.name}.{BACKUP_COUNT}")
    oldest.unlink(missing_ok=True)
    for index in range(BACKUP_COUNT - 1, 0, -1):
        source = target.with_name(f"{target.name}.{index}")
        if source.exists():
            source.replace(target.with_name(f"{target.name}.{index + 1}"))
    if target.exists():
        target.replace(target.with_name(f"{target.name}.1"))


def append_latency_record(record: Mapping[str, object], path: Path | None = None) -> None:
    """Append one complete JSON object, rotating old records within a bounded retention."""
    target = path or default_log_path()
    line = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _WRITE_LOCK:
        if target.exists() and target.stat().st_size + len(line) > MAX_LOG_BYTES:
            _rotate(target)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            written = 0
            while written < len(line):
                count = os.write(descriptor, line[written:])
                if count == 0:
                    raise OSError("Could not append the complete STT latency record.")
                written += count
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


async def append_latency_record_async(
    record: Mapping[str, object], path: Path | None = None
) -> None:
    """Write and fsync on a worker thread; callers await completion for backpressure.

    A separate queue is unnecessary for the documented single-worker local deployment:
    the recognition service admits only one active stream and every write is awaited.
    """
    await asyncio.to_thread(append_latency_record, record, path)
