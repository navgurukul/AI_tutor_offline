"""What the sync worker remembers, written whole or not at all.

`db_ids` are the turns inside the database snapshot last uploaded; `zip_ids` those that were
current when the last zip was built. They are sets of turn ids, not a rowid cursor: a turn that
arrives during an upload is not in the snapshot, so it stays pending; a deleted turn makes the
sets differ, so the next upload replaces the cloud copy.
"""

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

STATE_FILE = "sync_state.json"


@dataclass
class SyncState:
    path: Path
    db_ids: set[str] = field(default_factory=set)
    zip_ids: set[str] = field(default_factory=set)
    zip_every_n: int | None = None
    zip_every_n_at: float = 0.0
    last_success: float = 0.0

    @classmethod
    def load(cls, directory: Path) -> "SyncState":
        path = directory / STATE_FILE
        state = cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            state.db_ids = {str(i) for i in data.get("db_ids", [])}
            state.zip_ids = {str(i) for i in data.get("zip_ids", [])}
            n = data.get("zip_every_n")
            state.zip_every_n = n if valid_n(n) else None
            state.zip_every_n_at = float(data.get("zip_every_n_at", 0.0))
            state.last_success = float(data.get("last_success", 0.0))
        except (OSError, ValueError, TypeError, AttributeError):
            pass  # no state, or a damaged one: everything is pending, which is safe
        return state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = json.dumps({
            "db_ids": sorted(self.db_ids), "zip_ids": sorted(self.zip_ids),
            "zip_every_n": self.zip_every_n, "zip_every_n_at": self.zip_every_n_at,
            "last_success": self.last_success,
        })
        with temporary.open("w", encoding="utf-8") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(self.path)

    def remember_n(self, value: object) -> bool:
        """Keeps a valid N; a value below 1 (or not a whole number) is refused and the old one stays."""
        if not isinstance(value, int) or not valid_n(value):
            return False
        self.zip_every_n, self.zip_every_n_at = value, time.time()
        self.save()
        return True


def valid_n(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1
