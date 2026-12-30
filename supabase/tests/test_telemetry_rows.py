"""The telemetry rows migration and its functions, against a real Postgres.

Needs `pgserver` and `psycopg` (an embedded Postgres, nothing is installed system-wide):

    pip install pgserver "psycopg[binary]" pytest
    pytest supabase/tests

Skipped when they are missing. It never touches a Supabase project: it starts a throwaway server, makes the
three roles Supabase has, applies the gateway migrations (for tutor_devices) and the new one, and runs the
functions the Edge Function calls.
"""

import hashlib
import json
import uuid
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver")
psycopg = pytest.importorskip("psycopg")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
APPLIED = ["20261026120000_tutor_gateway.sql", "20261028120000_tutor_laptop_ip.sql", "20261230120000_telemetry_rows.sql"]


def digest(profile_id: str) -> str:
    return hashlib.sha256(("ai-tutor-profile:" + profile_id).encode()).hexdigest()


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory):  # type: ignore[no-untyped-def]
    instance = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    with psycopg.connect(instance.get_uri(), autocommit=True) as conn:
        for role in ("anon", "authenticated", "service_role"):
            conn.execute(f"create role {role} nologin")
        for name in APPLIED:
            conn.execute((MIGRATIONS / name).read_text(encoding="utf-8"))
    yield instance
    instance.cleanup()


@pytest.fixture
def db(server):  # type: ignore[no-untyped-def]
    with psycopg.connect(server.get_uri(), autocommit=True) as conn:
        for table in (
            "telemetry_retrieval_hits", "telemetry_turn_memory_used", "telemetry_events", "telemetry_sessions",
            "telemetry_turns", "telemetry_sync_sources", "tutor_device_tokens", "tutor_devices",
        ):
            conn.execute(f"delete from public.{table}")
        yield conn


def laptop(db, label: str = "laptop", enabled: bool = True) -> str:  # type: ignore[no-untyped-def]
    device = str(uuid.uuid4())
    db.execute(
        "insert into public.tutor_devices (device_id, install_id, label, daily_token_limit, enabled)"
        " values (%s, %s, %s, 1000, %s)", (device, str(uuid.uuid4()), label, enabled),
    )
    return device


def apply(db, device: str, source: str, batch_id: int, ops: list[dict], drained: bool = False) -> dict:  # type: ignore[no-untyped-def,type-arg]
    return db.execute(
        "select public.telemetry_apply_batch(%s, %s, %s, %s::jsonb, %s)",
        (device, source, batch_id, json.dumps(ops), drained),
    ).fetchone()[0]


def purge(db, device: str, source: str, batch_id: int, profiles: list[str]) -> dict:  # type: ignore[no-untyped-def,type-arg]
    return db.execute(
        "select public.telemetry_purge_profiles(%s, %s, %s, %s)", (device, source, batch_id, [digest(p) for p in profiles]),
    ).fetchone()[0]


def turn(turn_id: str, profile: str = "p1", **more: object) -> dict:  # type: ignore[type-arg]
    return {"t": "turns", "op": "upsert", "key": [turn_id], "row": {
        "turn_id": turn_id, "session_id": "s1", "profile_id": profile, "local_device_id": "dev", "started_ms": 5,
        "mode": "online", "answered_by": "online", "online_attempted": 1, "model": "m", "status": "completed",
        "total_ms": 9, "top1_distance": 0.25, **more,
    }}


def event(event_id: int, payload: str, **more: object) -> dict:  # type: ignore[type-arg]
    return {"t": "events", "op": "upsert", "key": [event_id], "row": {
        "event_id": event_id, "ts_ms": 7, "level": "INFO", "event": "x.y", "payload": payload, **more,
    }}


def rows(db, sql: str, *args: object) -> list[tuple]:  # type: ignore[no-untyped-def,type-arg]
    return db.execute(sql, args).fetchall()


