import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from ai_tutor.rag import RetrievalQuery, RetrievalResult
from ai_tutor.rag.providers.sample.knowledge_base import SampleKnowledgeBase

ID = "5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e"
PROFILES = "/api/v2/profiles"


def new_profile(client: TestClient, name: str = "Asha", class_level: int = 9) -> str:
    response = client.post(PROFILES, json={"name": name, "class": class_level})
    assert response.status_code == 201
    profile_id: str = response.json()["profile_id"]
    return profile_id


def start_session(client: TestClient, profile_id: str, subject: str | None = "science") -> str:
    response = client.post(f"{PROFILES}/{profile_id}/sessions", json={"subject": subject})
    assert response.status_code == 201
    session_id: str = response.json()["session_id"]
    return session_id


def turns_url(profile_id: str, session_id: str | None = None) -> str:
    if session_id is None:
        return f"{PROFILES}/{profile_id}/turns"
    return f"{PROFILES}/{profile_id}/sessions/{session_id}/turns"


def ask(
    client: TestClient,
    profile_id: str,
    session_id: str | None,
    question: str,
    accept: str = "",
    **body: Any,
) -> httpx2.Response:
    headers = {"Accept": accept} if accept else {}
    return client.post(
        turns_url(profile_id, session_id), json={"question": question, **body}, headers=headers
    )


