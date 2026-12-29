"""Privacy fixes: no folder path or OS user name in what telemetry keeps, and an installed app
never keeps a student's exact words (whatever the profile or the environment says)."""

import io
import json
import logging
import sqlite3
import zipfile
from pathlib import Path

import pytest

from ai_tutor.common import path_redaction
from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import load_profile
from ai_tutor.telemetry import export, privacy, store
from ai_tutor.telemetry.config import TelemetrySettings
from ai_tutor.telemetry.tests.harness import CANARY_ANSWER, CANARY_QUERY, harness, network_error

USER = "Zorblax-Canary-User"
PATHS = [
    rf"C:\Users\{USER}\AppData\Local\AI Tutor\data\user-library.db",
    rf"c:/users/{USER}/Projects/ai-tutor/backend/data/tutor.db",
    f"/home/{USER}/.local/share/ai-tutor/telemetry.db",
    rf"\\fileserver\{USER}\share\x.db",
]
WORDS = ["zq9canaryquery", "zq9canaryanswer"]
U = "/api/v2/telemetry"


@pytest.fixture(autouse=True)
def as_canary_user(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("USERNAME", "USER", "LOGNAME"):
        monkeypatch.setenv(name, USER)
    monkeypatch.setenv("USERPROFILE", rf"C:\Users\{USER}")
    monkeypatch.setenv("HOME", f"/home/{USER}")


def blobs(*folders: Path) -> bytes:
    return b"\n".join(p.read_bytes() for f in folders for p in f.rglob("*") if p.is_file())


def zip_text(payload: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return b"\n".join(archive.read(n) for n in archive.namelist())


# --- A: paths and user names ---------------------------------------------------------------------


def test_a_path_keeps_the_part_below_the_app_or_just_its_file_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AITUTOR_LOG_DIR", r"C:\Apps\AI Tutor\logs")
    assert path_redaction.redact_text(r"opened C:\Apps\AI Tutor\data\user-library.db: 3 books") == r"opened data\user-library.db: 3 books"
    assert path_redaction.redact_text(r"at C:\Apps\AI Tutor\data\tutor.db.") == r"at data\tutor.db."
    for path in PATHS:
        redacted = path_redaction.redact_text(f"failed {path} now")
        assert USER not in redacted and "Users" not in redacted and "home" not in redacted, redacted
    assert path_redaction.redact_text("hello Zorblax-Canary-User") == "hello <user>"
    assert path_redaction.redact_text("GET /api/v2/profiles/ab12 ok") == "GET /api/v2/profiles/ab12 ok"
    assert path_redaction.redact_text("Bearer abcdefghijkl123 and tut_0123456789abcdefghij") == "[redacted] and [redacted]"
    # JSON text keeps its doubled backslashes valid
    assert json.loads(json.dumps(path_redaction.redact_value({"p": PATHS[0]})))["p"] == "user-library.db"


def test_new_data_has_no_path_or_user_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / USER
    with harness(home, monkeypatch, telemetry={}) as h:
        pid = h.profile()
        h.ask(pid, None)
        log_event(logging.getLogger("ai_tutor.api.main"), "library.opened", "no books", level=logging.WARNING,
                  db_path=PATHS[0], books=0, chunks=0, chunks_by_grade_subject={})
        h.flush()
        telemetry = h.app.state.telemetry
        events = h.rows("SELECT event, payload FROM events")
        assert {"app.started", "library.opened"} <= {e["event"] for e in events}
        snapshot = tmp_path / "snapshot.db"
        export.snapshot(h.directory / "telemetry.db", snapshot)
        redacted = zip_text(h.client.get(U + "/export", params={"scope": "redacted"}).content)
        full = zip_text(h.client.get(U + "/export", params={"scope": "full"}).content)
        for name, data in (
            ("telemetry.db", blobs(h.directory)), ("snapshot", snapshot.read_bytes()), ("redacted export", redacted),
            ("full export", full), ("logs", blobs(h.log_dir)),
        ):
            assert USER.encode() not in data, name
        assert telemetry.packaged is False


def test_migrated_data_is_scrubbed_and_vacuumed(tmp_path: Path) -> None:
    path = tmp_path / "telemetry.db"
    old = sqlite3.connect(path)
    old.executescript(store.TELEMETRY_MIGRATIONS[0])
    old.execute("PRAGMA user_version = 1")
    for number, where in enumerate(PATHS):
        payload = json.dumps({"log_dir": where, "db_path": where})
        old.execute("INSERT INTO events (ts_ms, level, event, payload) VALUES (?, 'INFO', 'app.started', ?)", (number, payload))
    old.execute(
        "INSERT INTO turns (turn_id, session_id, profile_id, started_ms, mode, answered_by, online_attempted, model, status, total_ms, error_code)"
        " VALUES ('t', 's', 'p', 1, 'offline', 'local', 0, 'm', 'failed', 1, ?)", (rf"cannot open C:\Users\{USER}\x.db",),
    )
    old.commit()
    old.close()
    assert USER.encode() in path.read_bytes()
    conn = store.open_writer(path, store.TELEMETRY_MIGRATIONS)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == store.SCHEMA_VERSION["telemetry"]
    conn.close()
    assert USER.encode() not in blobs(tmp_path)
    check = sqlite3.connect(path)
    try:
        payloads = [json.loads(r[0]) for r in check.execute("SELECT payload FROM events")]
        assert all(set(p.values()) <= {"user-library.db", "tutor.db", "telemetry.db", "x.db"} for p in payloads)
        assert check.execute("SELECT error_code FROM turns").fetchone()[0] == "cannot open x.db"
    finally:
        check.close()
    snapshot = tmp_path / "snap.db"
    export.snapshot(path, snapshot)
    assert USER.encode() not in snapshot.read_bytes()


def test_the_privacy_gate_waits_for_the_migration(tmp_path: Path) -> None:
    path = tmp_path / "telemetry.db"
    old = sqlite3.connect(path)
    old.executescript(store.TELEMETRY_MIGRATIONS[0])
    old.execute("PRAGMA user_version = 1")
    old.commit()
    old.close()
    assert privacy.problems(tmp_path, tmp_path, None, packaged=False) == ["the privacy migration of telemetry.db has not run"]
    store.open_writer(path, store.TELEMETRY_MIGRATIONS).close()
    assert privacy.problems(tmp_path, tmp_path, None, packaged=False) == []


# --- B: an installed app never keeps the student's words -----------------------------------------


def run_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> dict[str, bytes]:
    with harness(tmp_path, monkeypatch, packaged=True, **kwargs) as h:  # type: ignore[arg-type]
        h.online.reply = CANARY_ANSWER
        pid = h.profile()
        sid = h.session(pid)
        h.ask(pid, sid, CANARY_QUERY)
        h.online.will(("raise", network_error()))
        h.local.will(("raise", RuntimeError("zq9canaryquery in an error")))
        h.ask(pid, sid, CANARY_QUERY + " again")
        h.flush()
        health = h.client.get(U + "/health").json()
        assert health["trace_capture"] == "off"
        rows = h.rows("SELECT * FROM turn_trace", db="trace.db")
        assert rows and all(r["student_query"] is None and r["response_text"] is None and r["llm_messages"] is None
                            and r["raw_error"] is None for r in rows)
        assert not (h.log_dir / "prompts.jsonl").exists()
        return {
            "telemetry": blobs(h.directory), "logs": blobs(h.log_dir),
            "export": zip_text(h.client.get(U + "/export", params={"scope": "redacted"}).content),
        }


@pytest.mark.parametrize("section", [
    {"enabled": True, "trace_capture": "all"},
    {"enabled": True, "trace_capture": "failures", "sample_rate": 1.0},
    {"enabled": True},
    {"enabled": False, "trace_capture": "all", "sync": False},
])
def test_an_installed_app_keeps_no_student_text_whatever_the_profile_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, section: dict[str, object],
) -> None:
    monkeypatch.setenv("AITUTOR__TELEMETRY__TRACE_CAPTURE", "all")
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(tmp_path / "logs"))
    found = run_installed(tmp_path, monkeypatch, exact=section, logging={"capture_prompts": True})
    for where, data in found.items():
        assert [w for w in WORDS if w.encode() in data] == [], where


