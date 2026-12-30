"""The sync worker: one thread, one sync at a time, retrying with backoff.

Every `sync_interval_s` (10 s) it looks, locally and cheaply, for something to send. Only when there
is does it touch the network:

* rows: the changes SQLite's triggers queued in telemetry.db (`rows.py`), in order, in batches of a
  limited size. The cloud applies each batch whole or not at all and ignores one older than what it
  already holds, so a request that was lost, repeated or delayed does no harm. A queue entry is
  removed only after its batch was confirmed. A laptop that was offline, or an app that was stopped,
  simply finds its queue again. Rows that were already in the database when this began were queued
  once by the migration, so they go up the same way;
* a Full export zip: every N new turns since the last zip that went up (N comes from Supabase, is
  cached, and is read again every `sync_refresh_s` and after a reconnect), and at start or after a
  reconnect when turns are unsynced. Only the latest two zips stay in the cloud.

Nothing is sent until the privacy migration and cleanup have succeeded, and never for a profile that
was deleted: a deletion bumps a counter that a sync already running checks before each request. A
pending deletion first deletes that profile's rows in the cloud (by the hash of its id, also the
rows whose events name one of its ids) and a legacy `telemetry.db` that an older app may have uploaded,
then builds and uploads a zip without the profile, keeps the latest two zips as after N turns, resets
the N-turn count, and only then clears `purge_pending`. No cloud zip is deleted before the new one is
up: offline, or after a failed upload, the deletion just stays pending and is retried. The previous
zip holds the deleted profile until that pruning. A zip that went up while a profile was being deleted
is removed again.

A database that is recreated gets a new source id and so new cloud rows; nothing is ever deleted
in the cloud only because rows are missing here.
"""

