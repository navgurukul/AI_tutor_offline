import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from ai_tutor.rag import RetrievalQuery, RetrievalResult
from ai_tutor.rag.providers.sample.knowledge_base import SampleKnowledgeBase

ID = "5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e"


def start_session(client: TestClient) -> str:
    response = client.post("/api/v1/sessions", json={"profile": {"grade": 9, "subject": "science"}})
    assert response.status_code == 201
    session_id: str = response.json()["session_id"]
    return session_id


def ask(client: TestClient, session_id: str, question: str, accept: str = "") -> httpx2.Response:
    headers = {"Accept": accept} if accept else {}
    return client.post(
        f"/api/v1/sessions/{session_id}/turns", json={"question": question}, headers=headers
    )


def parse_events(body: str) -> list[tuple[int, str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return events


def test_the_answer_streams_as_server_sent_events(client: TestClient, reply: str) -> None:
    response = ask(client, start_session(client), "What is inertia?")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_events(response.text)
    names = [name for _, name, _ in events]
    assert [event_id for event_id, _, _ in events] == list(range(1, len(events) + 1))
    assert names[:2] == ["turn.started", "retrieval.completed"]
    assert set(names[2:-1]) == {"answer.delta"}
    assert names[-1] == "answer.completed"

    started, retrieval, completed = events[0][2], events[1][2], events[-1][2]
    assert started["model"] == "fake:scripted"
    assert all(source["book_id"] == "cbse-2026-g9-science" for source in retrieval["sources"])
    streamed = "".join(data["text"] for _, name, data in events if name == "answer.delta")
    assert streamed == completed["answer"] == reply
    assert completed["turn_id"] == started["turn_id"]
    assert set(completed["timings"]) == {"retrieval_ms", "prefill_ms", "ttft_ms", "total_ms"}


def test_accept_json_returns_the_finished_turn(client: TestClient, reply: str) -> None:
    session_id = start_session(client)

    response = ask(client, session_id, "What is inertia?", accept="application/json")

    assert response.status_code == 200
    turn = response.json()
    assert (turn["session_id"], turn["seq"], turn["status"]) == (session_id, 1, "completed")
    assert (turn["question"], turn["answer"], turn["model"]) == (
        "What is inertia?",
        reply,
        "fake:scripted",
    )


def test_no_turn_is_marked_as_a_follow_up(client: TestClient) -> None:
    """The field stays in the contract while follow-up handling is redesigned."""
    session_id = start_session(client)
    ask(client, session_id, "What is inertia?")

    events = parse_events(ask(client, session_id, "How is it related to mass?").text)

    assert events[1][1] == "retrieval.completed"
    assert events[1][2]["follow_up"] is False


def test_an_unknown_session_is_a_404_problem_before_anything_streams(client: TestClient) -> None:
    response = ask(client, ID, "What is inertia?")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "SESSION_NOT_FOUND"


def test_a_model_that_is_down_is_a_503_problem_before_anything_streams(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(available=False)

    response = ask(client, start_session(client), "What is inertia?")

    assert response.status_code == 503
    problem = response.json()
    assert problem["code"] == "LLM_UNAVAILABLE"
    assert problem["detail"] and problem["hint"]


def test_a_failure_mid_answer_ends_the_stream_with_an_error_event(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(fail_after_words=2)

    events = parse_events(ask(client, start_session(client), "What is inertia?").text)

    assert [name for _, name, _ in events][-3:] == ["answer.delta", "answer.delta", "error"]
    assert events[-1][2]["code"] == "LLM_TIMEOUT"


def test_a_bug_mid_turn_is_a_500_problem_not_plain_text(
    client_with: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: SampleKnowledgeBase, query: RetrievalQuery) -> RetrievalResult:
        raise RuntimeError("a bug in retrieval")

    monkeypatch.setattr(SampleKnowledgeBase, "retrieve", broken)
    client = client_with(raise_server_exceptions=False)

    response = ask(client, start_session(client), "What is inertia?", accept="application/json")

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "INTERNAL"


def test_the_turn_list_holds_this_sessions_turns_oldest_first(
    client: TestClient, reply: str
) -> None:
    session_id, other = start_session(client), start_session(client)
    streamed = parse_events(ask(client, session_id, "What is inertia?").text)
    client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json={"question": "What is mass?", "input_mode": "voice"},
        headers={"Accept": "application/json"},
    )
    ask(client, other, "What is an atom?")

    turns = client.get(f"/api/v1/sessions/{session_id}/turns").json()["turns"]

    assert [(t["seq"], t["question"], t["input_mode"]) for t in turns] == [
        (1, "What is inertia?", "text"),
        (2, "What is mass?", "voice"),
    ]
    first = turns[0]
    assert first["turn_id"] == streamed[0][2]["turn_id"]
    assert (first["session_id"], first["status"], first["answer"]) == (
        session_id,
        "completed",
        reply,
    )
    assert first["model"] == "fake:scripted"
    assert first["sources"] == streamed[1][2]["sources"]
    assert first["timings"] == streamed[-1][2]["timings"]
    assert first["usage"] == streamed[-1][2]["usage"]
    assert first["completed_at"] is not None
    limited = client.get(f"/api/v1/sessions/{session_id}/turns", params={"limit": 1})
    assert limited.json()["turns"] == turns[:1]
    other_turns = client.get(f"/api/v1/sessions/{other}/turns").json()["turns"]
    assert [t["question"] for t in other_turns] == ["What is an atom?"]


def test_one_turn_can_be_read_back(client: TestClient) -> None:
    session_id = start_session(client)
    turn = ask(client, session_id, "What is inertia?", accept="application/json").json()

    response = client.get(f"/api/v1/sessions/{session_id}/turns/{turn['turn_id']}")

    assert response.status_code == 200
    stored = response.json()
    assert {key: stored[key] for key in ("turn_id", "seq", "question", "answer", "status")} == {
        key: turn[key] for key in ("turn_id", "seq", "question", "answer", "status")
    }


def test_an_unknown_turn_is_a_404_problem(client: TestClient) -> None:
    session_id, other = start_session(client), start_session(client)
    turn_id = ask(client, other, "What is inertia?", accept="application/json").json()["turn_id"]

    for path in (f"{session_id}/turns/{ID}", f"{session_id}/turns/{turn_id}"):
        response = client.get(f"/api/v1/sessions/{path}")
        assert response.status_code == 404
        assert response.json()["code"] == "TURN_NOT_FOUND"
    assert client.get(f"/api/v1/sessions/{ID}/turns").json()["code"] == "SESSION_NOT_FOUND"


def test_a_failed_turn_is_listed_as_failed_with_its_partial_answer(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(fail_after_words=2)
    session_id = start_session(client)
    ask(client, session_id, "What is inertia?")

    (turn,) = client.get(f"/api/v1/sessions/{session_id}/turns").json()["turns"]

    assert turn["status"] == "failed"
    assert turn["answer"]
    assert turn["timings"] is None


@pytest.mark.parametrize("question", ["", "   \n"])
def test_an_empty_question_is_a_validation_problem(client: TestClient, question: str) -> None:
    response = ask(client, start_session(client), question)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"
