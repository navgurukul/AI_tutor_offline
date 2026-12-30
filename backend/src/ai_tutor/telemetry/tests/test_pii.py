"""PII canaries: a student's words reach trace.db, the token-gated trace and the full export, and nowhere else."""

import io
import json
import os
import zipfile
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.common.errors import ModelUnavailable
from ai_tutor.rag.providers.sample.passages import PASSAGES
from ai_tutor.telemetry.tests.harness import (
    CANARY_ANSWER,
    CANARY_MEMORY,
    CANARY_NAME,
    CANARY_QUERY,
    Harness,
    harness,
    network_error,
)

CHUNK_CANARY = next(p.text for p in PASSAGES if "inertia" in p.text.lower())[:60]
TOKEN = "t0ken-zq9secret"
ALL = {"name": CANARY_NAME, "query": "zq9canaryquery", "answer": "zq9canaryanswer", "memory": CANARY_MEMORY,
       "chunk": CHUNK_CANARY, "exception": "zq9canaryexception"}
U = "/api/v2/telemetry"


class Boom(Exception):
    pass


def run_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: Any = None) -> dict[str, Any]:
    """Runs turns that touch every canary, including a failure whose exception message holds one."""
    monkeypatch.setenv("AITUTOR_ADMIN_TOKEN", TOKEN)
    out: dict[str, Any] = {}
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        h.online.reply = CANARY_ANSWER
        pid = h.profile(CANARY_NAME, interests=[CANARY_MEMORY])
        h.agree(pid)
        sid = h.session(pid)
        out["ok"] = h.ask(pid, sid, CANARY_QUERY)["turn_id"]
        h.online.will(("raise", network_error()))
        out["fallback"] = h.ask(pid, sid, CANARY_QUERY + " again")["turn_id"]
        h.local.will(("raise", Boom("zq9canaryexception raised with the student's words")))
        h.online.will(("raise", ModelUnavailable("down zq9canaryexception", None)))
        out["failed"] = h.ask(pid, sid, CANARY_QUERY + " third")["turn_id"]
        out["pid"], out["sid"] = pid, sid
        h.flush()
        out["responses"] = collect_responses(h, out)
        out["full_zip"] = h.client.get(U + "/export", params={"scope": "full"}, headers={"X-Admin-Token": TOKEN}).content
        out["redacted_zip"] = h.client.get(U + "/export", params={"scope": "redacted"}).content
        out["trace_with_token"] = h.client.get(f"{U}/turns/{out['ok']}", params={"include_trace": True}, headers={"X-Admin-Token": TOKEN}).text
        out["directory"], out["log_dir"] = h.directory, h.log_dir
        if after:
            after(h, out)
    return out


def collect_responses(h: Harness, out: dict[str, Any]) -> list[str]:
    paths = ["/metrics", "/overview", "/timeseries?metric=turns", "/turns", f"/turns/{out['ok']}", f"/turns/{out['failed']}",
             f"/turns/{out['fallback']}", "/sessions", f"/sessions/{out['sid']}", "/profiles", f"/profiles/{out['pid']}", "/health"]
    bodies = []
    for path in paths:
        response = h.client.get(U + path)
        assert response.status_code == 200, (path, response.text)
        bodies.append(response.text)
    return bodies


def contains_any(data: bytes | str, canaries: dict[str, str]) -> list[str]:
    blob = data if isinstance(data, bytes) else data.encode("utf-8")
    return [name for name, value in canaries.items() if value.encode("utf-8") in blob]


