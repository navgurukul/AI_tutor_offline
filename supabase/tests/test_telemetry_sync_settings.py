"""telemetry_sync_settings per device, and the default in its own table, against a real Postgres.

Same setup as test_telemetry_rows.py (`pip install pgserver "psycopg[binary]" pytest`; never a real project).
Each test makes its own database, builds the schema as an older project has it, adds laptops, then runs
the migration, so what it does to existing data is what is tested.
"""

import itertools
import uuid
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver")
psycopg = pytest.importorskip("psycopg")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
BEFORE = ["20261026120000_tutor_gateway.sql", "20261028120000_tutor_laptop_ip.sql", "20261229120000_telemetry_sync.sql"]
NEW = "20261231120000_telemetry_sync_settings_per_device.sql"
counter = itertools.count()


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory):  # type: ignore[no-untyped-def]
    instance = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    with psycopg.connect(instance.get_uri(), autocommit=True) as conn:
        for role in ("anon", "authenticated", "service_role"):
            conn.execute(f"create role {role} nologin")
    yield instance
    instance.cleanup()


@pytest.fixture
def db(server):  # type: ignore[no-untyped-def]
    """A fresh database with the migrations before this one (and the storage table Supabase provides)."""
    name = f"t{next(counter)}"
    with psycopg.connect(server.get_uri(), autocommit=True) as admin:
        admin.execute(f"create database {name}")
    with psycopg.connect(server.get_uri(database=name), autocommit=True) as conn:
        conn.execute("create schema storage; create table storage.buckets (id text primary key, name text, public boolean)")
        for file in BEFORE:
            conn.execute((MIGRATIONS / file).read_text(encoding="utf-8"))
        yield conn


def laptop(db) -> str:  # type: ignore[no-untyped-def]
    device = str(uuid.uuid4())
    db.execute(
        "insert into public.tutor_devices (device_id, install_id, label, daily_token_limit) values (%s, %s, 'x', 1000)",
        (device, str(uuid.uuid4())),
    )
    return device


def migrate(db) -> None:  # type: ignore[no-untyped-def]
    db.execute((MIGRATIONS / NEW).read_text(encoding="utf-8"))


def values(db) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {device: n for device, n in db.execute("select device_id::text, zip_every_n_turns from public.telemetry_sync_settings")}


def default(db) -> int:  # type: ignore[no-untyped-def]
    return db.execute("select zip_every_n_turns from public.telemetry_sync_defaults").fetchone()[0]


def test_the_global_value_moves_laptops_keep_their_own_and_every_laptop_gets_a_row(db) -> None:  # type: ignore[no-untyped-def]
    custom, plain = laptop(db), laptop(db)
    db.execute("update public.telemetry_sync_settings set zip_every_n_turns = 35 where device_id is null")  # the global one
    db.execute("insert into public.telemetry_sync_settings (device_id, zip_every_n_turns) values (%s, 5)", (custom,))
    migrate(db)
    assert default(db) == 35
    assert values(db) == {custom: 5, plain: 35}  # its own value kept; the other laptop got the default
    assert db.execute("select count(*) from public.telemetry_sync_settings where device_id is null").fetchone()[0] == 0
    columns = [r[0] for r in db.execute("select column_name from information_schema.columns where table_name = 'telemetry_sync_settings'")]
    assert sorted(columns) == ["device_id", "zip_every_n_turns"]
    pk = db.execute(
        "select a.attname from pg_index i join pg_attribute a on a.attrelid = i.indrelid and a.attnum = any(i.indkey)"
        " where i.indrelid = 'public.telemetry_sync_settings'::regclass and i.indisprimary").fetchall()
    assert pk == [("device_id",)]


def test_a_project_whose_table_has_an_id_column_is_handled_too(db) -> None:  # type: ignore[no-untyped-def]
    one, two = laptop(db), laptop(db)
    db.execute("alter table public.telemetry_sync_settings add column id bigint generated always as identity primary key")
    db.execute("insert into public.telemetry_sync_settings (device_id, zip_every_n_turns) values (%s, 9)", (one,))
    migrate(db)
    assert values(db) == {one: 9, two: 20} and default(db) == 20
    assert "id" not in [r[0] for r in db.execute("select column_name from information_schema.columns where table_name = 'telemetry_sync_settings'")]


def test_the_default_is_one_row_the_check_and_the_cascade_stay(db) -> None:  # type: ignore[no-untyped-def]
    device = laptop(db)
    migrate(db)
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("insert into public.telemetry_sync_defaults (zip_every_n_turns) values (7)")
    for bad in (0, -3):
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("update public.telemetry_sync_settings set zip_every_n_turns = %s", (bad,))
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("update public.telemetry_sync_defaults set zip_every_n_turns = %s", (bad,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("insert into public.telemetry_sync_settings (device_id, zip_every_n_turns) values (%s, 4)", (device,))
    db.execute("delete from public.tutor_devices where device_id = %s", (device,))
    assert values(db) == {}  # the row goes with its laptop


def test_a_new_laptop_gets_the_default_and_changes_stay_with_their_own_laptop(db) -> None:  # type: ignore[no-untyped-def]
    old = laptop(db)
    migrate(db)
    first = laptop(db)
    assert values(db) == {old: 20, first: 20}
    db.execute("update public.telemetry_sync_settings set zip_every_n_turns = 3 where device_id = %s", (first,))
    assert values(db) == {old: 20, first: 3}  # one laptop's N changes that laptop only
    db.execute("update public.telemetry_sync_defaults set zip_every_n_turns = 50")
    assert values(db) == {old: 20, first: 3}  # the default reaches no laptop that exists
    later = laptop(db)
    assert values(db) == {old: 20, first: 3, later: 50}  # only laptops enrolled afterwards


def test_a_failure_making_the_row_never_blocks_enrollment(db, caplog) -> None:  # type: ignore[no-untyped-def]
    migrate(db)
    db.execute("alter table public.telemetry_sync_settings add constraint boom check (zip_every_n_turns < 0) not valid")
    device = laptop(db)  # the settings insert inside the trigger fails; the laptop is registered all the same
    assert db.execute("select count(*) from public.tutor_devices where device_id = %s", (device,)).fetchone()[0] == 1
    assert device not in values(db)
    db.execute("alter table public.telemetry_sync_settings drop constraint boom")
    db.execute("delete from public.telemetry_sync_defaults")  # no default row at all: the new laptop still gets 20
    other = laptop(db)
    assert values(db)[other] == 20


def test_rls_is_on_with_no_policy_and_public_roles_reach_nothing(db) -> None:  # type: ignore[no-untyped-def]
    laptop(db)
    migrate(db)
    flags = db.execute(
        "select relname, relrowsecurity from pg_class where relname in ('telemetry_sync_settings', 'telemetry_sync_defaults') order by 1"
    ).fetchall()
    assert flags == [("telemetry_sync_defaults", True), ("telemetry_sync_settings", True)]
    assert db.execute("select count(*) from pg_policies where tablename like 'telemetry_sync_%'").fetchone()[0] == 0
    for role in ("anon", "authenticated"):
        db.execute(f"set role {role}")
        try:
            for table in ("telemetry_sync_settings", "telemetry_sync_defaults"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    db.execute(f"select * from public.{table}")
        finally:
            db.execute("reset role")
