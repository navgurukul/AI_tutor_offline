"""The sync worker against a fake Supabase: rows that mirror telemetry.db, offline and back, restarts,
repeats, partial batches, backfill, deletions, and the zip every N turns."""

import io
import json
import logging
import sqlite3
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.sync import rows as sync_rows
from ai_tutor.sync.client import Client, SyncError
from ai_tutor.sync.tests.fake_server import TOKEN, FakeSupabase
from ai_tutor.sync.worker import SyncWorker
from ai_tutor.telemetry import privacy, retention, store
from ai_tutor.telemetry.tests.harness import CANARY_QUERY, Harness, harness

ENV = {"AITUTOR_LLM_API_KEY": TOKEN}


@dataclass
class Rig:
    h: Harness
    fake: FakeSupabase

    def worker(self, environ: dict[str, str] | None = None) -> SyncWorker:
        return SyncWorker(self.h.app.state.telemetry, environ=ENV if environ is None else environ)

    def turns(self, profile_id: str, count: int) -> list[str]:
        session = self.h.session(profile_id)
        ids = [self.h.ask(profile_id, session, f"What is inertia {i}")["turn_id"] for i in range(count)]
        self.h.flush()
        return ids

    def cloud_blobs(self, skip: set[str] | frozenset[str] = frozenset()) -> bytes:
        """Everything in the fake cloud: its rows, and the bucket with zips opened (except `skip`)."""
        parts = [self.fake.rows_blob()]
        for name, data in self.fake.files.items():
            if name in skip:
                continue
            parts.append(data)
            if name.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    parts += [archive.read(n) for n in archive.namelist()]
        return b"\n".join(parts)

    def local_blobs(self) -> bytes:
        """Every file telemetry keeps or has written beside its databases, and the logs."""
        parts = []
        for folder in (self.h.directory, self.h.log_dir):
            for path in folder.rglob("*"):
                if path.is_file():
                    parts.append(path.read_bytes())
        return b"\n".join(parts)

    @property
    def database(self) -> Path:
        return self.h.directory / "telemetry.db"

    def sql(self, statement: str, *params: Any) -> None:
        """A change made to telemetry.db, as the writer or the janitor would make it."""
        self.h.flush()
        conn = sqlite3.connect(self.database, timeout=5)
        try:
            conn.execute(statement, params)
            conn.commit()
        finally:
            conn.close()

    def queue(self) -> list[tuple[str, list[Any], str]]:
        self.h.flush()
        conn = sqlite3.connect(self.database)
        try:
            return [(t, json.loads(k), o) for t, k, o in conn.execute(
                "SELECT table_name, row_key, operation FROM sync_queue ORDER BY sequence")]
        finally:
            conn.close()

    def local(self) -> dict[str, dict[tuple, dict[str, Any]]]:
        """What the cloud must hold: every row of telemetry.db as the sender prepares it."""
        self.h.flush()
        conn = sqlite3.connect(self.database)
        conn.row_factory = sqlite3.Row
        try:
            return {
                table: {
                    tuple(row[k] for k in keys): sync_rows.prepare(table, dict(row), set())
                    for row in conn.execute(f"SELECT * FROM {table}")
                }
                for table, keys in store.SYNC_KEYS.items()
            }
        finally:
            conn.close()

    def cloud(self) -> dict[str, dict[tuple, dict[str, Any]]]:
        out: dict[str, dict[tuple, dict[str, Any]]] = {}
        for table in store.SYNC_KEYS:
            out[table] = {
                key: {k: v for k, v in row.items() if k != "payload_json"} for key, row in self.fake.table(table).items()
            }
        return out

    def assert_mirrored(self) -> None:
        local, cloud = self.local(), self.cloud()
        for table in store.SYNC_KEYS:
            assert cloud[table] == local[table], table
        assert self.queue() == []


def settle(worker: SyncWorker, passes: int = 30) -> None:
    for _ in range(passes):
        if worker.sync_once() == "idle":
            return
    raise AssertionError("the sync does not settle")


@contextmanager
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **telemetry: Any) -> Iterator[Rig]:
    fake = FakeSupabase()
    try:
        with harness(tmp_path, monkeypatch, telemetry={"sync_url": fake.url, **telemetry}) as h:
            yield Rig(h, fake)
    finally:
        fake.close()


