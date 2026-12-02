"""The learn endpoint joins an existing memory job and keeps its response shape."""

import json
import time

from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.api.tests.test_turns import PROFILES, ask, new_profile, start_session, turns_url
from ai_tutor.common.profile import Profile
from ai_tutor.rag.testing import FakeKnowledgeBase
from ai_tutor.tutor.tests.test_turns import INERTIA


def agreed_profile(client: TestClient) -> str:
    """A student who said "I'm in" to the personal questions: only theirs are learned about."""
    profile_id = new_profile(client)
    agreed = client.put(
        f"{PROFILES}/{profile_id}/privacy", json={"version": "2026-11-25-draft", "choice": "agreed"}
    )
    assert agreed.status_code == 200
    return profile_id


def test_learn_joins_background_job_without_an_extra_model_request() -> None:
    profile = Profile("test", {
        "chat_model": {
            "provider": "hybrid",
            "primary": {"provider": "fake", "reply": "The tutor answers.", "delay_ms": 0},
            "fallback": {"provider": "fake", "reply": "Offline answer.", "delay_ms": 0},
        },
        "generation": {"online": {"max_tokens": 400}},
        "knowledge_base": {"provider": "sample"},
        "memory": {"enabled": True, "quiet_seconds": 1.0, "learn_wait_seconds": 3},
    })
    with TestClient(create_app(profile)) as client:
        client.app.state.services.turns._knowledge = FakeKnowledgeBase((INERTIA,))
        profile_id = agreed_profile(client)
        session_id = start_session(client, profile_id)
        response = ask(client, profile_id, session_id, "I love cricket", accept="application/json")
        assert response.status_code == 200
        turn_id = response.json()["turn_id"]
        model = client.app.state.services.chat_model._primary
        model.reply = json.dumps({"candidates": [{
            "kind": "interest",
            "key": "cricket",
            "value": "likes cricket",
            "persistence": "persistent",
            "statement_type": "explicit_self_report",
            "confidence": 0.9,
            "evidence_quote": "I love cricket",
            "domain": "sports",
        }]})
        model.delay_s = 0.01

        store = client.app.state.services.store
        deadline = time.monotonic() + 3
        while True:
            job = store.memory_job(profile_id, turn_id)
            if job is not None and job.status == "done":
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)

        learned = client.post(f"{turns_url(profile_id, session_id)}/{turn_id}/learn")
        assert learned.status_code == 200
        body = learned.json()
        assert set(body) == {"learned", "profile"}
        assert body["learned"] == [{"kind": "interest", "text": "likes cricket"}]
        assert body["profile"]["interests"] == ["likes cricket"]
        assert len(model.requests) == 2  # one chat and one extraction
        started = time.monotonic()
        again = client.post(f"{turns_url(profile_id, session_id)}/{turn_id}/learn")
        assert again.json() == body
        assert time.monotonic() - started < 0.5
        assert len(model.requests) == 2


def test_learn_timeout_keeps_the_existing_response_shape_and_job_running() -> None:
    profile = Profile("test", {
        "chat_model": {
            "provider": "hybrid",
            "primary": {"provider": "fake", "reply": "The tutor answers.", "delay_ms": 0},
            "fallback": {"provider": "fake", "reply": "Offline answer.", "delay_ms": 0},
        },
        "generation": {"online": {"max_tokens": 400}},
        "knowledge_base": {"provider": "sample"},
        "memory": {"enabled": True, "quiet_seconds": 0.3, "learn_wait_seconds": 0.05},
    })
    with TestClient(create_app(profile)) as client:
        services = client.app.state.services
        services.turns._knowledge = FakeKnowledgeBase((INERTIA,))
        profile_id = agreed_profile(client)
        session_id = start_session(client, profile_id)
        response = ask(client, profile_id, session_id, "I love cricket", accept="application/json")
        turn_id = response.json()["turn_id"]
        model = services.chat_model._primary
        model.reply = json.dumps({"candidates": [{
            "kind": "interest", "key": "cricket", "value": "likes cricket",
            "persistence": "persistent", "statement_type": "explicit_self_report",
            "confidence": 0.9, "evidence_quote": "I love cricket",
            "domain": "sports",
        }]})
        model.delay_s = 0.02
        deadline = time.monotonic() + 3
        while services.store.memory_job(profile_id, turn_id) is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)

        learned = client.post(f"{turns_url(profile_id, session_id)}/{turn_id}/learn")
        assert learned.status_code == 200
        assert set(learned.json()) == {"learned", "profile"}
        assert learned.json()["learned"] == []
        deadline = time.monotonic() + 5
        while services.store.memory_job(profile_id, turn_id).status != "done":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert services.store.profile(profile_id).interests == ("likes cricket",)
        assert len(model.requests) == 2