import logging
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ai_tutor.sync import endpoint as endpoints
from ai_tutor.sync.client import Client, Refused, Rejected, SyncError, Unreachable
from ai_tutor.sync.rows import Op, Outbox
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
MAX_BATCHES_PER_PASS = 100
BATCH_ATTEMPTS = 3
LEGACY_DATABASE = "telemetry.db"  # what older apps uploaded: only ever deleted, for a deleted profile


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
        self._needs_full = True  # a start counts as a reconnect: a zip goes up if turns are unsynced
        self._failures = 0
        self._warned: set[str] = set()
        self._column_warnings: set[str] = set()
        self._skipped: set[int] = set()  # queue entries the cloud refuses as they are: set aside until a restart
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
        database = self._database()
        if not database.exists():
            return "idle"
        outbox = Outbox(database)
        try:
            source = outbox.source_id()
            queued = outbox.pending(self._skipped)
        except sqlite3.Error as error:
            raise SyncError(f"telemetry.db cannot be read ({type(error).__name__})") from None
        state = self._state
        rows_due = queued > 0 or (source not in state.confirmed and not self._skipped)
        ids = self._turn_ids()
        unzipped = len(ids - state.zip_ids)
        n = state.zip_every_n
        refresh_due = n is None or time.time() - state.zip_every_n_at >= self._settings.sync_refresh_s
        if not (rows_due or refresh_due or (n is not None and unzipped >= n) or (self._needs_full and unzipped > 0)):
            return "idle"
        reply = client.config()
        if "zip_every_n" in reply and not state.remember_n(reply["zip_every_n"]):
            logger.warning("the server's zip interval is not a whole number of at least 1; keeping %s", state.zip_every_n or DEFAULT_ZIP_EVERY_N)
        n = state.zip_every_n or DEFAULT_ZIP_EVERY_N
        zip_due = unzipped >= n or (self._needs_full and unzipped > 0)
        if not (rows_due or zip_due):
            return "idle"
        if rows_due:
            self._send_rows(client, epoch, outbox)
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
        self._remove_tainted(client)
        tombstones = self._telemetry.hub.purge
        digests = sorted(tombstones.tombstones) if tombstones is not None else []
        source = self._source_id()
        if digests and source:
            self._post(epoch, lambda batch_id: client.sync_purge(source, batch_id, digests))
        client.delete_files([LEGACY_DATABASE])  # a database file an older app uploaded may hold the profile
        # A zip without the profile goes up now and the cloud keeps the latest two, as after N turns. The
        # previous zip still holds the profile until a later zip prunes it; nothing is deleted before the
        # new one is up, so an offline laptop or a failed upload only waits.
        self._upload_zip(client, epoch, self._turn_ids())
        if tombstones is None or tombstones.clear_pending(epoch):
            self._needs_full = False
            self._state.last_success = time.time()
            self._state.save()
            return "synced"
        return "stale"  # another profile was deleted meanwhile: the next pass purges again

    def _source_id(self) -> str:
        """The database's source id; when the file is gone, the one last synced (or none)."""
        if self._database().exists():
            try:
                return Outbox(self._database()).source_id()
            except sqlite3.Error as error:
                raise SyncError(f"telemetry.db cannot be read ({type(error).__name__})") from None
        return self._state.last_source

    # --- rows --------------------------------------------------------------------------------

    def _send_rows(self, client: Client, epoch: int, outbox: Outbox) -> None:
        """Batches in order until the queue is empty (or this pass has sent enough)."""
        for _ in range(MAX_BATCHES_PER_PASS):
            batch = outbox.read(self._column_warnings, self._skipped)
            if not batch.ops and (batch.source_id in self._state.confirmed or not batch.drained):
                return
            confirmed = self._deliver(client, epoch, outbox, batch.source_id, batch.ops, batch.drained)
            if confirmed and batch.drained:
                self._state.confirmed.add(batch.source_id)
                self._state.save()
            if batch.drained or not confirmed:
                return

    def _deliver(self, client: Client, epoch: int, outbox: Outbox, source: str, ops: list[Op], drained: bool) -> bool:
        """Sends `ops` and takes confirmed ones out of the queue. A batch the server refuses as it
        is (a row it cannot take) is halved until the one row is found and set aside, so one bad
        row never holds back the others. True when all of `ops` were confirmed."""
        try:
            self._post(epoch, lambda batch_id: client.sync_batch(source, batch_id, [op.wire() for op in ops], drained))
        except Rejected:
            if not ops:
                raise
            if len(ops) == 1:
                self._skipped.add(ops[0].sequence)
                logger.warning("the cloud refused one row of %s; it is set aside until the app restarts", ops[0].table)
                return False
            middle = len(ops) // 2
            first = self._deliver(client, epoch, outbox, source, ops[:middle], False)
            second = self._deliver(client, epoch, outbox, source, ops[middle:], drained and first)
            return first and second
        outbox.acknowledge(ops)
        self._state.last_source = source
        return True

    def _post(self, epoch: int, send: Callable[[int], dict[str, Any]]) -> None:
        """One request that changes cloud rows, with a number newer than any before it. A server that
        already holds a newer one says so and the request is made again with a higher number."""
        at_least = 0
        for _ in range(BATCH_ATTEMPTS):
            self._guard(epoch)
            reply = send(self._state.next_batch_id(at_least))
            if reply.get("status") == "applied":
                return
            if reply.get("status") != "stale":
                raise SyncError("unexpected reply")
            last = reply.get("last_batch_id")
            at_least = last if isinstance(last, int) and not isinstance(last, bool) else self._state.batch_counter
        raise SyncError("the server keeps holding a newer batch")

    # --- uploads -----------------------------------------------------------------------------

    def _remove_tainted(self, client: Client) -> None:
        """Zips that went up while a profile was being deleted may hold it: they are removed first."""
        if self._state.tainted:
            client.delete_files(sorted(self._state.tainted))
            self._state.tainted.clear()
            self._state.save()

    def _upload_zip(self, client: Client, epoch: int, ids: set[str]) -> None:
        built = export.build_zip(self._telemetry, "full", parent=self._work_dir())
        try:
            self._guard(epoch)
            now = datetime.now(UTC)
            stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"
            client.upload("export", built, timestamp=stamp)
            if self._purge_state()[1] != epoch:
                # A profile was deleted while the zip was on its way: it may hold the profile, so it goes again
                # (and is remembered, if that fails) and the zip that follows the deletion replaces it.
                name = f"export-{stamp}.zip"
                self._state.tainted.add(name)
                self._state.save()
                client.delete_files([name])
                self._state.tainted.discard(name)
                self._state.save()
                raise Stale("a profile was deleted while a zip was uploaded")
            self._state.zip_ids = set(ids)
            self._state.save()
            client.prune_zips(KEEP_ZIPS)
        finally:
            shutil.rmtree(built.parent, ignore_errors=True)


def start(telemetry: "Telemetry | None") -> SyncWorker | None:
    """Starts the worker with the app. None when telemetry is off, or in development when the profile turns sync off."""
    if telemetry is None or not telemetry.settings.sync:
        return None
    worker = SyncWorker(telemetry)
    worker.start()
    telemetry.sync = worker
    return worker