# --- rows mirror the database ----------------------------------------------------------------


def test_offline_then_online(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 3)
        r.fake.online = False
        worker = r.worker()
        with pytest.raises(SyncError):
            worker.sync_once()
        assert r.fake.uploads == [] and not any(r.fake.rows.values())
        queued = len(r.queue())
        assert queued > 0  # waiting in the database, not lost
        r.fake.online = True
        assert worker.sync_once() == "synced"
        r.assert_mirrored()
        assert len(r.fake.zips) == 1  # a reconnect sends the zip too
        assert "telemetry.db" not in r.fake.files and "telemetry.db" not in r.fake.uploads  # the file is no longer uploaded
        calls = len(r.fake.calls)
        assert worker.sync_once() == "idle" and len(r.fake.calls) == calls  # nothing new: no network


def test_the_cloud_mirrors_inserts_updates_deletes_and_janitor_purges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        r.turns(a, 3)
        r.turns(b, 2)
        worker = r.worker()
        settle(worker)
        r.assert_mirrored()
        assert r.cloud()["turns"] and r.cloud()["sessions"] and r.cloud()["events"] and r.cloud()["retrieval_hits"]

        r.sql("UPDATE turns SET total_ms = total_ms + 7, status = 'failed' WHERE profile_id = ?", a)  # updates
        r.sql("UPDATE sessions SET subject = 'maths' WHERE profile_id = ?", b)
        r.sql("DELETE FROM retrieval_hits WHERE rank = 1")  # deletes, of rows with a composite key too
        r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (1, 'INFO', 'x.valid', '{\"a\": [1, 2]}')")
        r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (2, 'INFO', 'x.broken', 'not {json')")
        settle(worker)
        r.assert_mirrored()
        assert {row["payload"] for row in r.cloud()["events"].values() if row["event"] == "x.broken"} == {"not {json"}

        before = len(r.cloud()["events"])
        purged = retention.run_janitor(r.h.app.state.telemetry.hub, now_ms=10**13)["events_purged"]  # the janitor
        assert purged > 0
        settle(worker)
        r.assert_mirrored()
        assert len(r.cloud()["events"]) < before


def test_every_terminal_status_is_synced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ai_tutor.telemetry.tests.harness import network_error

    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        done = r.turns(pid, 1)[0]
        r.h.online.will(("raise", network_error()))
        r.h.local.will(("raise", RuntimeError("down")))
        failed = r.h.ask(pid, None)["turn_id"]
        r.h.local.will("ok")
        r.h.online.will("ok")
        cancelled = r.h.interrupt(pid)
        r.h.flush()
        assert r.worker().sync_once() == "synced"
        assert {key[0] for key in r.cloud()["turns"]} == {done, failed, cancelled}
        r.assert_mirrored()


def test_a_restart_a_lost_answer_and_partial_batches_lose_and_duplicate_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_rows, "MAX_OPS", 3)  # many small batches
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 4)
        total = len(r.queue())
        assert total > 9
        r.fake.fail_batches = 1  # the very first batch fails
        with pytest.raises(SyncError):
            r.worker().sync_once()
        assert not any(r.fake.rows.values()) and len(r.queue()) == total

        # three batches go through, then the network goes: some rows are up, the rest wait
        seen: list[int] = []

        def cut_after_three(body: dict[str, Any]) -> None:
            seen.append(body["batch_id"])
            if len(seen) == 3:
                r.fake.fail_batches = 100

        r.fake.on_batch = cut_after_three
        with pytest.raises(SyncError):
            r.worker().sync_once()  # a new worker each time: an app that was restarted
        assert 0 < len(r.queue()) < total and any(r.fake.rows.values())
        assert len(r.queue()) == total - 9  # only the confirmed entries left the queue

        # the answer to a batch is lost after it was applied: it is sent again and changes nothing
        r.fake.fail_batches, r.fake.on_batch = 0, None
        r.fake.lose_responses = 1
        with pytest.raises(SyncError):
            r.worker().sync_once()
        settle(r.worker())
        r.assert_mirrored()
        ids = [batch["batch_id"] for batch in r.fake.batches]
        assert ids == sorted(set(ids))  # every request had a number of its own, in order


