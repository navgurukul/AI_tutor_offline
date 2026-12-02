"""What the app writes for a turn: backend.log, turns-backend.csv and prompts.jsonl (15)."""

import asyncio
import csv
import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ai_tutor.api.main import create_app
from ai_tutor.api.middleware.request_id import RequestId
from ai_tutor.api.telemetry.turns import COLUMNS, TURNS_FILE
from ai_tutor.api.tests.test_turns import ask, new_profile, start_session
from ai_tutor.common import logs
from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.rag import RetrievalQuery, RetrievalResult
from ai_tutor.rag.providers.sample.knowledge_base import SampleKnowledgeBase

REPLY = "Inertia is the tendency of an object to keep doing what it is already doing."
ALL_ON = {"file": True, "turn_csv": True, "capture_prompts": True, "console": "off"}

Run = Callable[..., TestClient]


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    """Starts the app with these [logging] settings, writing into tmp_path."""
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(tmp_path))
    clients: list[TestClient] = []

    def start(reply: str = REPLY, **logging: Any) -> TestClient:
        profile = Profile(
            "test",
            {
                "chat_model": {"provider": "fake", "reply": reply},
                "knowledge_base": {"provider": "sample"},
                "logging": {**ALL_ON, **logging},
            },
        )
        client = TestClient(create_app(profile), raise_server_exceptions=False)
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


def stop(client: TestClient) -> None:
    """Shuts the app down, which writes out what is still queued."""
    client.__exit__(None, None, None)


def log_lines(log_dir: Path) -> list[dict[str, Any]]:
    text = (log_dir / "backend.log").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def csv_rows(log_dir: Path) -> list[dict[str, str]]:
    with (log_dir / TURNS_FILE).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def chat(client: TestClient) -> tuple[str, str]:
    """A fresh profile and a session in it. Each app run in a test shares one database."""
    profile_id = new_profile(client, f"Student {uuid4().hex[:8]}")
    return profile_id, start_session(client, profile_id)


def test_every_line_of_a_turn_carries_its_request_and_turn_ids(run: Run, tmp_path: Path) -> None:
    client = run(levels="ai_tutor.tutor=DEBUG")
    profile_id, session_id = chat(client)
    response = ask(client, profile_id, session_id, "What is inertia?")
    stop(client)

    request_id = response.headers["x-request-id"]
    lines = [line for line in log_lines(tmp_path) if line.get("request_id") == request_id]
    events = [line.get("event") for line in lines]
    assert events.count("turn.stage") == 4  # accepted, retrieved, streaming, done
    assert events[-2:] == ["turn.completed", "http.request"]
    turn_id = lines[-2]["turn_id"]
    assert all(line["turn_id"] == turn_id for line in lines)
    assert all(line["session_id"] == session_id for line in lines)

    completed, request = lines[-2], lines[-1]
    assert (completed["status"], completed["chat_model"], completed["profile"]) == (
        "completed",
        "fake:scripted",
        "test",
    )
    assert request["route"] == "/api/v2/profiles/{profile_id}/sessions/{session_id}/turns"
    assert (request["status"], request["client_gone"]) == (200, False)


def test_each_turn_is_one_csv_row_under_the_contract_header(run: Run, tmp_path: Path) -> None:
    client = run()
    profile_id, session_id = chat(client)
    ask(client, profile_id, session_id, "What is inertia?")
    ask(client, profile_id, session_id, "What is mass?", accept="application/json")
    stop(client)

    with (tmp_path / TURNS_FILE).open(encoding="utf-8-sig", newline="") as file:
        assert next(csv.reader(file)) == list(COLUMNS)
    first, second = csv_rows(tmp_path)
    assert (first["status"], second["status"]) == ("completed", "completed")
    assert first["session_id"] == second["session_id"] == session_id
    assert int(first["ttft_ms"]) <= int(first["total_ms"])
    assert first["idle_s"] == "" and second["idle_s"] != ""
    assert first["prefill_ms"] == ""  # the fake engine reports no timings: empty, not 0
    assert len(first["profile_hash"]) == 12 and first["app_version"]


def test_a_failed_turn_is_a_row_too(run: Run, tmp_path: Path) -> None:
    client = run(reply="One two three")
    client.app.state.services.chat_model.fail_after_words = 1  # type: ignore[attr-defined]
    ask(client, *chat(client), "What is inertia?")
    stop(client)

    [row] = csv_rows(tmp_path)
    assert (row["status"], row["last_stage"], row["error_code"]) == (
        "failed",
        "streaming",
        "LLM_TIMEOUT",
    )


def test_a_csv_with_another_header_is_set_aside_not_appended_to(run: Run, tmp_path: Path) -> None:
    (tmp_path / TURNS_FILE).write_text("ts_utc,turn_id,ttft_ms\n2026-09-01,abc,4000\n")
    client = run()
    ask(client, *chat(client), "What is inertia?")
    stop(client)

    [old] = tmp_path.glob("turns-backend-old-*.csv")
    assert old.read_text().startswith("ts_utc,turn_id,ttft_ms\n")
    assert len(csv_rows(tmp_path)) == 1