def parse_events(body: str) -> list[tuple[int, str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return events


def test_the_answer_streams_as_server_sent_events(client: TestClient, reply: str) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    response = ask(client, profile_id, session_id, "What is inertia?")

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
    assert (started["profile_id"], started["session_id"], started["seq"]) == (
        profile_id,
        session_id,
        1,
    )
    assert (started["subject"], started["class_level"], started["new_session"]) == (
        "science",
        9,
        False,
    )
    assert all(source["book_id"] == "cbse-2026-g9-science" for source in retrieval["sources"])
    streamed = "".join(data["text"] for _, name, data in events if name == "answer.delta")
    assert streamed == completed["answer"] == reply
    assert completed["turn_id"] == started["turn_id"]
    assert set(completed["timings"]) == {"retrieval_ms", "prefill_ms", "ttft_ms", "total_ms"}


def test_a_question_without_a_session_starts_one(client: TestClient) -> None:
    profile_id = new_profile(client)

    events = parse_events(ask(client, profile_id, None, "What is inertia?").text)

    started = events[0][2]
    assert (started["new_session"], started["seq"], started["subject"]) == (True, 1, None)
    session = client.get(f"{PROFILES}/{profile_id}/sessions/{started['session_id']}").json()
    assert (session["turn_count"], session["title"], session["subject"]) == (
        1,
        "What is inertia?",
        None,
    )
    follow_up = ask(client, profile_id, started["session_id"], "And mass?", "application/json")
    assert follow_up.json()["seq"] == 2


def test_a_new_chat_can_be_started_in_a_subject(client: TestClient) -> None:
    profile_id = new_profile(client)

    turn = ask(client, profile_id, None, "What is inertia?", "application/json", subject="science")

    assert turn.json()["subject"] == "science"
    session_id = turn.json()["session_id"]
    assert client.get(f"{PROFILES}/{profile_id}/sessions/{session_id}").json()["subject"] == (
        "science"
    )


def test_a_refused_first_question_leaves_no_empty_session(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(available=False)
    profile_id = new_profile(client)

    response = ask(client, profile_id, None, "What is inertia?")

    assert response.status_code == 503
    assert client.get(f"{PROFILES}/{profile_id}/sessions").json()["sessions"] == []


def test_accept_json_returns_the_finished_turn(client: TestClient, reply: str) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    response = ask(client, profile_id, session_id, "What is inertia?", accept="application/json")

    assert response.status_code == 200
    turn = response.json()
    assert (turn["profile_id"], turn["session_id"], turn["seq"], turn["status"]) == (
        profile_id,
        session_id,
        1,
        "completed",
    )
    assert (turn["question"], turn["answer"], turn["model"]) == (
        "What is inertia?",
        reply,
        "fake:scripted",
    )
    assert (turn["subject"], turn["class_level"], turn["finish_reason"]) == ("science", 9, "stop")
    assert turn["error_code"] is None
    assert turn["completed_at"] is not None
    stored = client.get(f"{turns_url(profile_id, session_id)}/{turn['turn_id']}").json()
    assert stored == turn


def test_a_follow_up_is_marked_as_one(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    first = parse_events(ask(client, profile_id, session_id, "What is inertia?").text)

    events = parse_events(ask(client, profile_id, session_id, "How is it related to mass?").text)

    assert first[1][2]["follow_up"] is False
    assert events[1][1] == "retrieval.completed"
    assert events[1][2]["follow_up"] is True


def test_an_unknown_profile_or_session_is_a_404_problem_before_anything_streams(
    client: TestClient,
) -> None:
    profile_id = new_profile(client)
    other = new_profile(client, "Ravi")
    others_session = start_session(client, other)

    for pid, sid, code in (
        (ID, None, "PROFILE_NOT_FOUND"),
        (ID, others_session, "PROFILE_NOT_FOUND"),
        (profile_id, ID, "SESSION_NOT_FOUND"),
        (profile_id, others_session, "SESSION_NOT_FOUND"),
    ):
        response = ask(client, pid, sid, "What is inertia?")
        assert response.status_code == 404
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["code"] == code


def test_a_model_that_is_down_is_a_503_problem_before_anything_streams(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(available=False)
    profile_id = new_profile(client)

    response = ask(client, profile_id, start_session(client, profile_id), "What is inertia?")

    assert response.status_code == 503
    problem = response.json()
    assert problem["code"] == "LLM_UNAVAILABLE"
    assert problem["detail"] and problem["hint"]


def test_a_failure_mid_answer_ends_the_stream_with_an_error_event(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(fail_after_words=2)

    events = parse_events(ask(client, new_profile(client), None, "What is inertia?").text)

    assert [name for _, name, _ in events][-3:] == ["answer.delta", "answer.delta", "error"]
    assert events[-1][2]["code"] == "LLM_TIMEOUT"


def test_a_bug_mid_turn_is_a_500_problem_not_plain_text(
    client_with: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: SampleKnowledgeBase, query: RetrievalQuery) -> RetrievalResult:
        raise RuntimeError("a bug in retrieval")

    monkeypatch.setattr(SampleKnowledgeBase, "retrieve", broken)
    client = client_with(raise_server_exceptions=False)

    response = ask(client, new_profile(client), None, "What is inertia?", "application/json")

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "INTERNAL"


def test_the_turn_list_holds_this_sessions_turns_oldest_first(
    client: TestClient, reply: str
) -> None:
    profile_id = new_profile(client)
    session_id, other = start_session(client, profile_id), start_session(client, profile_id)
    streamed = parse_events(ask(client, profile_id, session_id, "What is inertia?").text)
    ask(client, profile_id, session_id, "What is mass?", "application/json", input_mode="voice")
    ask(client, profile_id, other, "What is an atom?")

    listed = client.get(turns_url(profile_id, session_id)).json()
    turns = listed["turns"]

    assert listed["has_more"] is False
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
    limited = client.get(turns_url(profile_id, session_id), params={"limit": 1}).json()
    assert (limited["turns"], limited["has_more"]) == (turns[:1], True)
    second_page = client.get(turns_url(profile_id, session_id), params={"offset": 1}).json()
    assert second_page["turns"] == turns[1:]
    other_turns = client.get(turns_url(profile_id, other)).json()["turns"]
    assert [t["question"] for t in other_turns] == ["What is an atom?"]


def test_the_profile_history_holds_every_chats_turns_newest_first(client: TestClient) -> None:
    profile_id = new_profile(client)
    for question in ("What is inertia?", "What is an atom?"):
        ask(client, profile_id, None, question, "application/json")
    ask(client, new_profile(client, "Ravi"), None, "What is a cell?", "application/json")

    history = client.get(turns_url(profile_id)).json()

    assert [t["question"] for t in history["turns"]] == ["What is an atom?", "What is inertia?"]
    assert len({t["session_id"] for t in history["turns"]}) == 2
    assert client.get(turns_url(ID)).json()["code"] == "PROFILE_NOT_FOUND"


def test_a_question_can_name_its_own_subject_in_a_session(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id, subject=None)

    turn = ask(client, profile_id, session_id, "What is inertia?", "application/json",
               subject="science").json()

    assert turn["subject"] == "science"
    session = client.get(f"{PROFILES}/{profile_id}/sessions/{session_id}").json()
    assert session["subject"] is None


def test_an_unknown_turn_is_a_404_problem(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id, other = start_session(client, profile_id), start_session(client, profile_id)
    turn_id = ask(client, profile_id, other, "What is inertia?", "application/json").json()[
        "turn_id"
    ]

    for missing in (ID, turn_id):
        response = client.get(f"{turns_url(profile_id, session_id)}/{missing}")
        assert response.status_code == 404
        assert response.json()["code"] == "TURN_NOT_FOUND"
    assert client.get(turns_url(profile_id, ID)).json()["code"] == "SESSION_NOT_FOUND"


def test_a_failed_turn_is_listed_as_failed_with_its_partial_answer(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(fail_after_words=2)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, "What is inertia?")

    (turn,) = client.get(turns_url(profile_id, session_id)).json()["turns"]

    assert turn["status"] == "failed"
    assert turn["error_code"] == "LLM_TIMEOUT"
    assert turn["answer"]
    assert turn["timings"] is None


@pytest.mark.parametrize("question", ["", "   \n"])
def test_an_empty_question_is_a_validation_problem(client: TestClient, question: str) -> None:
    response = ask(client, new_profile(client), None, question)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"

def test_a_hindi_question_is_answered_in_hindi_and_stored_with_its_language(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(translation={"provider": "fake", "english": "What is inertia?"})
    profile_id = new_profile(client)

    response = ask(client, profile_id, None, "जड़त्व क्या है?", language="hi-IN")

    events = {name: data for _, name, data in parse_events(response.text)}
    assert events["turn.started"]["language"] == "hi-IN"
    session_id = events["turn.started"]["session_id"]
    assert events["answer.completed"]["answer"].startswith("[hi] Inertia is")
    session = client.get(f"{PROFILES}/{profile_id}/sessions/{session_id}").json()
    assert session["language"] == "hi-IN"
    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]
    assert (turn["question"], turn["language"]) == ("जड़त्व क्या है?", "hi-IN")
    assert turn["answer"].startswith("[hi] Inertia is")


def test_english_stays_the_default_language(client: TestClient, reply: str) -> None:
    profile_id = new_profile(client)

    response = ask(client, profile_id, None, "What is inertia?")

    events = {name: data for _, name, data in parse_events(response.text)}
    assert events["turn.started"]["language"] == "en-IN"
    assert events["answer.completed"]["answer"] == reply


def test_hindi_without_its_models_is_a_503_problem_before_anything_streams(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(translation={"provider": "fake", "available": False})
    profile_id = new_profile(client)

    response = ask(client, profile_id, None, "जड़त्व क्या है?", language="hi-IN")

    assert response.status_code == 503
    assert response.json()["code"] == "TRANSLATION_UNAVAILABLE"
    assert client.get(f"{PROFILES}/{profile_id}/sessions").json()["sessions"] == []


def test_a_language_the_tutor_cannot_answer_in_is_a_validation_problem(
    client: TestClient,
) -> None:
    response = ask(client, new_profile(client), None, "Quelle heure est-il ?", language="fr-FR")

    assert response.status_code == 422
