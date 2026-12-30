import json
from collections.abc import AsyncIterator, Callable
from typing import Any, cast
from unittest.mock import Mock

import httpx2
import pytest
from fastapi.testclient import TestClient

from ai_tutor import tutor
from ai_tutor.api.routes.v2.turns import _answer_stream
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
    assert completed["model"] == "fake:scripted"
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


def test_emojis_survive_sse_completed_answer_and_stored_turn(client_with: Any) -> None:
    # The tutor drops generic greetings at the start of an answer.
    reply = "👋 Welcome to the lesson. ⚡ Today we will learn about energy. 🚀"
    client = client_with(reply=reply)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, "What is inertia?").text)
    streamed = "".join(data["text"] for _, name, data in events if name == "answer.delta")
    completed = events[-1][2]["answer"]
    stored = client.get(f"{turns_url(profile_id, session_id)}/{events[0][2]['turn_id']}").json()

    assert streamed == completed == stored["answer"] == reply


def test_validated_answer_streams_in_whitespace_preserving_word_chunks(client_with: Any) -> None:
    reply = "Inertia,  **motion**\tand force.\n\n- गति stays the same!  Next, try it."
    client = client_with(reply=reply)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, "What is inertia?").text)
    chunks = [data["text"] for _, name, data in events if name == "answer.delta"]
    stored = client.get(f"{turns_url(profile_id, session_id)}/{events[0][2]['turn_id']}").json()

    assert len(chunks) > 3
    assert all(len(chunk.split()) <= 1 for chunk in chunks)
    assert "".join(chunks) == events[-1][2]["answer"] == stored["answer"] == reply


@pytest.mark.parametrize("text", ["  alpha,\t beta.\r\n  ", "\n\t  ", ""])
async def test_delta_framing_keeps_every_character(text: str) -> None:
    async def events() -> AsyncIterator[tutor.AnswerDelta]:
        yield tutor.AnswerDelta(text)

    turns = Mock(spec=tutor.TurnService)
    turns.run.return_value = events()
    stream = _answer_stream(turns, cast(tutor.AcceptedTurn, None))
    frames = [frame async for frame in stream]
    chunks = [data["text"] for _, _, data in parse_events(b"".join(frames).decode())]

    assert "".join(chunks) == text


async def test_closing_mid_delta_closes_turn_stream() -> None:
    closed = False

    async def events() -> AsyncIterator[tutor.AnswerDelta]:
        nonlocal closed
        try:
            yield tutor.AnswerDelta("First second third.")
        finally:
            closed = True

    turns = Mock(spec=tutor.TurnService)
    turns.run.return_value = events()
    stream = _answer_stream(turns, cast(tutor.AcceptedTurn, None))

    first = await anext(stream)
    assert parse_events(first.decode())[0][2]["text"] == "First"
    await stream.aclose()
    assert closed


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

    assert [name for _, name, _ in events][-2:] == ["answer.delta", "error"]
    shown = "".join(data["text"] for _, name, data in events if name == "answer.delta")
    assert shown == "Inertia is"  # the words before the failure, then the error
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



PRACTICE_REPLY = (
    "Inertia is the tendency of an object to keep doing what it is doing.\n\n"
    "Practice question: Which has more inertia, a cat or an elephant?"
)


def test_offline_a_practice_answer_is_stored_and_gets_no_verdict(
    client_with: Callable[..., TestClient],
) -> None:
    # The question was asked online; the key cannot be made, as when the laptop went offline.
    client = client_with(reply=PRACTICE_REPLY, answers_online=True)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    turn = ask(
        # Names no curriculum concept: the tutor's own practice question, not a reviewed one.
        client, profile_id, session_id, "What did Newton say about objects at rest?",
        accept="application/json",
    )
    url = f"{turns_url(profile_id, session_id)}/{turn.json()['turn_id']}/practice"
    question = "Which has more inertia, a cat or an elephant?"

    prepared = client.post(url, json={"question": question})
    answered = client.post(url, json={"question": question, "answer": "elephant"})
    not_asked = client.post(url, json={"question": "Something never asked?", "answer": "x"})

    nothing = {"right": False, "answer": None, "attempt_id": None}
    assert prepared.json() == nothing
    assert not_asked.json() == nothing
    body = answered.json()
    assert (body["right"], body["answer"]) == (False, None)  # the tutor explains instead
    checked = client.post(
        f"{PROFILES}/{profile_id}/practice/{body['attempt_id']}/self-check", json={"got_it": True}
    )
    assert checked.status_code == 204
    unknown = client.post(f"{PROFILES}/{profile_id}/practice/{ID}/self-check", json={"got_it": True})
    assert unknown.status_code == 404