def test_a_csv_that_cannot_be_read_is_set_aside_too(run: Run, tmp_path: Path) -> None:
    """As when someone saved it from Excel as UTF-16."""
    (tmp_path / TURNS_FILE).write_text("ts_utc,turn_id\n2026-09-01,abc\n", encoding="utf-16")
    client = run()
    ask(client, *chat(client), "What is inertia?")
    stop(client)

    [old] = tmp_path.glob("turns-backend-old-*.csv")
    assert old.read_text(encoding="utf-16").startswith("ts_utc,turn_id\n")
    assert len(csv_rows(tmp_path)) == 1


def test_a_csv_from_an_earlier_month_is_set_aside_under_its_month(run: Run, tmp_path: Path) -> None:
    client = run()
    profile_id, session_id = chat(client)
    ask(client, profile_id, session_id, "What is inertia?")
    stop(client)
    september = time.mktime((2026, 9, 15, 12, 0, 0, 0, 0, -1))
    os.utime(tmp_path / TURNS_FILE, (september, september))

    client = run()
    ask(client, *chat(client), "What is mass?")
    stop(client)

    assert len(csv_rows(tmp_path)) == 1
    with (tmp_path / "turns-backend-2026-09.csv").open(encoding="utf-8-sig") as file:
        assert len(list(csv.DictReader(file))) == 1


def test_a_packaged_build_writes_no_student_text_anywhere(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sentinel test (15 §8): with prompt capture asked for, too."""
    monkeypatch.setenv("PACKAGED", "1")
    client = run(reply="The answer is MARKER-IN-THE-ANSWER, said slowly.", level="DEBUG")
    ask(client, *chat(client), "Why does MARKER-IN-THE-QUESTION happen?")
    stop(client)

    written = {path.name: path.read_text(encoding="utf-8") for path in tmp_path.iterdir()}
    assert {"backend.log", TURNS_FILE} <= set(written)
    assert "prompts.jsonl" not in written
    for name, text in written.items():
        assert "MARKER-IN-THE-QUESTION" not in text, name
        assert "MARKER-IN-THE-ANSWER" not in text, name


def test_a_development_build_captures_the_exact_prompt_and_answer(run: Run, tmp_path: Path) -> None:
    client = run()
    ask(client, *chat(client), "What is inertia?")
    stop(client)

    [line] = (tmp_path / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
    prompt = json.loads(line)
    # The question as asked, then (on a chapter the curriculum covers) the concept's reviewed
    # correction, said again where a small model follows best.
    last = prompt["messages"][-1]
    assert last["role"] == "user" and last["content"].startswith("What is inertia?")
    assert prompt["answer"] == REPLY


def test_a_request_id_from_the_client_is_kept_and_any_other_is_replaced(run: Run) -> None:
    client = run(file=False)

    kept = client.get("/api/v2/profiles", headers={"X-Request-ID": "ui-0123456789"})
    replaced = client.get("/api/v2/profiles", headers={"X-Request-ID": "no spaces allowed"})

    assert kept.headers["x-request-id"] == "ui-0123456789"
    assert replaced.headers["x-request-id"] != "no spaces allowed"


def test_a_problem_names_the_request_it_came_from(run: Run) -> None:
    client = run(file=False)

    response = ask(client, new_profile(client), "0" * 32, "What is inertia?")

    assert response.status_code == 404
    assert response.json()["request_id"] == response.headers["x-request-id"]


def test_a_bug_is_a_500_that_names_its_request_and_is_logged_with_it(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: SampleKnowledgeBase, query: RetrievalQuery) -> RetrievalResult:
        raise RuntimeError("a bug in retrieval")

    monkeypatch.setattr(SampleKnowledgeBase, "retrieve", broken)
    client = run()
    response = ask(client, *chat(client), "What is inertia?", accept="application/json")
    stop(client)

    assert response.status_code == 500
    request_id = response.headers["x-request-id"]
    assert response.json()["request_id"] == request_id
    lines = [line for line in log_lines(tmp_path) if line.get("request_id") == request_id]
    failed = [line for line in lines if line.get("event") == "turn.completed"]
    assert failed[0]["error_code"] == "INTERNAL"
    assert any(line.get("event") == "http.request" and line["status"] == 500 for line in lines)


async def call(app: ASGIApp) -> None:
    """Sends one GET through RequestId to `app`, the way the server would."""

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        pass

    scope = {"type": "http", "method": "GET", "path": "/answer", "headers": []}
    await RequestId(app)(scope, receive, send)


def request_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == "http.request"]


async def test_a_stream_that_fails_once_started_is_logged_with_the_status_it_sent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="ai_tutor")

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"data: x\n\n", "more_body": True})
        raise RuntimeError("a bug mid-stream")

    with pytest.raises(RuntimeError):
        await call(app)

    [line] = request_lines(caplog)
    assert (line.levelno, line.__dict__["fields"]["status"]) == (logging.ERROR, 200)


async def test_a_cancelled_request_is_logged_and_lets_its_id_go(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="ai_tutor")

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await call(app)

    [line] = request_lines(caplog)
    assert line.levelno == logging.WARNING
    assert logs.request_id.get() is None


def test_a_logging_setting_that_cannot_work_stops_startup() -> None:
    profile = Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": REPLY},
            "knowledge_base": {"provider": "sample"},
            "logging": {"level": "LOUD"},
        },
    )

    with pytest.raises(ProfileError, match="^logging.level"):
        create_app(profile)
