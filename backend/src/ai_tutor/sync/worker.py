"""The sync worker: one thread, one sync at a time, retrying with backoff.

Every `sync_interval_s` (10 s) it looks, locally and cheaply, for turns that are new since the last
upload. Only when there is something to send does it touch the network:

* the database: a `VACUUM INTO` snapshot is uploaded, never the live WAL file, after new turns, at
  start and after a reconnect;
* a Full export zip: every N new turns since the last zip that went up (N comes from Supabase, is
  cached, and is read again every `sync_refresh_s` and after a reconnect), and at start or after a
  reconnect when turns are unsynced. Only the latest two zips stay in the cloud.

Nothing is uploaded until the privacy migration and cleanup have succeeded, and never for a
profile that was deleted: a deletion bumps a counter that a sync already running checks before
each upload, and a pending deletion first removes every cloud zip, then uploads a clean database
and zip, and only then clears `purge_pending`.
"""

import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ai_tutor.sync import endpoint as endpoints
from ai_tutor.sync.client import Client, Refused, SyncError, Unreachable
from ai_tutor.sync.state import SyncState
from ai_tutor.telemetry import export, privacy, purge, store
from ai_tutor.telemetry.config import DB_FILE

if TYPE_CHECKING:
    from ai_tutor.telemetry.lifecycle import Telemetry

logger = logging.getLogger("ai_tutor.sync")

DEFAULT_ZIP_EVERY_N = 20  # while the server has not yet told this laptop its own
KEEP_ZIPS = 2
BACKOFF_BASE_S = 10.0
BACKOFF_MAX_S = 300.0


class Stale(SyncError):
    """A profile was deleted while this sync was running: its data must not go up."""


class Blocked(SyncError):
    """The privacy migration or cleanup is not done: nothing may go up."""