def test_upserts_updates_and_deletes_mirror_the_laptop(db) -> None:  # type: ignore[no-untyped-def]
    device, source = laptop(db), str(uuid.uuid4())
    ops = [turn("t1"), turn("t2"), {"t": "retrieval_hits", "op": "upsert", "key": ["t1", 1], "row": {
        "turn_id": "t1", "rank": 1, "chunk_id": "c", "book_id": "b", "distance": 0.5, "sent_in_prompt": 1}},
        {"t": "turn_memory_used", "op": "upsert", "key": ["t1", "m1"], "row": {"turn_id": "t1", "memory_id": "m1"}},
        {"t": "sessions", "op": "upsert", "key": ["s1"], "row": {"session_id": "s1", "profile_id": "p1", "created_ms": 3, "class": 9}}]
    assert apply(db, device, source, 1, ops)["status"] == "applied"
    assert rows(db, "select turn_id, total_ms, top1_distance from telemetry_turns order by turn_id") == [("t1", 9, 0.25), ("t2", 9, 0.25)]
    apply(db, device, source, 2, [turn("t1", total_ms=11), {"t": "turns", "op": "delete", "key": ["t2"]}])
    assert rows(db, "select turn_id, total_ms from telemetry_turns") == [("t1", 11)]
    assert rows(db, "select count(*) from telemetry_retrieval_hits") == [(1,)]
    apply(db, device, source, 3, [{"t": "retrieval_hits", "op": "delete", "key": ["t1", 1]}])
    assert rows(db, "select count(*) from telemetry_retrieval_hits") == [(0,)]
    apply(db, device, source, 4, [turn("t1", total_ms=12)])  # the same key again replaces, never duplicates
    assert rows(db, "select count(*), max(total_ms) from telemetry_turns") == [(1, 12)]


def test_unknown_columns_go_into_extra_and_the_view_shows_the_label(db) -> None:  # type: ignore[no-untyped-def]
    device, source = laptop(db, "Room 7"), str(uuid.uuid4())
    op = turn("t1", brand_new_column=5, extra={"odd": "kept"})
    apply(db, device, source, 1, [op])
    assert rows(db, "select extra from telemetry_turns") == [({"odd": "kept", "brand_new_column": 5},)]
    assert rows(db, "select laptop_name, turn_id from telemetry_turns_by_laptop") == [("Room 7", "t1")]


def test_a_laptop_cannot_name_another_laptops_rows(db) -> None:  # type: ignore[no-untyped-def]
    a, b = laptop(db, "a"), laptop(db, "b")
    source_a, source_b = str(uuid.uuid4()), str(uuid.uuid4())
    apply(db, a, source_a, 1, [turn("t1", total_ms=1)])
    spoof = turn("t1", total_ms=99, device_id=a, source_id=source_a)  # claims to be a's row
    apply(db, b, source_b, 1, [spoof, {"t": "turns", "op": "delete", "key": ["nothing"]}])
    assert rows(db, "select device_id::text, total_ms from telemetry_turns order by total_ms") == [(a, 1), (b, 99)]
    apply(db, b, source_b, 2, [{"t": "turns", "op": "delete", "key": ["t1"]}])  # the same key: only b's own goes
    assert rows(db, "select device_id::text from telemetry_turns") == [(a,)]
    purge(db, b, source_b, 3, ["p1"])  # b deleting a profile leaves a's rows alone
    assert rows(db, "select device_id::text from telemetry_turns") == [(a,)]


def test_a_batch_is_applied_whole_or_not_at_all_and_retries_are_safe(db) -> None:  # type: ignore[no-untyped-def]
    device, source = laptop(db), str(uuid.uuid4())
    bad = [turn("t1"), {"t": "turns", "op": "upsert", "key": ["t2"], "row": {"turn_id": "t2", "total_ms": "not a number"}}]
    with pytest.raises(psycopg.errors.Error) as raised:
        apply(db, device, source, 1, bad)
    assert raised.value.sqlstate.startswith("22")
    assert rows(db, "select count(*) from telemetry_turns") == [(0,)]
    assert rows(db, "select count(*) from telemetry_sync_sources") == [(0,)]  # the failed request left nothing behind
    good = [turn("t1"), turn("t2")]
    assert apply(db, device, source, 2, good)["status"] == "applied"
    assert apply(db, device, source, 2, good) == {"status": "stale", "last_batch_id": 2}  # the same request again
    apply(db, device, source, 3, [{"t": "turns", "op": "delete", "key": ["t1"]}])
    late = apply(db, device, source, 2, good)  # an older request that arrives late must not bring t1 back
    assert late["status"] == "stale" and rows(db, "select turn_id from telemetry_turns") == [("t2",)]


