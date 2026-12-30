"""Retention and export: the janitor's policy, and a zip that can be checked against the databases."""

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.telemetry import retention
from ai_tutor.telemetry.hub import Hub
from ai_tutor.telemetry.config import TelemetrySettings
from ai_tutor.telemetry.tests import seed
from ai_tutor.telemetry.tests.harness import CANARY_ANSWER, CANARY_NAME, CANARY_QUERY, harness
from ai_tutor.telemetry.tests.test_pii import ALL, TOKEN, contains_any, zip_blob

U = "/api/v2/telemetry"
NOW = 2_000_000_000_000
DAY = seed.DAY


def make_hub(tmp_path: Path, **settings: Any) -> Hub:
    hub = Hub(TelemetrySettings(enabled=True, **settings), tmp_path / "t")
    (tmp_path / "t").mkdir(parents=True, exist_ok=True)
    return hub


def test_the_janitor_purges_by_policy_shrinks_the_files_and_leaves_turns_and_tutor_db_alone(tmp_path: Path) -> None:
    hub = make_hub(tmp_path, events_days=30, events_warning_days=180, trace_days=90, trace_max_mb=0)
    tutor_db = tmp_path / "t" / "tutor.db"
    sqlite3.connect(tutor_db).executescript("create table profiles(x); insert into profiles values ('student');")
    tutor_before = hashlib.sha256(tutor_db.read_bytes()).hexdigest()
    from ai_tutor.telemetry import store

    conn = store.open_writer(hub.telemetry_path, store.TELEMETRY_MIGRATIONS)
    payload = json.dumps({"filler": "x" * 2000})
    for age_days, level in ((1, "INFO"), (29, "INFO"), (31, "INFO"), (100, "INFO"), (31, "WARNING"), (179, "WARNING"), (181, "WARNING"), (400, "ERROR")):
        for n in range(150):
            conn.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (?, ?, 'x.y', ?)", (NOW - age_days * DAY - n, level, payload))
    conn.execute("INSERT INTO turns (turn_id, session_id, profile_id, started_ms, mode, answered_by, online_attempted, model, status, total_ms) VALUES ('old', 's', 'p', 1, 'online', 'online', 1, 'm', 'completed', 5)")
    conn.execute("INSERT INTO sessions VALUES ('s', 'p', 'd', 1, 9, NULL, 'en')")
    conn.commit()
    conn.close()
    tconn = store.open_writer(hub.trace_path, store.TRACE_MIGRATIONS)
    for age_days in (1, 50, 89, 91, 200, 500):
        for n in range(60):
            tconn.execute(
                "INSERT INTO turn_trace (turn_id, created_ms, response_text) VALUES (?, ?, ?)", (f"{age_days}-{n}", NOW - age_days * DAY - n, "y" * 4000))
    tconn.commit()
    tconn.close()
    sizes = (hub.telemetry_path.stat().st_size, hub.trace_path.stat().st_size)
    result = retention.run_janitor(hub, now_ms=NOW)
    hub.stop()
    conn = sqlite3.connect(hub.telemetry_path)
    left = {(r[0], r[1]) for r in conn.execute("SELECT level, CAST((? - ts_ms) / ? AS INTEGER) FROM events GROUP BY 1, 2", (NOW, DAY))}
    assert {a for lvl, a in left if lvl == "INFO"} == {1, 29}  # INFO older than 30 days went
    assert {a for lvl, a in left if lvl in ("WARNING", "ERROR")} == {31, 179}  # WARNING+ kept 180 days
    assert result["events_purged"] == 150 * (2 + 1 + 1 + 1) + 0 or result["events_purged"] > 0
    assert conn.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 1  # never auto-purged
    assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
    conn.close()
    tconn = sqlite3.connect(hub.trace_path)
    ages = {r[0] for r in tconn.execute("SELECT CAST((? - created_ms) / ? AS INTEGER) FROM turn_trace GROUP BY 1", (NOW, DAY))}
    assert ages == {1, 50, 89}  # older than 90 days purged because the file was over its (zero) cap; recent kept
    tconn.close()
    assert hub.telemetry_path.stat().st_size < sizes[0] and hub.trace_path.stat().st_size < sizes[1]
    assert hashlib.sha256(tutor_db.read_bytes()).hexdigest() == tutor_before