def zip_blob(payload: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return b"\n".join(archive.read(name) for name in archive.namelist())


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    monkeypatch = pytest.MonkeyPatch()
    tmp_path = tmp_path_factory.mktemp("pii")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    try:
        return run_session(tmp_path, monkeypatch)
    finally:
        monkeypatch.undo()


def test_canaries_are_absent_from_the_log_files(session: dict[str, Any]) -> None:
    for name in ("backend.log", "debug.log"):
        text = (session["log_dir"] / name).read_bytes()
        assert text, f"{name} is empty: the check would pass for nothing"
        assert contains_any(text, ALL) == [], name


def test_canaries_are_absent_from_telemetry_db(session: dict[str, Any]) -> None:
    for path in session["directory"].glob("telemetry.db*"):
        assert contains_any(path.read_bytes(), ALL) == [], path.name
    assert (session["directory"] / "telemetry.db").stat().st_size > 0


def test_canaries_are_absent_from_every_api_response_without_a_token(session: dict[str, Any]) -> None:
    assert len(session["responses"]) == 12
    for body in session["responses"]:
        assert contains_any(body, ALL) == []


def test_canaries_are_absent_from_the_redacted_export(session: dict[str, Any]) -> None:
    assert contains_any(zip_blob(session["redacted_zip"]), ALL) == []
    names = zipfile.ZipFile(io.BytesIO(session["redacted_zip"])).namelist()
    assert not any(n.startswith(("trace/", "tutor/", "logs/")) for n in names)


def test_canaries_are_present_only_where_text_belongs(session: dict[str, Any]) -> None:
    trace = b"".join(p.read_bytes() for p in session["directory"].glob("trace.db*"))
    found = contains_any(trace, ALL)
    assert {"query", "answer", "memory", "chunk"} <= set(found)
    token_response = json.loads(session["trace_with_token"])["trace"]
    assert "zq9canaryquery" in token_response["student_query"] and "zq9canaryanswer" in token_response["response_text"]
    assert CHUNK_CANARY in json.dumps(token_response["rag_chunks"])
    assert CANARY_MEMORY in json.dumps(token_response["memories_used"])
    system = token_response["llm_messages"][0]["content"]
    assert token_response["llm_messages"][-1]["role"] == "user" and system
    full = zip_blob(session["full_zip"])
    assert {"name", "query", "answer", "memory", "chunk"} <= set(contains_any(full, ALL))  # the name is in tutor.db


def test_the_exception_message_never_reaches_a_log_but_its_class_does(session: dict[str, Any]) -> None:
    text = (session["log_dir"] / "backend.log").read_text(encoding="utf-8")
    assert "zq9canaryexception" not in text
    assert "Boom" in text  # the class name and the frames stay, so the failure can be found


def test_missing_or_wrong_token_is_403_and_returns_no_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AITUTOR_ADMIN_TOKEN", TOKEN)
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        monkeypatch.setenv("AITUTOR_ADMIN_TOKEN", TOKEN)
        h.online.reply = CANARY_ANSWER
        pid = h.profile(CANARY_NAME)
        turn_id = h.ask(pid, None, CANARY_QUERY)["turn_id"]
        h.flush()
        for headers in ({}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": TOKEN + "x"}):
            for url, params in ((f"{U}/turns/{turn_id}", {"include_trace": True}), (f"{U}/export", {"scope": "full"})):
                response = h.client.get(url, params=params, headers=headers)
                assert response.status_code == 403 and response.json()["code"] == "ADMIN_TOKEN_REQUIRED"
                assert contains_any(response.text, ALL) == []
        ok = h.client.get(f"{U}/turns/{turn_id}", params={"include_trace": True}, headers={"X-Admin-Token": TOKEN})
        assert ok.status_code == 200 and ok.json()["trace"]["student_query"]
        # no token in a log either
        h.flush()
    assert TOKEN not in (h.log_dir / "backend.log").read_text(encoding="utf-8")
    assert TOKEN not in (h.log_dir / "debug.log").read_text(encoding="utf-8")


def test_an_unset_admin_token_is_allowed_in_development_and_refused_when_packaged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with harness(tmp_path, monkeypatch, telemetry={}) as h:
        pid = h.profile()
        turn_id = h.ask(pid, None)["turn_id"]
        h.flush()
        assert h.client.get(f"{U}/turns/{turn_id}", params={"include_trace": True}).status_code == 200
        monkeypatch.setenv("PACKAGED", "1")
        response = h.client.get(f"{U}/turns/{turn_id}", params={"include_trace": True})
        assert response.status_code == 403
        assert h.client.get(f"{U}/export", params={"scope": "full"}).status_code == 403
        assert h.client.get(f"{U}/turns/{turn_id}").status_code == 200  # no text: no token needed
        assert os.environ["PACKAGED"] == "1"