def test_a_batch_that_arrives_late_or_a_lost_counter_does_no_harm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 2)
        worker = r.worker()
        settle(worker)
        source = r.fake.batches[0]["source_id"]
        client = Client(r.fake.url + "/telemetry-sync", TOKEN)
        before = r.cloud()
        stale = client.sync_batch(source, 1, [{"t": "turns", "op": "delete", "key": [key[0]]} for key in before["turns"]], False)
        assert stale["status"] == "stale"  # an old request, delayed on the network
        assert r.cloud() == before

        (r.h.directory / "sync_state.json").unlink()  # the counter is lost: the server's answer corrects it
        r.turns(pid, 1)
        again = r.worker()
        settle(again)
        r.assert_mirrored()
        assert again._state.batch_counter > 1


def test_a_turn_that_arrives_during_a_batch_stays_queued(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 2)
        late: list[str] = []

        def during(body: dict[str, Any]) -> None:
            if not late:
                late.append(r.h.ask(pid, None)["turn_id"])
                r.h.flush()

        r.fake.on_batch = during
        worker = r.worker()
        worker.sync_once()
        assert (late[0],) not in r.cloud()["turns"]
        assert worker.sync_once() == "synced"  # the late turn was still queued
        assert (late[0],) in r.cloud()["turns"]
        settle(worker)
        r.assert_mirrored()


def test_a_row_the_cloud_refuses_is_set_aside_and_the_rest_goes_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        ids = r.turns(pid, 3)
        r.fake.reject.add(("turns", str([ids[1]])))
        worker = r.worker()
        with caplog.at_level(logging.WARNING, logger="ai_tutor.sync"):
            settle(worker)
        assert (ids[1],) not in r.cloud()["turns"] and (ids[0],) in r.cloud()["turns"] and (ids[2],) in r.cloud()["turns"]
        assert [q for q in r.queue() if q[0] == "turns" and q[1] == [ids[1]]]  # still queued, not dropped
        assert "turns" in caplog.text and ids[1] not in caplog.text
        assert worker._state.confirmed == set()  # the cloud is not yet a mirror: nothing is called backfilled


def test_backfill_sends_what_was_already_there_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def old_database(directory: Path, log_dir: Path) -> None:
        conn = sqlite3.connect(directory / "telemetry.db")
        conn.executescript(store.TELEMETRY_MIGRATIONS[0])
        for i in range(5):
            conn.execute(
                "INSERT INTO turns (turn_id, session_id, profile_id, started_ms, mode, answered_by, online_attempted, model, status, total_ms)"
                " VALUES (?, 's', 'old-profile', ?, 'online', 'online', 1, 'm', 'completed', 5)", (f"old{i}", i))
            conn.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (?, 'INFO', 'x.y', '{}')", (i,))
        conn.execute("INSERT INTO sessions VALUES ('s', 'old-profile', 'd', 1, 9, NULL, 'en')")
        conn.execute("INSERT INTO retrieval_hits VALUES ('old0', 1, 'c', 'b', 0.5, 1)")
        conn.execute("INSERT INTO turn_memory_used VALUES ('old0', 'm')")
        conn.execute("PRAGMA user_version = 2")  # as the app left it before the queue existed
        conn.commit()
        conn.close()

    fake = FakeSupabase()
    try:
        with harness(tmp_path, monkeypatch, telemetry={"sync_url": fake.url}, before=old_database) as h:
            r = Rig(h, fake)
            for _ in range(100):  # the writer thread migrates the file as the app starts
                if sqlite3.connect(r.database).execute("PRAGMA user_version").fetchone()[0] == store.SCHEMA_VERSION["telemetry"]:
                    break
                import time

                time.sleep(0.05)
            worker = r.worker()
            assert worker.sync_once() == "synced"
            settle(worker)
            r.assert_mirrored()
            assert {f"old{i}" for i in range(5)} <= {key[0] for key in r.cloud()["turns"]}
            source = r.fake.batches[0]["source_id"]
            assert fake.sources[source]["backfilled"] is True and source in worker._state.confirmed
            sent = len(fake.batches)
            assert worker.sync_once() == "idle" and len(fake.batches) == sent  # once: nothing is sent again
            r.h.app.state.telemetry.hub.stop()
            store.open_writer(r.database, store.TELEMETRY_MIGRATIONS).close()  # opening again queues nothing
            assert r.queue() == []
    finally:
        fake.close()


