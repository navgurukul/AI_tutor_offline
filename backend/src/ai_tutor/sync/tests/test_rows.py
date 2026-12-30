"""The change queue and the sender's row preparation, without a network."""

import json
import logging
import math
import sqlite3
from pathlib import Path

import pytest

from ai_tutor.sync import rows
from ai_tutor.telemetry import store


def open_db(tmp_path: Path) -> sqlite3.Connection:
    return store.open_writer(tmp_path / "telemetry.db", store.TELEMETRY_MIGRATIONS)


def queued(conn: sqlite3.Connection) -> list[tuple[str, list[object], str]]:
    return [(t, json.loads(k), o) for t, k, o in conn.execute("SELECT table_name, row_key, operation FROM sync_queue ORDER BY sequence")]


def add_turn(conn: sqlite3.Connection, turn_id: str, profile: str = "p") -> None:
    conn.execute(
        "INSERT OR REPLACE INTO turns (turn_id, session_id, profile_id, started_ms, mode, answered_by, online_attempted, model, status, total_ms)"
        " VALUES (?, 's', ?, 1, 'online', 'online', 1, 'm', 'completed', 5)", (turn_id, profile))


def test_every_column_of_the_synced_tables_is_classified(tmp_path: Path) -> None:
    """Fails when a migration adds a column to a synced table: say in `rows.COLUMNS` how it is sent
    (a type, or `extra`) before it can be uploaded. Until then it is left out of what is sent."""
    conn = open_db(tmp_path)
    try:
        assert rows.unclassified(conn) == {}
        for table, kinds in rows.COLUMNS.items():
            names = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert names == set(kinds), table  # nothing classified that does not exist either
    finally:
        conn.close()
    assert set(rows.COLUMNS) == set(store.SYNC_KEYS)
    for table, keys in store.SYNC_KEYS.items():
        assert tuple(keys) == tuple(list(rows.COLUMNS[table])[: len(keys)]) or set(keys) <= set(rows.COLUMNS[table])