@pytest.mark.parametrize("bad", [
    [{"t": "users", "op": "upsert", "key": ["x"], "row": {}}],
    [{"t": "turns", "op": "upsert", "key": ["a", "b"], "row": {"turn_id": "a"}}],
    [{"t": "turns", "op": "drop", "key": ["a"]}],
    [{"t": "turns", "op": "upsert", "key": ["a"]}],
])
def test_only_known_tables_keys_and_operations_are_accepted(db, bad: list[dict]) -> None:  # type: ignore[no-untyped-def,type-arg]
    device = laptop(db)
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        apply(db, device, str(uuid.uuid4()), 1, bad)


def test_a_turned_off_laptop_is_refused(db) -> None:  # type: ignore[no-untyped-def]
    device = laptop(db, enabled=False)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        apply(db, device, str(uuid.uuid4()), 1, [turn("t1")])
    assert rows(db, "select count(*) from telemetry_turns") == [(0,)]


def test_a_payload_is_kept_as_text_and_as_jsonb_only_when_valid(db) -> None:  # type: ignore[no-untyped-def]
    device, source = laptop(db), str(uuid.uuid4())
    ops = [event(1, '{"a": 1, "b": [true]}'), event(2, "{not json"), event(3, "NaN"), event(4, '{"x": 1}}'), event(5, ""),
           {"t": "events", "op": "upsert", "key": [6], "row": {"event_id": 6, "ts_ms": 1}}]
    assert apply(db, device, source, 1, ops)["status"] == "applied"  # invalid JSON fails nothing
    found = {r[0]: r[1:] for r in rows(db, "select event_id, payload, payload_json from telemetry_events")}
    assert found[1] == ('{"a": 1, "b": [true]}', {"a": 1, "b": [True]})
    assert found[2] == ("{not json", None) and found[3] == ("NaN", None) and found[4] == ('{"x": 1}}', None)
    assert found[5] == ("", None) and found[6] == (None, None)


def test_deleting_a_profile_removes_its_rows_and_events_naming_its_ids(db) -> None:  # type: ignore[no-untyped-def]
    device, other, source = laptop(db), laptop(db, "other"), str(uuid.uuid4())
    ops = [
        turn("t1", "gone"), turn("t2", "kept", session_id="s2"),
        {"t": "sessions", "op": "upsert", "key": ["sg"], "row": {"session_id": "sg", "profile_id": "gone"}},
        {"t": "retrieval_hits", "op": "upsert", "key": ["t1", 1], "row": {"turn_id": "t1", "rank": 1}},
        {"t": "turn_memory_used", "op": "upsert", "key": ["t1", "m"], "row": {"turn_id": "t1", "memory_id": "m"}},
        {"t": "retrieval_hits", "op": "upsert", "key": ["t2", 1], "row": {"turn_id": "t2", "rank": 1}},
        event(1, '{"turn": "t1"}'),                       # valid JSON naming a turn of the profile
        event(2, "broken {t1 not json"),                  # invalid JSON naming it
        event(3, '{"who": "gone"}'),                      # naming the profile itself
        event(4, "broken sg"),                            # invalid JSON naming its session
        event(5, "{}", profile_id="gone"), event(6, "{}", session_id="s1"),
        event(7, '{"turn": "t2"}'), event(8, "fine", profile_id="kept"),
    ]
    other_source = str(uuid.uuid4())
    apply(db, device, source, 1, ops)
    apply(db, other, other_source, 1, [turn("t1", "gone"), event(1, "gone")])  # another laptop's, same ids
    result = purge(db, device, source, 2, ["gone"])
    assert result["status"] == "applied" and result["profiles"] == 1
    assert rows(db, "select turn_id from telemetry_turns where device_id = %s", device) == [("t2",)]
    assert rows(db, "select count(*) from telemetry_sessions where device_id = %s", device) == [(0,)]
    assert rows(db, "select turn_id from telemetry_retrieval_hits where device_id = %s", device) == [("t2",)]
    assert rows(db, "select count(*) from telemetry_turn_memory_used where device_id = %s", device) == [(0,)]
    assert {r[0] for r in rows(db, "select event_id from telemetry_events where device_id = %s", device)} == {7, 8}
    assert rows(db, "select count(*) from telemetry_turns where device_id = %s", other) == [(1,)]
    assert rows(db, "select count(*) from telemetry_events where device_id = %s", other) == [(1,)]
    # a batch that was read before the deletion and arrives afterwards is ignored
    assert apply(db, device, source, 1, ops)["status"] == "stale"
    assert purge(db, device, source, 2, ["gone"])["status"] == "stale"
    assert purge(db, device, source, 3, ["unknown-profile"])["profiles"] == 0


