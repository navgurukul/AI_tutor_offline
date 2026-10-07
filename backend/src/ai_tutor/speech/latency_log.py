"""Persistent JSONL records for completed and interrupted STT sessions."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Mapping

LOG_PATH = Path(__file__).resolve().parents[3] / "logs" / "stt_latency.jsonl"
_WRITE_LOCK = threading.Lock()


def append_latency_record(
    record: Mapping[str, object], path: Path | None = None
) -> None:
    """Append one complete JSON object without exposing audio payloads."""
    target = path or LOG_PATH
    line = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _WRITE_LOCK:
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