def test_a_recreated_database_is_a_new_source_and_the_old_cloud_rows_stay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase()
    try:
        with harness(tmp_path, monkeypatch, telemetry={"sync_url": fake.url}) as h:
            r = Rig(h, fake)
            r.turns(h.profile(), 2)
            settle(r.worker())
        old = {key: dict(row) for key, row in fake.rows["turns"].items()}
        assert len(old) == 2

        def lose_the_database(directory: Path, log_dir: Path) -> None:
            for path in directory.glob("telemetry.db*"):
                path.unlink()

        with harness(tmp_path, monkeypatch, telemetry={"sync_url": fake.url}, before=lose_the_database) as h2:
            r2 = Rig(h2, fake)
            r2.turns(h2.profile(), 1)
            worker = r2.worker()
            settle(worker)
            assert len(fake.sources) == 2
            assert all(fake.rows["turns"].get(key) == row for key, row in old.items())  # nothing was wiped
            assert not any(op["op"] == "delete" for body in fake.batches for op in body["ops"])
            assert len(fake.rows["turns"]) == 3
    finally:
        fake.close()


def test_a_database_that_cannot_be_read_deletes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        r.turns(r.h.profile(), 2)
        worker = r.worker()
        settle(worker)
        held = {t: dict(rows) for t, rows in r.fake.rows.items()}
        calls = len(r.fake.calls)

        def broken(self: Any) -> str:
            raise sqlite3.DatabaseError("file is not a database")

        monkeypatch.setattr(sync_rows.Outbox, "source_id", broken)
        with pytest.raises(SyncError):
            worker.sync_once()
        assert r.fake.rows == held and len(r.fake.calls) == calls
        garbage = tmp_path / "garbage.db"
        garbage.write_bytes(b"not a database" * 50)
        monkeypatch.undo()
        with pytest.raises(sqlite3.DatabaseError):
            sync_rows.Outbox(garbage).source_id()


def test_a_turned_off_laptop_is_refused_and_its_queue_waits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        r.turns(r.h.profile(), 2)
        worker = r.worker()
        r.fake.token = "tut_revoked00000000000000"
        assert worker.sync_once() == "refused"
        queued = r.queue()
        assert queued and not any(r.fake.rows.values())
        r.fake.token = TOKEN  # turned on again
        assert worker.sync_once() == "synced"
        settle(worker)
        r.assert_mirrored()


def test_the_cloud_gets_no_chat_text_tokens_or_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    user = "Zorblax-Canary-User"
    monkeypatch.setenv("USERNAME", user)
    monkeypatch.setenv("USERPROFILE", rf"C:\Users\{user}")
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        session = r.h.session(pid)
        r.h.ask(pid, session, CANARY_QUERY)
        r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (1, 'INFO', 'x.y', ?)",
              json.dumps({"p": rf"C:\Users\{user}\AppData\x.db", "t": "tut_abcdefghijklmnopqrstuvwx"}))
        settle(r.worker())
        blob = r.fake.rows_blob()  # the tables; the export zip is a separate, unchanged feature
        for secret in ("zq9canaryquery", "zq9canaryanswer", user, "tut_abcdefghijklmnopqrstuvwx", TOKEN):
            assert secret.encode() not in blob, secret
        assert any(row["payload"] for row in r.cloud()["events"].values())


def test_the_legacy_database_upload_is_gone_and_the_old_copy_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        r.fake.files["telemetry.db"] = b"SQLite format 3 an older app uploaded this"
        r.turns(r.h.profile(), 2)
        settle(r.worker())
        assert r.fake.files["telemetry.db"].startswith(b"SQLite format 3")  # never deleted by a normal sync
        assert "telemetry.db" not in r.fake.uploads and not [c for c in r.fake.calls if c.get("file") == "telemetry.db"]


# --- the zip every N turns -------------------------------------------------------------------