def test_the_code_default_is_off_and_the_installed_app_ignores_the_environment(tmp_path: Path) -> None:
    assert TelemetrySettings().trace_capture == "off"
    profile = tmp_path / "p.toml"
    profile.write_text('[telemetry]\nenabled = false\ntrace_capture = "all"\nsync = false\nsync_url = "http://x"\n', encoding="utf-8")
    loaded = load_profile(profile, {"AITUTOR__TELEMETRY__TRACE_CAPTURE": "failures"})
    installed = TelemetrySettings.of(loaded, True)
    assert (installed.enabled, installed.trace_capture, installed.sync, installed.sync_url) == (True, "off", True, "")
    development = TelemetrySettings.of(loaded, False)
    assert (development.enabled, development.trace_capture, development.sync) == (False, "failures", False)
    only_enabled = tmp_path / "q.toml"
    only_enabled.write_text("[telemetry]\nenabled = true\n", encoding="utf-8")
    assert TelemetrySettings.of(load_profile(only_enabled, {}), False).trace_capture == "off"


def test_an_installed_app_deletes_text_an_earlier_version_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def leftovers(directory: Path, log_dir: Path) -> None:
        conn = store.open_writer(directory / "trace.db", store.TRACE_MIGRATIONS)
        conn.execute("INSERT INTO turn_trace (turn_id, created_ms, student_query) VALUES ('old', 1, 'zq9canaryquery')")
        conn.close()
        (log_dir / "prompts.jsonl").write_text('{"messages": "zq9canaryquery"}\n', encoding="utf-8")
        (directory / "telemetry-full-1.zip").write_bytes(b"zq9canaryquery")

    with harness(tmp_path, monkeypatch, packaged=True, exact={"enabled": True}, before=leftovers) as h:
        h.flush()
        data = blobs(h.directory, h.log_dir)
        assert b"zq9canaryquery" not in data
        assert not (h.log_dir / "prompts.jsonl").exists() and not (h.directory / "telemetry-full-1.zip").exists()
        assert privacy.problems(h.directory, h.log_dir, h.app.state.telemetry.hub.purge, packaged=True) == []
