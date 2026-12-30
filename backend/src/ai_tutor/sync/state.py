"""What the sync worker remembers, written whole or not at all.

`zip_ids` are the turns that were current when the last zip was built: a set of turn ids, not a
rowid cursor, so a deleted turn makes the set differ. `batch_counter` numbers every request that
changes cloud rows; the server ignores one that is not newer than the last it applied for that
database, so a request that was delayed on the network cannot undo a later one. `confirmed` are the
databases (by their `source_id`) whose queue was once fully sent and confirmed; `last_source` is the
database last synced, which a profile deletion still needs when the file is gone. What rows are
still to be sent is not here: it is the queue inside telemetry.db.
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
    zip_ids: set[str] = field(default_factory=set)
    zip_every_n: int | None = None
    zip_every_n_at: float = 0.0
    last_success: float = 0.0
    batch_counter: int = 0
    confirmed: set[str] = field(default_factory=set)
    last_source: str = ""
    tainted: set[str] = field(default_factory=set)  # zips uploaded while a profile was being deleted: to be removed

    @classmethod
    def load(cls, directory: Path) -> "SyncState":
        path = directory / STATE_FILE
        state = cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            state.zip_ids = {str(i) for i in data.get("zip_ids", [])}
            n = data.get("zip_every_n")
            state.zip_every_n = n if valid_n(n) else None
            state.zip_every_n_at = float(data.get("zip_every_n_at", 0.0))
            state.last_success = float(data.get("last_success", 0.0))
            counter = data.get("batch_counter", 0)
            state.batch_counter = counter if isinstance(counter, int) and not isinstance(counter, bool) and counter >= 0 else 0
            state.confirmed = {str(i) for i in data.get("confirmed", [])}
            state.last_source = str(data.get("last_source", ""))
            state.tainted = {str(i) for i in data.get("tainted", [])}
        except (OSError, ValueError, TypeError, AttributeError):
            pass  # no state, or a damaged one: the server's reply to the first batch corrects the counter
        return state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = json.dumps({
            "zip_ids": sorted(self.zip_ids),
            "zip_every_n": self.zip_every_n, "zip_every_n_at": self.zip_every_n_at,
            "last_success": self.last_success, "batch_counter": self.batch_counter,
            "confirmed": sorted(self.confirmed), "last_source": self.last_source, "tainted": sorted(self.tainted),
        })
        with temporary.open("w", encoding="utf-8") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(self.path)

    def next_batch_id(self, at_least: int = 0) -> int:
        """A number no earlier request used, saved before it is sent so a restart never reuses it."""
        self.batch_counter = max(self.batch_counter, at_least) + 1
        self.save()
        return self.batch_counter


    def remember_n(self, value: object) -> bool:
        """Keeps a valid N; a value below 1 (or not a whole number) is refused and the old one stays."""
        if not isinstance(value, int) or not valid_n(value):
            return False
        self.zip_every_n, self.zip_every_n_at = value, time.time()
        self.save()
        return True


def valid_n(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1