def test_zip_every_n_turns_and_n_changed_remotely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch, sync_refresh_s=3600.0) as r:
        r.fake.zip_every_n = 3
        pid = r.h.profile()
        worker = r.worker()
        r.turns(pid, 1)
        worker.sync_once()
        assert len(r.fake.zips) == 1
        r.turns(pid, 2)
        assert worker.sync_once() == "synced"
        assert len(r.fake.zips) == 1  # two new turns: rows only
        r.turns(pid, 1)
        worker.sync_once()
        assert len(r.fake.zips) == 2
        r.fake.zip_every_n = 1
        r.turns(pid, 1)
        worker.sync_once()  # the cached 3 still applies until it is read again, but the rows go up
        assert len(r.fake.zips) == 2
        r.fake.online = False
        r.fake.online = True
        worker._state.zip_every_n_at = 0.0  # as if the refresh interval had passed
        r.turns(pid, 1)
        worker.sync_once()
        assert worker._state.zip_every_n == 1 and len(r.fake.zips) == 2  # keeps the latest two
        assert r.fake.zips[-1] > r.fake.zips[0]


@pytest.mark.parametrize("bad", [0, -4, "5", None, True, 2.5])
def test_an_interval_below_one_or_not_a_number_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: Any) -> None:
    with rig(tmp_path, monkeypatch) as r:
        r.fake.zip_every_n = 4
        pid = r.h.profile()
        r.turns(pid, 1)
        worker = r.worker()
        worker.sync_once()
        assert worker._state.zip_every_n == 4
        r.fake.zip_every_n = bad
        worker._state.zip_every_n_at = 0.0
        r.turns(pid, 1)
        worker.sync_once()
        assert worker._state.zip_every_n == 4


def test_a_zip_that_fails_leaves_the_rows_sent_and_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        r.turns(r.h.profile(), 2)
        r.fake.fail_puts = 1
        with pytest.raises(SyncError):
            r.worker().sync_once()
        assert r.fake.zips == []
        r.assert_mirrored()  # the rows had gone up before the zip failed
        assert r.worker().sync_once() == "synced"  # a restart: the zip is still wanted
        assert len(r.fake.zips) == 1
        again = r.worker()
        again.sync_once()
        assert again.sync_once() == "idle" and len(r.fake.zips) == 1


# --- enrollment, settings and the privacy gate -----------------------------------------------


def test_an_unenrolled_laptop_keeps_its_data_and_a_refused_token_is_not_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 1)
        assert r.worker({}).sync_once() == "unconfigured"
        assert r.fake.calls == []
        assert r.worker({"AITUTOR_LLM_API_KEY": "tut_wrong0000000000000000"}).sync_once() == "refused"
        assert not any(r.fake.rows.values())
        assert r.worker().sync_once() == "synced"
        r.assert_mirrored()


def test_dev_sync_settings_are_used_ignored_when_installed_and_never_mix_with_the_chat_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 1)
        chat = {"AITUTOR_LLM_API_KEY": "tut_chatkey0000000000000000"}
        # only one of the two: no sync, a warning, and the chat key is not sent anywhere
        only_url = {**chat, "AITUTOR_SYNC_URL": r.fake.url}
        with caplog.at_level("WARNING", logger="ai_tutor.sync"):
            assert r.worker(only_url).sync_once() == "unconfigured"
        assert "AITUTOR_SYNC_URL and AITUTOR_SYNC_TOKEN" in caplog.text
        assert r.worker({**chat, "AITUTOR_SYNC_TOKEN": TOKEN}).sync_once() == "unconfigured"
        assert r.fake.calls == []
        # both: used, with their own token, whatever the chat settings say
        both = {**chat, "AITUTOR_SYNC_URL": r.fake.url + "/", "AITUTOR_SYNC_TOKEN": TOKEN}
        assert r.worker(both).sync_once() == "synced"
        # installed: both are ignored (no gateway or chat token here, so nothing to send to)
        calls = len(r.fake.calls)
        r.h.app.state.telemetry.packaged = True
        assert r.worker(both).sync_once() in ("unconfigured", "waiting")
        assert len(r.fake.calls) == calls