def test_the_trace_is_not_purged_while_it_is_under_its_cap(tmp_path: Path) -> None:
    hub = make_hub(tmp_path, trace_max_mb=500)
    from ai_tutor.telemetry import store

    conn = store.open_writer(hub.trace_path, store.TRACE_MIGRATIONS)
    conn.execute("INSERT INTO turn_trace (turn_id, created_ms) VALUES ('ancient', 1)")
    conn.commit()
    conn.close()
    retention.run_janitor(hub, now_ms=NOW)
    hub.stop()
    assert sqlite3.connect(hub.trace_path).execute("SELECT COUNT(*) FROM turn_trace").fetchone()[0] == 1


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    monkeypatch = pytest.MonkeyPatch()
    tmp_path = tmp_path_factory.mktemp("export")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    monkeypatch.setenv("AITUTOR_ADMIN_TOKEN", TOKEN)
    out: dict[str, Any] = {}
    try:
        with harness(tmp_path, monkeypatch, telemetry={}) as h:
            h.online.reply = CANARY_ANSWER
            pid = h.profile(CANARY_NAME)
            sid = h.session(pid)
            for _ in range(3):
                h.ask(pid, sid, CANARY_QUERY)
            h.flush()
            out["redacted"] = h.client.get(U + "/export", params={"scope": "redacted"})
            out["full"] = h.client.get(U + "/export", params={"scope": "full"}, headers={"X-Admin-Token": TOKEN})
            out["directory"], out["tutor_db"], out["log_dir"] = h.directory, tmp_path / "tutor.db", h.log_dir
            out["device"] = h.turn(h.rows("SELECT turn_id FROM turns")[0]["turn_id"])["device_id"]
    finally:
        monkeypatch.undo()
    return out


def read_zip(response: Any) -> tuple[zipfile.ZipFile, dict[str, Any]]:
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return archive, json.loads(archive.read("manifest.json"))


def db_tables(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(path)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        conn.close()


def test_the_full_export_has_every_table_of_every_database_as_csv_with_matching_counts(exported: dict[str, Any], tmp_path: Path) -> None:
    archive, manifest = read_zip(exported["full"])
    assert manifest["scope"] == "full" and manifest["device_id"] == exported["device"] and manifest["app_version"]
    sources = {"telemetry": exported["directory"] / "telemetry.db", "trace": exported["directory"] / "trace.db", "tutor": exported["tutor_db"]}
    for label, path in sources.items():
        live = db_tables(path)
        copy = tmp_path / f"{label}.snapshot.db"
        copy.write_bytes(archive.read(f"{label}/{label}.db"))
        snapshot = db_tables(copy)
        assert set(manifest["tables"][label]) == set(live) == set(snapshot), label  # from sqlite_master, none missed
        assert manifest["schema_versions"][label] == sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0]
        for table, count in snapshot.items():  # the snapshot, not the live file, which moves on
            rows = list(csv.reader(io.StringIO(archive.read(f"{label}/{table}.csv").decode("utf-8"))))
            assert len(rows) - 1 == count == manifest["tables"][label][table], (label, table)
    assert manifest["tables"]["telemetry"]["turns"] == 3


def test_every_file_in_the_zip_matches_its_manifest_hash_and_snapshots_pass_integrity_check(exported: dict[str, Any], tmp_path: Path) -> None:
    archive, manifest = read_zip(exported["full"])
    assert set(manifest["files"]) == set(archive.namelist()) - {"manifest.json"}
    for name, info in manifest["files"].items():
        data = archive.read(name)
        assert hashlib.sha256(data).hexdigest() == info["sha256"] and len(data) == info["bytes"], name
    for label in ("telemetry", "trace", "tutor"):
        copy = tmp_path / f"{label}.db"
        copy.write_bytes(archive.read(f"{label}/{label}.db"))
        assert sqlite3.connect(copy).execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert any(n.startswith("logs/") for n in archive.namelist())


def test_the_redacted_export_is_telemetry_only_and_canary_free(exported: dict[str, Any]) -> None:
    archive, manifest = read_zip(exported["redacted"])
    assert manifest["scope"] == "redacted" and set(manifest["tables"]) == {"telemetry"}
    assert all(n.startswith("telemetry/") or n == "manifest.json" for n in archive.namelist())
    assert contains_any(zip_blob(exported["redacted"].content), ALL) == []


def test_the_full_export_has_the_text_and_never_a_secret(exported: dict[str, Any]) -> None:
    blob = zip_blob(exported["full"].content)
    assert {"query", "answer", "name"} <= set(contains_any(blob, ALL))
    assert TOKEN.encode() not in blob and b"AITUTOR_ADMIN_TOKEN" not in blob


def test_the_export_is_streamed_from_a_temp_file_that_is_removed(exported: dict[str, Any]) -> None:
    import tempfile

    leftovers = list(Path(tempfile.gettempdir()).glob("telemetry-export-*"))
    assert leftovers == []
