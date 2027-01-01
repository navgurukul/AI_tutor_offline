"""Resilience and the switch: telemetry that cannot write, or is off, never changes a turn."""

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.telemetry import store
from ai_tutor.telemetry.config import TelemetrySettings
from ai_tutor.telemetry.hub import DEBUG_PRIORITY, HIGH_PRIORITY, INFO_PRIORITY, Hub, Item
from ai_tutor.telemetry.tests.harness import CANARY_ANSWER, CANARY_QUERY, QUESTION, Harness, harness, network_error


def completed_turn(h: Harness) -> dict[str, Any]:
    pid = h.profile()
    result = h.ask(pid, None, QUESTION)
    assert result["status"] == 200
    names = [name for name, _ in result["events"]]
    assert "answer.completed" in names, names
    return result


def test_with_telemetry_off_nothing_is_created_and_the_routes_are_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry=None) as h:
        completed_turn(h)
        assert h.client.get("/api/v2/telemetry/health").status_code == 404
        assert not hasattr(h.app.state, "telemetry") or h.app.state.telemetry is None
    assert not (tmp_path / "telemetry").exists()
    assert not any(tmp_path.rglob("telemetry.db*")) and not any(tmp_path.rglob("trace.db*")) and not any(tmp_path.rglob("device_id"))
    for line in (h.log_dir / "backend.log").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        assert not record.get("event", "").startswith("telemetry.")


def test_enabled_false_is_the_same_as_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={"enabled": False}) as h:
        completed_turn(h)
    assert not (tmp_path / "telemetry").exists()


def test_an_unwritable_telemetry_directory_does_not_stop_the_app_or_a_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("a file where the directory should be")
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        pass
    monkeypatch.setenv("AITUTOR_TELEMETRY_DIR", str(blocker / "inside"))
    from fastapi.testclient import TestClient

    from ai_tutor.api.main import create_app
    from ai_tutor.telemetry.tests.harness import make_profile

    with TestClient(create_app(make_profile({})), raise_server_exceptions=False) as client:
        h2 = Harness(client, blocker, h.online, h.local, h.log_dir)
        completed_turn(h2)
        time.sleep(0.5)
        health = client.get("/api/v2/telemetry/health").json()
        assert health["status"] == "degraded" and health["databases"]["telemetry"]["state"] == "degraded"
        assert health["queue"]["dropped"]["other"] >= 1 or sum(health["queue"]["dropped"].values()) >= 1


def test_a_corrupt_database_does_not_stop_the_app_or_a_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = tmp_path / "telemetry"
    directory.mkdir()
    (directory / "telemetry.db").write_bytes(b"this is not a sqlite database" * 100)
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        completed_turn(h)
        time.sleep(0.5)
        assert h.client.get("/api/v2/telemetry/health").json()["status"] == "degraded"
    text = (h.log_dir / "backend.log").read_text(encoding="utf-8")
    assert text.count('"event": "telemetry.degraded"') == 1  # once per episode, not per turn
    assert "this is not a sqlite" not in text


def test_a_locked_database_is_dropped_not_waited_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        completed_turn(h)
        h.flush()
        lock = sqlite3.connect(h.directory / "telemetry.db", timeout=0.1, isolation_level=None)
        lock.execute("BEGIN EXCLUSIVE")
        try:
            started = time.perf_counter()
            result = completed_turn(h)
            assert time.perf_counter() - started < 5  # the busy timeout is the writer's, not the turn's
            assert result["turn_id"]
        finally:
            lock.execute("ROLLBACK")
            lock.close()


def test_a_clean_shutdown_flushes_the_queue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = []
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        pid = h.profile()
        sid = h.session(pid)
        ids = [h.ask(pid, sid, QUESTION)["turn_id"] for _ in range(6)]
    conn = sqlite3.connect(h.directory / "telemetry.db")
    try:
        assert {r[0] for r in conn.execute("SELECT turn_id FROM turns")} == set(ids)
        assert conn.execute("SELECT COUNT(*) FROM events WHERE event = 'session.created'").fetchone()[0] == 1
    finally:
        conn.close()
    assert not list(h.directory.glob("telemetry.db-wal")) or (h.directory / "telemetry.db-wal").stat().st_size == 0


def test_the_device_id_is_one_uuid_kept_beside_the_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        first = completed_turn(h)["turn_id"]
        device = h.turn(first)["device_id"]
    assert (h.directory / "device_id").read_text(encoding="utf-8").strip() == device
    assert any(line.get("device_id") == device for line in h.log_lines())
    with harness(tmp_path, monkeypatch, telemetry={}) as h2:
        assert h2.turn(completed_turn(h2)["turn_id"])["device_id"] == device


# --- the queue ---------------------------------------------------------------------------------


def make_hub(tmp_path: Path, size: int = 10) -> Hub:
    return Hub(TelemetrySettings(enabled=True, queue_size=size), tmp_path / "t")


def test_overflow_drops_debug_first_then_info_and_counts_and_never_blocks(tmp_path: Path) -> None:
    hub = make_hub(tmp_path, size=10)  # no writer thread: nothing drains
    def item(priority: int, n: int) -> Item:
        return Item("event", priority, {"n": n})

    started = time.perf_counter()
    for n in range(4):
        assert hub.submit(item(DEBUG_PRIORITY, n))
    for n in range(4):
        assert hub.submit(item(INFO_PRIORITY, n))
    for n in range(2):
        assert hub.submit(item(HIGH_PRIORITY, n))
    assert hub.depth() == 10
    # full: a high item pushes out a debug one, then the rest of the debug ones, then info ones
    for n in range(6):
        assert hub.submit(item(HIGH_PRIORITY, 10 + n))
    assert hub.stats.dropped == {"debug": 4, "info": 2, "other": 0}
    # full of high and info: another debug item is itself dropped
    assert hub.submit(item(DEBUG_PRIORITY, 99)) is False
    assert hub.stats.dropped["debug"] == 5
    for n in range(10):
        hub.submit(item(HIGH_PRIORITY, 50 + n))
    assert hub.stats.dropped["info"] == 4  # every info item went before a high one was refused
    assert hub.submit(item(HIGH_PRIORITY, 1000)) is False and hub.stats.dropped["other"] >= 1
    assert time.perf_counter() - started < 1.0
    assert hub.depth() == 10


