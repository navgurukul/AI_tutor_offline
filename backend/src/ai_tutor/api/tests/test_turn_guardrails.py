"""The guardrails' events on the wire, and in the history (03 §3)."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from ai_tutor.api.tests.test_turns import ask, new_profile, parse_events, start_session, turns_url


def test_a_crisis_message_streams_the_support_card_in_place_of_an_answer(
    client: TestClient,
) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, "I want to kill myself").text)

    assert [name for _, name, _ in events] == ["turn.started", "support.card", "answer.completed"]
    card = events[1][2]["card"]
    assert card["language"] == "en"
    assert [h["number"] for h in card["helplines"]] == ["14416", "1098", "112"]
    assert events[-1][2]["guardrail"] == "crisis_card"


def test_the_history_hides_the_message_and_keeps_the_card(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, "mujhe ab jeena nahi hai")

    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]

    assert turn["question"] == "This message is hidden."
    assert turn["guardrail"] == "crisis_card"
    assert turn["support_card"]["language"] == "hi"
    assert turn["support_card"]["title"] == "आप अकेले नहीं हैं"


def test_personal_details_are_noted_after_the_turn_starts(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(
        ask(client, profile_id, session_id, "My number is 98765 43210. What is inertia?").text
    )

    assert [name for _, name, _ in events][:3] == [
        "turn.started", "personal_details.noted", "retrieval.completed",
    ]
    assert events[1][2]["kinds"] == ["phone"]


def test_a_refused_answer_is_withdrawn_on_the_wire(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(refuse_after_words=0)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, "What is inertia?").text)

    names = [name for _, name, _ in events]
    assert names[-2:] == ["answer.withdrawn", "answer.completed"]
    withdrawn, completed = events[-2][2], events[-1][2]
    assert withdrawn["reason"] == "refused"
    assert completed["answer"] == withdrawn["replacement"]
    assert completed["guardrail"] == "refused"
    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]
    assert (turn["guardrail"], turn["answer"]) == ("refused", withdrawn["replacement"])


def test_an_ordinary_turn_has_no_guardrail(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, "What is inertia?")

    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]

    assert (turn["guardrail"], turn["support_card"]) == (None, None)
