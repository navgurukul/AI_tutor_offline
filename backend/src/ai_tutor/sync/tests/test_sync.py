"""The sync worker against a fake Supabase: offline and back, restarts, repeats, N, deletions."""

import io
import sqlite3
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.sync.client import SyncError
from ai_tutor.sync.tests.fake_server import TOKEN, FakeSupabase
from ai_tutor.sync.worker import SyncWorker
from ai_tutor.telemetry import privacy
from ai_tutor.telemetry.tests.harness import Harness, harness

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

    def cloud_blobs(self) -> bytes:
        """Everything in the fake bucket, zips opened."""
        parts = []
        for name, data in self.fake.files.items():
            parts.append(data)
            if name.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    parts += [archive.read(n) for n in archive.namelist()]
        return b"\n".join(parts)

    def cloud_turn_ids(self, tmp: Path) -> set[str]:
        path = tmp / "cloud.db"
        path.write_bytes(self.fake.files["telemetry.db"])
        conn = sqlite3.connect(path)
        try:
            return {r[0] for r in conn.execute("SELECT turn_id FROM turns")}
        finally:
            conn.close()

    def local_blobs(self) -> bytes:
        """Every file telemetry keeps or has written beside its databases, and the logs."""
        parts = []
        for folder in (self.h.directory, self.h.log_dir):
            for path in folder.rglob("*"):
                if path.is_file():
                    parts.append(path.read_bytes())
        return b"\n".join(parts)


@contextmanager
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **telemetry: Any) -> Iterator[Rig]:
    fake = FakeSupabase()
    try:
        with harness(tmp_path, monkeypatch, telemetry={"sync_url": fake.url, **telemetry}) as h:
            yield Rig(h, fake)
    finally:
        fake.close()


def test_offline_then_online(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 3)
        r.fake.online = False
        worker = r.worker()
        with pytest.raises(SyncError):
            worker.sync_once()
        assert r.fake.files == {} and r.fake.uploads == []
        r.fake.online = True
        assert worker.sync_once() == "synced"
        assert "telemetry.db" in r.fake.files and len(r.fake.zips) == 1  # a reconnect sends the zip too
        assert r.fake.files["telemetry.db"].startswith(b"SQLite format 3")  # a snapshot, not a WAL file
        assert not any("wal" in name for name in r.fake.files)
        calls = len(r.fake.calls)
        assert worker.sync_once() == "idle" and len(r.fake.calls) == calls  # nothing new: no network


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
        assert r.cloud_turn_ids(tmp_path) == {done, failed, cancelled}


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
        assert len(r.fake.zips) == 1  # two new turns: the database only
        r.turns(pid, 1)
        worker.sync_once()
        assert len(r.fake.zips) == 2
        r.fake.zip_every_n = 1
        r.turns(pid, 1)
        worker.sync_once()  # the cached 3 still applies until it is read again, but the database goes up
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


def test_a_restart_in_the_middle_and_partial_uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 2)
        r.fake.fail_puts = 1  # the database upload fails
        with pytest.raises(SyncError):
            r.worker().sync_once()
        assert r.fake.files == {}
        # the database goes up, the zip fails
        r.fake.on_put = lambda name: setattr(r.fake, "fail_puts", 1) if name == "telemetry.db" else None
        with pytest.raises(SyncError):
            r.worker().sync_once()  # a new worker: a restarted app reading the saved state
        assert "telemetry.db" in r.fake.files and r.fake.zips == []
        r.fake.on_put = None
        assert r.worker().sync_once() == "synced"
        assert len(r.fake.zips) == 1
        assert r.worker().sync_once() == "synced"  # a restart sends the database again, but no zip: no turn is unsynced
        assert len(r.fake.zips) == 1
        again = r.worker()
        again.sync_once()
        assert again.sync_once() == "idle" and len(r.fake.zips) == 1  # repeated: nothing is sent twice


def test_a_turn_that_arrives_during_an_upload_stays_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 2)
        late: list[str] = []

        def during(name: str) -> None:
            if name == "telemetry.db" and not late:
                late.append(r.h.ask(pid, None)["turn_id"])
                r.h.flush()

        r.fake.on_put = during
        worker = r.worker()
        worker.sync_once()
        assert late[0] not in r.cloud_turn_ids(tmp_path)
        assert worker.sync_once() == "synced"  # the late turn is still pending
        assert late[0] in r.cloud_turn_ids(tmp_path)


def test_an_unenrolled_laptop_keeps_its_data_and_a_refused_token_is_not_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        pid = r.h.profile()
        r.turns(pid, 1)
        assert r.worker({}).sync_once() == "unconfigured"
        assert r.fake.calls == []
        assert r.worker({"AITUTOR_LLM_API_KEY": "tut_wrong0000000000000000"}).sync_once() == "refused"
        assert r.fake.files == {}
        assert r.worker().sync_once() == "synced"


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


def _local_clean(r: Rig, profile_id: str) -> bool:
    found = [
        str(p.relative_to(folder)) for folder in (r.h.directory, r.h.log_dir)
        for p in folder.rglob("*") if p.is_file() and profile_id.encode() in p.read_bytes()
    ]
    assert found == [], found
    return True


def test_deleting_a_profile_removes_it_locally_and_in_the_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        r.turns(a, 2)
        r.turns(b, 2)
        worker = r.worker()
        worker.sync_once()
        assert a.encode() in r.cloud_blobs()
        old_zips = set(r.fake.zips)
        r.fake.online = False  # deleted while offline
        assert r.h.client.delete(f"/api/v2/profiles/{a}").status_code == 204
        assert r.h.app.state.telemetry.hub.flush()
        assert _local_clean(r, a)
        with pytest.raises(SyncError):
            worker.sync_once()
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is True  # still pending
        r.fake.online = True
        assert worker.sync_once() == "synced"
        assert r.h.app.state.telemetry.hub.purge.snapshot()[0] is False
        assert not (old_zips & set(r.fake.zips)) and r.fake.zips
        assert a.encode() not in r.cloud_blobs() and b.encode() in r.cloud_blobs()
        assert _local_clean(r, a)
        assert worker.sync_once() == "idle"

def test_a_deletion_during_an_upload_never_leaves_old_data_in_the_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with rig(tmp_path, monkeypatch) as r:
        a, b = r.h.profile(), r.h.profile()
        r.turns(a, 2)
        r.turns(b, 1)
        deleted: list[int] = []

        def during(name: str) -> None:
            if name == "telemetry.db" and not deleted:
                deleted.append(r.h.client.delete(f"/api/v2/profiles/{a}").status_code)
                r.h.app.state.telemetry.hub.flush()

        r.fake.on_put = during
        worker = r.worker()
        assert worker.sync_once() == "stale"  # the running sync stopped before it could upload a zip
        assert not any(u.startswith("export-") for u in r.fake.uploads)
        r.fake.on_put = None
        assert worker.sync_once() == "synced"
        assert a.encode() not in r.cloud_blobs()
        assert _local_clean(r, a)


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