class SyncWorker:
    def __init__(
        self, telemetry: "Telemetry", *, environ: Mapping[str, str] | None = None,
        client_factory: Callable[[str, str], Client] = Client,
    ) -> None:
        self._telemetry = telemetry
        self._settings = telemetry.settings
        self._directory = telemetry.hub.directory
        self._state = SyncState.load(self._directory)
        self._environ = environ
        self._client_factory = client_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()  # one sync at a time
        self._needs_full = True  # a start counts as a reconnect: the database goes up, and a zip if turns are unsynced
        self._failures = 0
        self._warned: set[str] = set()
        self.state_name = "starting"
        self.backoff_base_s = BACKOFF_BASE_S

    # --- the thread --------------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="telemetry-sync", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _delay(self) -> float:
        if not self._failures:
            return self._settings.sync_interval_s
        return min(max(self._settings.sync_interval_s, self.backoff_base_s * 2 ** (self._failures - 1)), BACKOFF_MAX_S)

    def _run(self) -> None:
        while not self._stop.wait(self._delay()):
            try:
                result = self.sync_once()
                self._failures = self._failures + 1 if result == "refused" else 0
            except SyncError as error:
                self._failures += 1
                self._needs_full = True
                self.state_name = "offline" if isinstance(error, Unreachable) else "retrying"
                logger.info("sync will retry: %s", error)
            except Exception:  # noqa: BLE001 - the tutor never depends on this thread
                self._failures += 1
                self.state_name = "retrying"
                logger.warning("sync failed unexpectedly", exc_info=True)

    def status(self) -> dict[str, Any]:
        pending, _ = self._purge_state()
        return {"state": self.state_name, "last_success": self._state.last_success or None, "purge_pending": pending}

    # --- one sync ----------------------------------------------------------------------------

    def sync_once(self) -> str:
        """One pass. Returns idle, synced, waiting, unconfigured, refused or stale; raises SyncError to retry."""
        with self._lock:
            return self._sync()

    def _purge_state(self) -> tuple[bool, int]:
        state = self._telemetry.hub.purge
        return state.snapshot() if state is not None else (False, 0)

    def _problems(self) -> list[str]:
        telemetry = self._telemetry
        return privacy.problems(self._directory, telemetry.log_dir, telemetry.hub.purge, packaged=telemetry.packaged)

    def _warn_once(self, key: str, message: str, *, loud: bool) -> None:
        if key in self._warned:
            return
        self._warned.add(key)
        (logger.warning if loud else logger.debug)(message)

    def _sync(self) -> str:
        problems = self._problems()
        if problems:
            self.state_name = "waiting"
            self._warn_once("privacy:" + "; ".join(problems), "sync is waiting: " + "; ".join(problems), loud=True)
            return "waiting"
        self._warned = {w for w in self._warned if not w.startswith("privacy:")}
        found, reason = endpoints.resolve(
            self._settings.sync_url, self._telemetry.tutor_db, packaged=self._telemetry.packaged,
            **({"environ": self._environ} if self._environ is not None else {}),
        )
        if found is None:
            self.state_name = "unconfigured"
            self._needs_full = True
            self._warn_once("config:" + reason, "telemetry sync is not running: " + reason, loud=self._telemetry.packaged or reason == endpoints.PARTIAL)
            return "unconfigured"
        self._warned = {w for w in self._warned if not w.startswith("config:")}
        client = self._client_factory(found.url, found.token)
        pending, epoch = self._purge_state()
        try:
            result = self._purge_cycle(client, epoch) if pending else self._normal_cycle(client, epoch)
        except Refused:
            self.state_name = "refused"
            self._needs_full = True
            self._warn_once("refused", "telemetry sync was refused: this laptop's token is unknown or turned off", loud=self._telemetry.packaged)
            return "refused"
        except (Stale, Blocked):
            self.state_name = "waiting"
            return "stale"
        self.state_name = "ok" if result in ("synced", "idle") else result
        return result

    # --- local reads -------------------------------------------------------------------------

    def _database(self) -> Path:
        return self._directory / DB_FILE

    @staticmethod
    def _ids_in(path: Path) -> set[str]:
        try:
            conn = store.open_reader(path)
            try:
                return {row[0] for row in conn.execute("SELECT turn_id FROM turns")}
            finally:
                conn.close()
        except Exception as error:  # noqa: BLE001
            raise SyncError(f"telemetry.db cannot be read ({type(error).__name__})") from None

    def _turn_ids(self) -> set[str]:
        return self._ids_in(self._database()) if self._database().exists() else set()

    def _work_dir(self) -> Path:
        work = self._directory / purge.SYNC_DIR
        work.mkdir(parents=True, exist_ok=True)
        return work

    def _guard(self, epoch: int) -> None:
        """Right before bytes leave: the privacy gate holds and no profile was deleted meanwhile."""
        if self._problems():
            raise Blocked("privacy check failed")
        if self._purge_state()[1] != epoch:
            raise Stale("a profile was deleted during this sync")

    # --- the two kinds of cycle --------------------------------------------------------------

    def _normal_cycle(self, client: Client, epoch: int) -> str:
        if not self._database().exists():
            return "idle"
        ids = self._turn_ids()
        state = self._state
        db_pending = self._needs_full or ids != state.db_ids
        unzipped = len(ids - state.zip_ids)
        n = state.zip_every_n
        refresh_due = n is None or time.time() - state.zip_every_n_at >= self._settings.sync_refresh_s
        if not (db_pending or refresh_due or (n is not None and unzipped >= n)):
            return "idle"
        reply = client.config()
        if "zip_every_n" in reply and not state.remember_n(reply["zip_every_n"]):
            logger.warning("the server's zip interval is not a whole number of at least 1; keeping %s", state.zip_every_n or DEFAULT_ZIP_EVERY_N)
        n = state.zip_every_n or DEFAULT_ZIP_EVERY_N
        zip_due = unzipped >= n or (self._needs_full and unzipped > 0)
        if not (db_pending or zip_due):
            return "idle"
        if db_pending:
            self._upload_database(client, epoch)
        if zip_due:
            self._upload_zip(client, epoch, ids)
        self._needs_full = False
        state.last_success = time.time()
        state.save()
        return "synced"

    def _purge_cycle(self, client: Client, epoch: int) -> str:
        if not self._telemetry.hub.purges_done():
            return "waiting"  # the local rows are still being deleted
        self._guard(epoch)
        client.prune_zips(0)  # every zip of this laptop, old data and all
        if self._database().exists():
            self._upload_database(client, epoch)
        self._upload_zip(client, epoch, self._turn_ids())
        state = self._telemetry.hub.purge
        if state is None or state.clear_pending(epoch):
            self._needs_full = False
            self._state.last_success = time.time()
            self._state.save()
            return "synced"
        return "stale"  # another profile was deleted meanwhile: the next pass purges again

    # --- uploads -----------------------------------------------------------------------------

    def _upload_database(self, client: Client, epoch: int) -> None:
        snapshot = self._work_dir() / f"telemetry-{uuid.uuid4().hex}.db"
        try:
            export.snapshot(self._database(), snapshot)
            ids = self._ids_in(snapshot)  # what is in the file, not what has arrived since
            self._guard(epoch)
            client.upload("telemetry.db", snapshot)
            self._state.db_ids = ids
            self._state.save()
        finally:
            _remove(snapshot)

    def _upload_zip(self, client: Client, epoch: int, ids: set[str]) -> None:
        built = export.build_zip(self._telemetry, "full", parent=self._work_dir())
        try:
            self._guard(epoch)
            now = datetime.now(UTC)
            stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"
            client.upload("export", built, timestamp=stamp)
            self._state.zip_ids = set(ids)
            self._state.save()
            client.prune_zips(KEEP_ZIPS)
        finally:
            shutil.rmtree(built.parent, ignore_errors=True)


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def start(telemetry: "Telemetry | None") -> SyncWorker | None:
    """Starts the worker with the app. None when telemetry is off, or in development when the profile turns sync off."""
    if telemetry is None or not telemetry.settings.sync:
        return None
    worker = SyncWorker(telemetry)
    worker.start()
    telemetry.sync = worker
    return worker
