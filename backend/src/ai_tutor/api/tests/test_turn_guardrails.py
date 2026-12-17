"""The guardrails' events on the wire, and in the history (03 §3)."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from ai_tutor.api.deps import get_practice, get_suggestions
from ai_tutor.api.tests.test_turns import ask, new_profile, parse_events, start_session, turns_url
from ai_tutor.guardrails import SUPPORT_MARKER
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor.practice import PracticeService
from ai_tutor.tutor.suggestions import SuggestionService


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


KIND = "I'm sorry you feel this way. Please talk to a parent or a teacher you trust today."
# The fake model writes the marker whatever it is asked. The question must find a page in the
# sample library, or no model is asked at all.
QUESTION = "What is inertia?"


def test_the_models_marker_streams_the_card_before_the_reply(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(reply=f"{SUPPORT_MARKER}\n{KIND}")
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, QUESTION).text)

    names = [name for _, name, _ in events]
    assert names[-1] == "answer.completed"
    assert names.index("support.card") < names.index("answer.delta")
    streamed = "".join(data["text"] for _, name, data in events if name == "answer.delta")
    assert streamed == KIND  # the marker is never sent
    card = events[names.index("support.card")][2]
    completed = events[-1][2]
    assert card["after_answer"] is True
    assert [h["number"] for h in card["card"]["helplines"]] == ["14416", "1098", "112"]
    assert (completed["answer"], completed["guardrail"]) == (KIND, "distress_card")


def test_the_history_keeps_the_answer_and_the_card_under_it(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(reply=f"{SUPPORT_MARKER}\n{KIND}")
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, QUESTION)

    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]

    assert turn["question"] == QUESTION
    assert (turn["answer"], turn["guardrail"]) == (KIND, "distress_card")
    assert turn["support_card"]["language"] == "en"


class AlwaysSuggests:
    """Questions to ask next for any turn the route lets through (the fakes are offline)."""

    async def suggest(self, *args: object) -> tuple[str, ...]:
        return ("What is friction?",)


def next_questions(client: TestClient, profile_id: str, session_id: str, question: str) -> list:
    client.app.dependency_overrides[get_suggestions] = AlwaysSuggests  # type: ignore[attr-defined]
    turn = ask(client, profile_id, session_id, question, accept="application/json").json()
    url = f"{turns_url(profile_id, session_id)}/{turn['turn_id']}/next"
    return client.post(url).json()["questions"]


def test_no_next_questions_or_pages_under_the_support_card(
    client_with: Callable[..., TestClient],
) -> None:
    client = client_with(reply=f"{SUPPORT_MARKER}\n{KIND}")
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    assert next_questions(client, profile_id, session_id, QUESTION) == []
    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]
    assert (turn["guardrail"], turn["sources"]) == ("distress_card", [])


def test_no_next_questions_after_a_weak_crisis_match(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    assert next_questions(client, profile_id, session_id, QUESTION) == ["What is friction?"]
    # Found a page in the sample library, so only the crisis list stops them.
    assert next_questions(client, profile_id, session_id, f"{QUESTION} I feel low") == []


def test_the_crisis_card_on_the_wire_is_in_place_of_the_answer(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, "I want to kill myself").text)

    assert events[1][2]["after_answer"] is False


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


def test_dropped_contact_never_reaches_word_stream(client_with: Callable[..., TestClient]) -> None:
    client = client_with(
        reply="Inertia resists change. Call 98765 43210 for help. Mass measures it."
    )
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    events = parse_events(ask(client, profile_id, session_id, QUESTION).text)
    chunks = [data["text"] for _, name, data in events if name == "answer.delta"]
    assert len(chunks) > 2
    assert "".join(chunks) == events[-1][2]["answer"] == (
        "Inertia resists change. Mass measures it."
    )


def test_an_ordinary_turn_has_no_guardrail(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, "What is inertia?")

    [turn] = client.get(turns_url(profile_id, session_id)).json()["turns"]

    assert (turn["guardrail"], turn["support_card"]) == (None, None)


class Online(FakeChatModel):
    """The online model of Ask next and the practice answer key: records what it reads."""

    def __init__(self) -> None:
        super().__init__("{}")

    async def online_model(self) -> FakeChatModel:
        return self


def test_a_name_given_earlier_in_the_chat_never_reaches_deepseek_after_the_answer(
    client: TestClient,
) -> None:
    """Ask next and the practice answer key read the turn's question and answer. An answer the
    laptop's model wrote can call the student by a name they gave in an earlier message, which
    is replaced (L1), as in the answer's own prompt."""
    online = Online()
    services = client.app.state.services  # type: ignore[attr-defined]
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_suggestions] = lambda: SuggestionService(online, services.turns.knowledge)
    overrides[get_practice] = lambda: PracticeService(online)  # a new answer key each time
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)
    ask(client, profile_id, session_id, "My name is Amit")
    turn = ask(client, profile_id, session_id, QUESTION, accept="application/json").json()
    practice = "Which has more inertia, a cat or an elephant?"
    past = services.sessions.turn(profile_id, session_id, turn["turn_id"])
    past.answer = f"Good question, Amit! {past.answer}\n\nPractice question: {practice}"
    services.sessions.finish_turn(past)
    url = f"{turns_url(profile_id, session_id)}/{turn['turn_id']}"

    client.post(f"{url}/next")
    client.post(f"{url}/practice", json={"question": practice})
    client.post(f"{url}/practice", json={"question": practice, "answer": "the elephant"})
    client.post(f"{url}/practice/hint", json={"question": practice})

    sent = [request.messages[1].content for request in online.requests]
    assert len(sent) == 7  # Ask next, then each practice call's key, written and solved
    assert all("Amit" not in text and "[name]" in text for text in sent)


def test_provisional_events_are_opt_in_and_verified_deltas_stay_complete(
    client_with: Callable[..., TestClient],
) -> None:
    reply = (
        "Inertia is the tendency of an object to keep doing what it is already doing "
        "until a force acts on it."
    )
    client = client_with(reply=reply)
    profile_id = new_profile(client)
    session_id = start_session(client, profile_id)

    response = client.post(
        turns_url(profile_id, session_id),
        json={"question": QUESTION},
        headers={"Accept": "text/event-stream", "X-AI-Tutor-Provisional": "1"},
    )
    events = parse_events(response.text)

    previews = [data["text"] for _, name, data in events if name == "answer.provisional"]
    assert previews and all(reply.startswith(text.rstrip()) for text in previews)
    assert "".join(data["text"] for _, name, data in events if name == "answer.delta") == reply
    old_events = parse_events(ask(client, profile_id, session_id, QUESTION).text)
    assert not any(name.startswith("answer.provisional") for _, name, _ in old_events)