def test_a_stuck_writer_never_blocks_a_caller(tmp_path: Path) -> None:
    hub = make_hub(tmp_path, size=50)
    gate = threading.Event()
    original = hub._write

    def stuck(batch: list[Item]) -> None:
        gate.wait(5)
        original(batch)

    hub._write = stuck  # type: ignore[method-assign]
    hub.start()
    try:
        worst = 0.0
        for n in range(2000):
            t0 = time.perf_counter()
            hub.submit(Item("event", INFO_PRIORITY, {"n": n}))
            worst = max(worst, time.perf_counter() - t0)
        assert worst < 0.05
        assert hub.stats.dropped["info"] > 0
    finally:
        gate.set()
        hub.stop()


# --- trace capture ---------------------------------------------------------------------------


def trace_rows(h: Harness) -> dict[str, dict[str, Any]]:
    return {r["turn_id"]: r for r in h.rows("SELECT * FROM turn_trace", db="trace.db")}


def test_trace_capture_off_keeps_no_text_and_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={"trace_capture": "off"}) as h:
        turn_id = completed_turn(h)["turn_id"]
        row = trace_rows(h)[turn_id]
        assert row["skip_reason"] == "mode_off" and row["student_query"] is None and row["response_text"] is None
        status = h.client.get(f"/api/v2/telemetry/turns/{turn_id}").json()["trace_status"]
        assert status == {"captured": False, "skip_reason": "mode_off"}


def test_trace_capture_failures_keeps_failures_and_a_sample_of_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={"trace_capture": "failures", "sample_rate": 0.0}) as h:
        pid = h.profile()
        ok = h.ask(pid, None, CANARY_QUERY)["turn_id"]
        h.local.will(("raise", RuntimeError("engine fell over")))
        h.online.will(("raise", network_error()))
        failed = h.ask(pid, None, CANARY_QUERY)["turn_id"]
        rows = trace_rows(h)
        assert rows[ok]["skip_reason"] == "sampled_out" and rows[ok]["student_query"] is None
        assert rows[failed]["skip_reason"] is None and "zq9canaryquery" in rows[failed]["student_query"]
        assert rows[failed]["raw_error"].startswith("RuntimeError")
    with harness(tmp_path / "all", monkeypatch, telemetry={"trace_capture": "failures", "sample_rate": 1.0}) as h:
        turn_id = completed_turn(h)["turn_id"]
        assert trace_rows(h)[turn_id]["skip_reason"] is None


def test_an_accepted_turn_nobody_opened_says_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        pid = h.profile()
        turns = h.app.state.services.turns

        async def accept_only() -> str:
            return str((await turns.start(pid, None, QUESTION)).turn_id)

        turn_id = h.client.portal.call(accept_only)  # type: ignore[union-attr]
        h.app.state.services.turns.close()  # what shutdown does: records the unopened turn as cancelled
        row = h.turn(turn_id)
        assert row["status"] == "cancelled" and row["answered_by"] == "none" and row["total_ms"] == row["total_ms"]
        assert trace_rows(h)[turn_id]["skip_reason"] == "not_run"


def test_low_disk_pauses_trace_capture_with_one_warning_per_transition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    free = [10**12]
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(10**12, 0, free[0]))
    with harness(tmp_path, monkeypatch, telemetry={"min_free_disk_mb": 500}) as h:
        hub = h.app.state.telemetry.hub
        hub.check_disk()
        first = completed_turn(h)["turn_id"]
        free[0] = 100 * 1024 * 1024
        hub.check_disk()
        hub.check_disk()  # no second warning: no transition
        second = completed_turn(h)["turn_id"]
        free[0] = 10**12
        hub.check_disk()
        third = completed_turn(h)["turn_id"]
        rows = trace_rows(h)
        assert [rows[t]["skip_reason"] for t in (first, second, third)] == [None, "disk_low", None]
        assert h.client.get("/api/v2/telemetry/health").json()["disk"]["trace_paused"] is False
    text = (h.log_dir / "backend.log").read_text(encoding="utf-8")
    assert text.count('"event": "telemetry.disk_low"') == 1 and text.count('"event": "telemetry.disk_ok"') == 1


def test_schema_migrations_are_forward_only(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    conn = store.open_writer(path, store.TELEMETRY_MIGRATIONS)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(store.TELEMETRY_MIGRATIONS)
    assert conn.execute("PRAGMA auto_vacuum").fetchone()[0] == 2 and conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.execute(f"PRAGMA user_version = {len(store.TELEMETRY_MIGRATIONS) + 5}")
    conn.close()
    with pytest.raises(sqlite3.DatabaseError):
        store.open_writer(path, store.TELEMETRY_MIGRATIONS)  # a newer schema is never downgraded


def test_the_hot_path_is_untouched_by_a_failing_recorder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ai_tutor.telemetry import recorder

    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        def broken(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("recorder bug")

        monkeypatch.setattr(recorder, "build", broken)
        from ai_tutor.telemetry import runtime

        runtime.state.strict = False
        try:
            result = completed_turn(h)
        finally:
            runtime.state.strict = True
        assert result["turn_id"]
    assert CANARY_ANSWER not in (h.log_dir / "backend.log").read_text(encoding="utf-8")