def test_nothing_is_uploaded_until_the_privacy_checks_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 1)
        monkeypatch.setattr(privacy, "problems", lambda *a, **k: ["the privacy migration of telemetry.db has not run"])
        assert r.worker().sync_once() == "waiting"
        assert r.fake.calls == [] and r.fake.uploads == []


# --- deleting a profile ----------------------------------------------------------------------


def _local_clean(r: Rig, profile_id: str) -> bool:
    found = [
        str(p.relative_to(folder)) for folder in (r.h.directory, r.h.log_dir)
        for p in folder.rglob("*") if p.is_file() and profile_id.encode() in p.read_bytes()
    ]
    assert found == [], found
    return True


def _plant_events(r: Rig, turn_id: str, session_id: str) -> None:
    """Events that name a turn and a session of a profile only inside their payload: one valid JSON, one not."""
    r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (1, 'INFO', 'x.valid', ?)", json.dumps({"turn": turn_id}))
    r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (2, 'INFO', 'x.broken', ?)", "not {json " + turn_id)
    r.sql("INSERT INTO events (ts_ms, level, event, payload) VALUES (3, 'INFO', 'x.session', ?)", "{broken " + session_id)


def test_deleting_a_profile_removes_it_locally_and_in_the_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        a_turns = r.turns(a, 2)
        r.turns(b, 2)
        a_session = r.h.rows("SELECT session_id FROM sessions WHERE profile_id = ?", a)[0]["session_id"]
        _plant_events(r, a_turns[0], a_session)
        worker = r.worker()
        settle(worker)
        assert a.encode() in r.cloud_blobs() and a_turns[0].encode() in r.fake.rows_blob()
        old_zips = set(r.fake.zips)
        r.fake.files["telemetry.db"] = b"SQLite format 3 " + a.encode()  # what an older app uploaded
        r.fake.online = False  # deleted while offline
        assert r.h.client.delete(f"/api/v2/profiles/{a}").status_code == 204
        assert r.h.app.state.telemetry.hub.flush()
        assert _local_clean(r, a)
        assert not [q for q in r.queue() if q[2] == "upsert" and q[1] == [a_turns[0]]]  # nothing of it is queued to be sent
        for table, key, operation in r.queue():
            if operation == "upsert":  # every queued write is of a row that is still here
                assert r.local()[table].get(tuple(key)) is not None
        with pytest.raises(SyncError):
            worker.sync_once()
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is True  # still pending
        assert old_zips <= set(r.fake.zips)  # offline: no cloud zip was deleted
        r.fake.online = True
        sent = len(r.fake.batches)
        assert worker.sync_once() == "synced"
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is False
        new_zips = set(r.fake.zips) - old_zips
        assert len(new_zips) == 1 and old_zips <= set(r.fake.zips)  # a new zip; the previous one stays until it is pruned
        assert a.encode() not in r.cloud_blobs(skip=old_zips)  # the new zip has not got the profile
        assert a.encode() in r.cloud_blobs()  # the previous zip still does: documented
        assert "telemetry.db" not in r.fake.files  # the legacy copy, which could hold the profile
        settle(worker)
        assert a.encode() not in r.cloud_blobs(skip=old_zips) and b.encode() in r.cloud_blobs()
        resent = [
            op for batch in r.fake.batches[sent:] for op in batch["ops"]
            if op["op"] == "upsert" and (op["key"][0] in a_turns or a.encode() in json.dumps(op["row"]).encode())
        ]
        assert resent == []  # nothing of the deleted profile is sent again
        assert not any(a_turns[i].encode() in r.fake.rows_blob() for i in range(2))
        assert all("not {json" not in row["payload"] for row in r.cloud()["events"].values() if row["payload"])  # invalid JSON too
        assert _local_clean(r, a)
        r.assert_mirrored()
        assert worker.sync_once() == "idle"


def test_a_failed_zip_upload_after_a_deletion_deletes_no_cloud_zip_and_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a = r.h.profile()
        r.turns(a, 2)
        worker = r.worker()
        settle(worker)
        old_zips = set(r.fake.zips)
        assert old_zips
        r.h.client.delete(f"/api/v2/profiles/{a}")
        assert r.h.app.state.telemetry.hub.flush()
        r.fake.fail_puts = 1
        with pytest.raises(SyncError):
            worker.sync_once()
        assert set(r.fake.zips) == old_zips  # nothing was deleted, nothing new is up
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is True  # still pending
        assert worker.sync_once() == "synced"  # retried
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is False
        assert old_zips < set(r.fake.zips)
        assert a.encode() not in r.cloud_blobs(skip=old_zips)


def test_a_zip_that_goes_up_during_a_deletion_is_removed_and_replaced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        r.turns(a, 2)
        r.turns(b, 1)
        deleted: list[int] = []

        def during(name: str) -> None:
            if name.startswith("export-") and not deleted:
                deleted.append(r.h.client.delete(f"/api/v2/profiles/{a}").status_code)
                r.h.app.state.telemetry.hub.flush()

        r.fake.on_put = during
        worker = r.worker()
        assert worker.sync_once() == "stale"  # the zip that was on its way held the profile: it was taken down
        assert deleted == [204] and r.fake.zips == []
        r.fake.on_put = None
        assert worker.sync_once() == "synced"
        assert len(r.fake.zips) == 1 and a.encode() not in r.cloud_blobs()
        assert worker._state.tainted == set()


def test_a_zip_that_could_not_be_taken_down_is_removed_at_the_next_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a = r.h.profile()
        r.turns(a, 2)

        def during(name: str) -> None:
            if name.startswith("export-") and not r.fake.calls_blocked:
                r.h.client.delete(f"/api/v2/profiles/{a}")
                r.h.app.state.telemetry.hub.flush()
                r.fake.calls_blocked = True

        r.fake.calls_blocked = False  # type: ignore[attr-defined]
        r.fake.on_put = during
        worker = r.worker()
        real = Client.delete_files

        def fails_once(self: Client, names: list[str]) -> None:
            if getattr(fails_once, "armed", True):
                fails_once.armed = False  # type: ignore[attr-defined]
                raise SyncError("offline")
            real(self, names)

        monkeypatch.setattr(Client, "delete_files", fails_once)
        with pytest.raises(SyncError):
            worker.sync_once()
        assert worker._state.tainted and r.fake.zips  # remembered: it is still up
        r.fake.on_put = None
        assert worker.sync_once() == "synced"
        assert a.encode() not in r.cloud_blobs() and worker._state.tainted == set()


def test_a_deletion_during_a_batch_never_leaves_old_data_in_the_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_rows, "MAX_OPS", 4)
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        r.turns(a, 2)
        r.turns(b, 1)
        deleted: list[int] = []

        def during(body: dict[str, Any]) -> None:
            if body.get("action") == "sync_batch" and not deleted:
                deleted.append(r.h.client.delete(f"/api/v2/profiles/{a}").status_code)
                r.h.app.state.telemetry.hub.flush()

        r.fake.on_batch = during
        worker = r.worker()
        assert worker.sync_once() == "stale"  # the running sync stopped before it sent more
        assert deleted == [204]
        r.fake.on_batch = None
        settle(worker)
        assert a.encode() not in r.cloud_blobs()  # the batch that was already on its way was deleted again
        assert _local_clean(r, a)
        r.assert_mirrored()


def test_the_tombstone_survives_a_restart_and_blocks_late_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ai_tutor.telemetry.hub import HIGH_PRIORITY, Item
    from ai_tutor.telemetry.purge import PurgeState

    with rig(tmp_path, monkeypatch) as r:
        a = r.h.profile()
        r.turns(a, 1)
        r.h.client.delete(f"/api/v2/profiles/{a}")
        hub = r.h.app.state.telemetry.hub
        assert hub.flush()
        assert PurgeState(hub.directory).blocks(a)  # read back from purge.json
        row = {"turn_id": "late", "session_id": "s", "profile_id": a, "started_ms": 1, "mode": "offline", "answered_by": "none",
               "online_attempted": 0, "model": "m", "status": "completed", "total_ms": 1}
        assert hub.submit(Item("turn", HIGH_PRIORITY, {"row": row, "hits": [], "memory_ids": []})) is False
        assert r.h.rows("SELECT * FROM turns WHERE turn_id = 'late'") == []
        assert [q for q in r.queue() if q[1] == ["late"]] == []