def test_a_profile_is_purged_from_every_database_of_the_laptop(db) -> None:  # type: ignore[no-untyped-def]
    device, old, new = laptop(db), str(uuid.uuid4()), str(uuid.uuid4())
    apply(db, device, old, 1, [turn("t1", "gone")])  # the database that was recreated
    apply(db, device, new, 1, [turn("t9", "kept")])
    purge(db, device, new, 2, ["gone"])
    assert rows(db, "select turn_id from telemetry_turns") == [("t9",)]


def test_backfill_is_recorded_once_and_a_new_database_is_a_new_source(db) -> None:  # type: ignore[no-untyped-def]
    device, first, second = laptop(db), str(uuid.uuid4()), str(uuid.uuid4())
    apply(db, device, first, 1, [turn("t1")], drained=False)
    assert rows(db, "select backfilled_at is null from telemetry_sync_sources") == [(True,)]
    apply(db, device, first, 2, [], drained=True)
    marked = rows(db, "select backfilled_at from telemetry_sync_sources")[0][0]
    apply(db, device, first, 3, [], drained=True)
    assert rows(db, "select backfilled_at from telemetry_sync_sources")[0][0] == marked
    apply(db, device, second, 1, [turn("t1", total_ms=2)])  # a recreated database: same ids, own rows
    assert rows(db, "select source_id::text, total_ms from telemetry_turns order by total_ms") == [(second, 2), (first, 9)]
    assert rows(db, "select count(*) from telemetry_sync_sources") == [(2,)]


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_public_roles_reach_nothing(db, role: str) -> None:  # type: ignore[no-untyped-def]
    device = laptop(db)
    apply(db, device, str(uuid.uuid4()), 1, [turn("t1")])
    db.execute(f"set role {role}")
    try:
        for name in ("telemetry_turns", "telemetry_events", "telemetry_sync_sources", "telemetry_turns_by_laptop"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(f"select * from public.{name}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("select public.telemetry_apply_batch(%s, %s, 5, '[]', false)", (device, str(uuid.uuid4())))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("select public.telemetry_purge_profiles(%s, %s, 5, '{}')", (device, str(uuid.uuid4())))
    finally:
        db.execute("reset role")


def test_the_service_role_can_read_and_row_level_security_is_on(db) -> None:  # type: ignore[no-untyped-def]
    flags = rows(db, "select relname, relrowsecurity from pg_class where relname like 'telemetry\\_%%' and relkind = 'r' order by 1")
    assert len(flags) == 6 and all(on for _, on in flags)
    assert rows(db, "select count(*) from pg_policies where tablename like 'telemetry\\_%%'") == [(0,)]
    db.execute("set role service_role")
    try:
        assert rows(db, "select count(*) from public.telemetry_turns") == [(0,)]
    finally:
        db.execute("reset role")
