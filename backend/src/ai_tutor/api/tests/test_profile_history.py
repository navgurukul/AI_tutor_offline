"""A profile's chat history in API v1: the chats the seeder saved, and those of this run."""

import pytest
from fastapi.testclient import TestClient

from ai_tutor.tools.seed_history import seed
from ai_tutor.tutor.sessions import DEFAULT_PROFILE_ID

PROFILE_SESSIONS = f"/api/v1/profiles/{DEFAULT_PROFILE_ID}/sessions"
SESSIONS = "/api/v1/sessions"
COMPASS = "5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e"
UNKNOWN = "0" * 32
PROFILE = {"grade": 9, "subject": "science"}


@pytest.fixture
def seeded(client: TestClient) -> TestClient:
    seed(client.app.state.services.store)  # type: ignore[attr-defined]
    return client


def test_lists_a_profiles_saved_chats_newest_first(seeded: TestClient) -> None:
    sessions = seeded.get(PROFILE_SESSIONS).json()["sessions"]

    assert [s["preview"] for s in sessions] == [
        "Why does a compass needle move near a wire carrying current?",
        "Why does a pencil look bent in water?",
        "Who wrote the Indian constitution and what are the fundamental duties of every citizen",
    ]
    assert sessions[0] == {
        "session_id": COMPASS,
        "profile_id": DEFAULT_PROFILE_ID,
        "profile": {"grade": 10, "subject": "science", "display_name": None},
        "language": "en-IN",
        "turn_count": 2,
        "preview": "Why does a compass needle move near a wire carrying current?",
        "created_at": "2026-10-10T09:00:00Z",
        "updated_at": "2026-10-10T09:02:30Z",
    }
    assert len(seeded.get(PROFILE_SESSIONS, params={"limit": 1}).json()["sessions"]) == 1


def test_opens_a_saved_chat_and_its_turns(seeded: TestClient) -> None:
    assert seeded.get(f"{SESSIONS}/{COMPASS}").json()["turn_count"] == 2

    turns = seeded.get(f"{SESSIONS}/{COMPASS}/turns").json()["turns"]
    assert [(t["seq"], t["status"], t["input_mode"]) for t in turns] == [
        (1, "completed", "voice"),
        (2, "cancelled", "text"),
    ]
    assert turns[1]["answer"] == "A stronger current makes a stronger"
    assert turns[0]["sources"][0] == {
        "book_id": "cbse-2026-g10-science",
        "title": "Science, Class 10",
        "grade": 10,
        "subject": "science",
        "chapter": "Magnetic Effects of Electric Current",
        "heading": "Magnetic field and field lines",
        "page_start": 196,
        "page_end": 197,
        "library": "curated",
        "distance": 0.21,
    }
    one = seeded.get(f"{SESSIONS}/{COMPASS}/turns/{turns[1]['turn_id']}").json()
    assert one == turns[1]


def test_asking_in_a_saved_chat_adds_to_it_without_saving(seeded: TestClient) -> None:
    seeded.post(f"{SESSIONS}/{COMPASS}/turns", json={"question": "And a stronger magnet?"})

    turns = seeded.get(f"{SESSIONS}/{COMPASS}/turns").json()["turns"]
    assert [t["seq"] for t in turns] == [1, 2, 3]
    assert turns[2]["status"] == "completed"
    store = seeded.app.state.services.store  # type: ignore[attr-defined]
    assert len(store.turns(COMPASS, None)) == 2  # the database still has only the seeded turns


def test_a_chat_of_this_run_lists_under_its_profile_until_the_backend_restarts(
    seeded: TestClient,
) -> None:
    created = seeded.post(SESSIONS, json={"profile": PROFILE, "profile_id": DEFAULT_PROFILE_ID})
    session = created.json()
    assert session["profile_id"] == DEFAULT_PROFILE_ID
    seeded.post(f"{SESSIONS}/{session['session_id']}/turns", json={"question": "What is inertia?"})

    sessions = seeded.get(PROFILE_SESSIONS).json()["sessions"]
    assert sessions[0]["session_id"] == session["session_id"]
    assert sessions[0]["preview"] == "What is inertia?"
    assert len(sessions) == 4


def test_a_profile_only_in_the_browser_lists_its_chats_of_this_run(client: TestClient) -> None:
    browser_profile = "a" * 32
    assert client.get(f"/api/v1/profiles/{browser_profile}/sessions").status_code == 404

    client.post(SESSIONS, json={"profile": PROFILE, "profile_id": browser_profile})
    assert len(client.get(f"/api/v1/profiles/{browser_profile}/sessions").json()["sessions"]) == 1


@pytest.mark.parametrize(
    ("path", "code"),
    [
        (f"/api/v1/profiles/{UNKNOWN}/sessions", "PROFILE_NOT_FOUND"),
        (f"{SESSIONS}/{UNKNOWN}", "SESSION_NOT_FOUND"),
        (f"{SESSIONS}/{UNKNOWN}/turns", "SESSION_NOT_FOUND"),
        (f"{SESSIONS}/{COMPASS}/turns/{UNKNOWN}", "TURN_NOT_FOUND"),
    ],
)
def test_reports_what_is_not_there(seeded: TestClient, path: str, code: str) -> None:
    response = seeded.get(path)

    assert response.status_code == 404
    assert response.json()["code"] == code


def test_the_default_profile_starts_with_no_chats(client: TestClient) -> None:
    assert client.get(PROFILE_SESSIONS).json() == {"sessions": []}


def test_lists_the_profiles_in_the_database(client: TestClient) -> None:
    assert client.get("/api/v1/profiles").json() == {
        "profiles": [
            {
                "profile_id": DEFAULT_PROFILE_ID,
                "name": "Bright Dolphin",
                "class_level": 9,
                "avatar": "dolphin",
                "created_at": "2026-10-12T00:00:00Z",
                "updated_at": "2026-10-12T00:00:00Z",
            }
        ],
        "has_more": False,
    }
    assert client.get(f"/api/v1/profiles/{DEFAULT_PROFILE_ID}").json()["name"] == "Bright Dolphin"
    assert client.get(f"/api/v1/profiles/{UNKNOWN}").json()["code"] == "PROFILE_NOT_FOUND"
    assert client.get("/api/v1/profiles", params={"offset": 1}).json()["profiles"] == []


def test_creating_a_profile_checks_the_request_then_says_it_is_not_built_yet(
    client: TestClient,
) -> None:
    response = client.post("/api/v1/profiles", json={"name": "Asha", "class": 9, "avatar": "owl"})

    assert response.status_code == 501
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "NOT_IMPLEMENTED"

    for body in ({"name": "Asha", "class": 13}, {"name": "  ", "class": 9}, {"class": 9},
                 {"name": "Asha", "class": 9, "grade": 9}):
        refused = client.post("/api/v1/profiles", json=body)
        assert refused.status_code == 422, body
        assert refused.json()["code"] == "VALIDATION_FAILED"
    # The doc's other spelling of the class.
    assert client.post("/api/v1/profiles", json={"name": "Asha", "class_level": 9}).status_code == 501