def test_an_unclassified_column_is_left_out_with_a_warning_that_names_only_the_column(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    conn = open_db(tmp_path)
    add_turn(conn, "t1")
    conn.execute("ALTER TABLE turns ADD COLUMN student_note TEXT")
    conn.execute("UPDATE turns SET student_note = 'zq9secretvalue'")
    conn.commit()
    assert rows.unclassified(conn) == {"turns": ["student_note"]}
    conn.close()
    warned: set[str] = set()
    with caplog.at_level(logging.WARNING, logger="ai_tutor.sync"):
        batch = rows.Outbox(tmp_path / "telemetry.db").read(warned)
        rows.Outbox(tmp_path / "telemetry.db").read(warned)  # once
    op = next(o for o in batch.ops if o.table == "turns")
    assert op.row is not None and "student_note" not in op.row and op.row["turn_id"] == "t1"  # the rest is sent
    assert caplog.text.count("turns.student_note") == 1 and "zq9secretvalue" not in caplog.text


def test_a_row_is_prepared_for_the_cloud() -> None:
    warned: set[str] = set()
    row = {
        "turn_id": "t\x00", "session_id": "s", "profile_id": "p", "device_id": "install", "seq": 1, "started_ms": 5,
        "mode": "m", "answered_by": "a", "online_attempted": 1, "model": "m", "status": "failed", "total_ms": 3,
        "error_code": r"cannot open C:\Users\Zed\x.db with tut_abcdefghijklmnopqrstuvwx",
        "top1_distance": math.nan, "tokens_per_sec": 1.5, "prompt_tokens": "many", "ttft_ms": None,
    }
    sent = rows.prepare("turns", row, warned)
    assert sent["turn_id"] == "t" and sent["local_device_id"] == "install" and "device_id" not in sent  # the laptop's id is not the cloud's
    assert "Zed" not in sent["error_code"] and "tut_abc" not in sent["error_code"] and "x.db" in sent["error_code"]
    assert sent["top1_distance"] is None and sent["tokens_per_sec"] == 1.5 and sent["ttft_ms"] is None
    assert sent["prompt_tokens"] is None and sent["extra"] == {"prompt_tokens": "many"}  # wrong type: kept apart, no failed batch
    assert json.dumps(sent)  # all of it can be sent as JSON
    assert warned == set()


def test_the_queue_holds_one_entry_per_row_and_never_merges_a_delete_away(tmp_path: Path) -> None:
    conn = open_db(tmp_path)
    try:
        add_turn(conn, "t1")
        for n in range(1000):  # a row changed over and over
            conn.execute("UPDATE turns SET total_ms = ? WHERE turn_id = 't1'", (n,))
        assert queued(conn) == [("turns", ["t1"], "upsert")]
        conn.execute("DELETE FROM turns WHERE turn_id = 't1'")
        assert queued(conn) == [("turns", ["t1"], "delete")]  # the delete stays: the cloud has the row
        add_turn(conn, "t1")  # back again
        assert queued(conn) == [("turns", ["t1"], "upsert")]
        conn.execute("DELETE FROM turns")
        conn.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (1, 'INFO', 'a', '{}')")
        conn.execute("DELETE FROM events")
        assert ("events", [1], "delete") in queued(conn)
        conn.execute("DELETE FROM sync_queue")
        conn.execute("INSERT INTO turn_memory_used VALUES ('t', 'old')")
        conn.execute("DELETE FROM sync_queue")
        conn.execute("UPDATE turn_memory_used SET memory_id = 'new'")  # the key itself changed
        assert queued(conn) == [("turn_memory_used", ["t", "old"], "delete"), ("turn_memory_used", ["t", "new"], "upsert")]
        conn.execute("BEGIN")
        conn.execute("DELETE FROM turn_memory_used")
        conn.execute("ROLLBACK")  # a rolled back change leaves no entry
        assert queued(conn)[-1] == ("turn_memory_used", ["t", "new"], "upsert")
    finally:
        conn.close()


def test_replacing_a_turn_and_a_purge_of_many_rows_are_queued(tmp_path: Path) -> None:
    conn = open_db(tmp_path)
    try:
        add_turn(conn, "t1")
        conn.execute("INSERT INTO retrieval_hits VALUES ('t1', 1, 'c', 'b', 0.1, 1)")
        conn.execute("DELETE FROM sync_queue")
        add_turn(conn, "t1")  # INSERT OR REPLACE
        conn.execute("DELETE FROM retrieval_hits WHERE turn_id = 't1'")
        assert ("turns", ["t1"], "upsert") in queued(conn) and ("retrieval_hits", ["t1", 1], "delete") in queued(conn)
        for i in range(50):
            conn.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (?, 'INFO', 'x', 'p')", (i,))
        conn.execute("DELETE FROM sync_queue")
        conn.execute("DELETE FROM events WHERE ts_ms < 40")  # the janitor's kind of purge
        assert len([q for q in queued(conn) if q[0] == "events" and q[2] == "delete"]) == 40
    finally:
        conn.close()


def test_the_migration_backfills_once_and_the_source_id_is_the_files(tmp_path: Path) -> None:
    path = tmp_path / "telemetry.db"
    old = sqlite3.connect(path)
    old.executescript(store.TELEMETRY_MIGRATIONS[0])
    add_turn(old, "t1")
    old.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (1, 'INFO', 'a', '{}')")
    old.execute("PRAGMA user_version = 2")
    old.commit()
    old.close()
    conn = store.open_writer(path, store.TELEMETRY_MIGRATIONS)
    first = conn.execute("SELECT source_id FROM sync_meta").fetchone()[0]
    assert sorted(queued(conn)) == [("events", [1], "upsert"), ("turns", ["t1"], "upsert")]
    conn.execute("DELETE FROM sync_queue")
    conn.close()
    again = store.open_writer(path, store.TELEMETRY_MIGRATIONS)
    assert queued(again) == []  # the backfill does not happen again
    assert again.execute("SELECT source_id FROM sync_meta").fetchone()[0] == first
    again.close()
    other = open_db(tmp_path / "elsewhere")
    assert other.execute("SELECT source_id FROM sync_meta").fetchone()[0] != first  # a database made anew is a new source
    other.close()


def test_a_batch_is_limited_and_an_acknowledgement_keeps_entries_that_changed_since(tmp_path: Path) -> None:
    conn = open_db(tmp_path)
    for i in range(10):
        add_turn(conn, f"t{i}")
    conn.commit()
    outbox = rows.Outbox(tmp_path / "telemetry.db")
    batch = outbox.read(set(), max_ops=4)
    assert len(batch.ops) == 4 and batch.drained is False and [o.key for o in batch.ops] == [["t0"], ["t1"], ["t2"], ["t3"]]
    conn.execute("UPDATE turns SET total_ms = 99 WHERE turn_id = 't1'")  # changed while the batch was on its way
    conn.execute("DELETE FROM turns WHERE turn_id = 't2'")
    conn.commit()
    outbox.acknowledge(batch.ops)
    left = queued(conn)
    assert ("turns", ["t1"], "upsert") in left and ("turns", ["t2"], "delete") in left  # their newer entries stay
    assert ("turns", ["t0"], "upsert") not in left and ("turns", ["t3"], "upsert") not in left
    everything = outbox.read(set())
    assert everything.drained is True and everything.source_id
    assert outbox.pending() == len(left) and outbox.pending({o.sequence for o in everything.ops[:2]}) == len(left) - 2
    conn.close()