def test_a_practice_answer_to_an_unknown_turn_is_not_found(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    response = client.post(
        f"{turns_url(profile_id, session_id)}/{ID}/practice", json={"question": "Q?", "answer": "a"}
    )

    assert response.status_code == 404


def test_a_question_can_keep_the_pages_of_the_one_it_follows(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    first = ask(client, profile_id, session_id, "What is inertia?", accept="application/json")

    kept = ask(
        client, profile_id, session_id, "Give me an example of this from kabaddi.",
        accept="application/json", keep_pages=True,
    )

    assert kept.status_code == 200
    assert kept.json()["sources"] == first.json()["sources"]


def test_practice_hints_and_history(client_with: Callable[..., TestClient]) -> None:
    client = client_with(reply=PRACTICE_REPLY, answers_online=True)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    turn = ask(
        # Names no curriculum concept: the tutor's own practice question, not a reviewed one.
        client, profile_id, session_id, "What did Newton say about objects at rest?",
        accept="application/json",
    )
    url = f"{turns_url(profile_id, session_id)}/{turn.json()['turn_id']}/practice"
    question = "Which has more inertia, a cat or an elephant?"

    hint = client.post(f"{url}/hint", json={"question": question}).json()
    attempt = client.post(url, json={"question": question, "answer": "elephant"}).json()
    client.post(
        f"{PROFILES}/{profile_id}/practice/{attempt['attempt_id']}/self-check",
        json={"got_it": True},
    )
    history = client.get(f"{PROFILES}/{profile_id}/practice").json()

    assert set(hint) == {"hint", "source"}  # a book sentence, or none: never made up
    assert history["summary"] == {"answered": 1, "right": 0, "had_it": 1, "to_revise": 0}
    [item] = history["attempts"]
    assert (item["question"], item["reply"], item["self_check"]) == (question, "elephant", "got_it")


def test_offline_nothing_is_learned_from_a_question(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    turn = ask(client, profile_id, session_id, "I love football. What is a force?",
               accept="application/json").json()

    learned = client.post(
        f"{turns_url(profile_id, session_id)}/{turn['turn_id']}/learn"
    )

    assert learned.status_code == 200
    assert learned.json()["learned"] == []
    assert learned.json()["profile"]["profile_id"] == profile_id
    missing = client.post(f"{turns_url(profile_id, session_id)}/{ID}/learn")
    assert missing.status_code == 404


def test_offline_there_are_no_next_questions(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    turn = ask(client, profile_id, session_id, "What is inertia?", accept="application/json")

    url = f"{turns_url(profile_id, session_id)}/{turn.json()['turn_id']}/next"
    response = client.post(url)

    assert response.status_code == 200
    assert response.json() == {"questions": []}  # the laptop's model never writes them
    missing = client.post(f"{turns_url(profile_id, session_id)}/{ID}/next")
    assert missing.status_code == 404


def test_a_turn_shows_only_the_pages_its_answer_cites(client: TestClient) -> None:
    """Online, DeepSeek names the excerpts it used (PastTurn.cited); the turn keeps every page
    it read for a follow-up, and shows and builds questions to ask next from the cited ones."""
    from ai_tutor.api.deps import get_suggestions
    from ai_tutor.api.tests.test_turn_guardrails import AlwaysSuggests

    client.app.dependency_overrides[get_suggestions] = AlwaysSuggests  # type: ignore[attr-defined]
    sessions = client.app.state.services.sessions  # type: ignore[attr-defined]
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    turn = ask(client, profile_id, session_id, "What is inertia?", accept="application/json")
    turn_id = turn.json()["turn_id"]
    url = f"{turns_url(profile_id, session_id)}/{turn_id}"
    read = sessions.turn(profile_id, session_id, turn_id)
    assert read.sources and read.cited is None  # the laptop's answer cites every page it read

    first = read.sources[0]
    for cited, shown in ((), []), ((first.chunk_id,), [(first.book_id, first.page_start)]):
        read.cited = cited
        sessions.finish_turn(read)
        got = client.get(url).json()
        assert [(s["book_id"], s["page_start"]) for s in got["sources"]] == shown
        assert got["not_from_books"] is (cited == ())  # sent pages, used none
        assert client.post(f"{url}/next").json()["questions"] == (
            ["What is friction?"] if shown else []
        )
        assert sessions.turn(profile_id, session_id, turn_id).sources == read.sources

    # The online model did not say which it used: no book line, yet questions to ask next stay.
    assert not got["pages_unnamed"]
    read.cited, read.model = None, "openai_compat:deepseek-flash"
    sessions.finish_turn(read)
    got = client.get(url).json()
    assert got["pages_unnamed"] and not got["not_from_books"] and got["sources"]
    assert client.post(f"{url}/next").json()["questions"] == ["What is friction?"]


def test_answer_completed_carries_the_cited_pages_only_when_the_answer_named_them() -> None:
    from ai_tutor.api.routes.v2.turns import _on_the_wire
    from ai_tutor.llm import UsageReport
    from ai_tutor.rag import Passage
    from ai_tutor.tutor import AnswerFinished, TurnTimings

    page = Passage(
        "c1", "A force is a push or a pull.", "cbse-2024-g9-science", "Science", 9, "science",
        "Force and Laws of Motion", "Force", 101, 101, "curated", 0.2,
    )

    def wire(cited: tuple[Passage, ...] | None) -> dict[str, Any]:
        event = AnswerFinished(
            "0" * 32, "A force is a push.", "stop", UsageReport(1, 1, None, None, None),
            TurnTimings(1, None, 1, 1), "openai_compat:deepseek-flash", cited=cited,
            not_from_books=cited == (), pages_unnamed=cited is None,
        )
        name, data = _on_the_wire(event, None)  # type: ignore[arg-type]
        assert name == "answer.completed"
        return data.model_dump()

    assert wire(None)["sources"] is None  # keep retrieval.completed's
    assert wire(())["sources"] == []
    assert wire(())["not_from_books"] and not wire(None)["not_from_books"]
    assert wire(None)["pages_unnamed"] and not wire(())["pages_unnamed"]
    assert [s["heading"] for s in wire((page,))["sources"]] == ["Force"]


def test_answering_an_earlier_practice_card_explains_it_and_saves_self_check(client_with: Callable[..., TestClient]) -> None:
    client = client_with(reply=PRACTICE_REPLY, answers_online=True)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    first = ask(client, profile_id, session_id, "What did Newton say about objects at rest?", accept="application/json").json()
    second = ask(client, profile_id, session_id, "What is friction?", accept="application/json").json()
    assert second["turn_id"] != first["turn_id"]

    answered = client.post(f"{turns_url(profile_id, session_id)}/{first['turn_id']}/practice", json={"question": "Which has more inertia, a cat or an elephant?", "answer": "elephant"}).json()
    assert (answered["right"], answered["answer"]) == (False, None) and answered["attempt_id"]
    explained = client.post(
        turns_url(profile_id, session_id),
        json={"question": "My answer: elephant", "input_mode": "text", "keep_pages": True, "practice_answer": True, "practice_turn_id": first["turn_id"]},
        headers={"Accept": "application/json"},
    ).json()
    assert explained["sources"] == first["sources"] and explained["practice_turn_id"] == first["turn_id"]
    history = client.get(turns_url(profile_id, session_id)).json()["turns"]
    assert next(t for t in history if t["turn_id"] == explained["turn_id"])["practice_turn_id"] == first["turn_id"]
    assert client.post(f"{PROFILES}/{profile_id}/practice/{answered['attempt_id']}/self-check", json={"got_it": True}).status_code == 204


def test_make_it_simpler_on_an_earlier_turn_uses_its_sources(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    first = ask(client, profile_id, session_id, "What is inertia?", accept="application/json").json()
    second = ask(client, profile_id, session_id, "What is friction?", accept="application/json").json()
    assert second["turn_id"] != first["turn_id"]

    simpler = client.post(
        turns_url(profile_id, session_id),
        json={
            "question": "Can you explain this simpler?",
            "input_mode": "text",
            "keep_pages": True,
            "simplify_turn_id": first["turn_id"],
        },
        headers={"Accept": "application/json"},
    )
    assert simpler.status_code == 200
    assert simpler.json()["sources"] == first["sources"]
