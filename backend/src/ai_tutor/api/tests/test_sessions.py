from fastapi.testclient import TestClient

SESSIONS = "/api/v1/sessions"
PROFILE = {"grade": 9, "subject": "science", "display_name": None}


def test_a_created_session_can_be_read_back(client: TestClient) -> None:
    created = client.post(SESSIONS, json={"profile": PROFILE})

    assert created.status_code == 201
    session = created.json()
    assert session["profile"] == PROFILE
    assert session["turn_count"] == 0
    assert session["created_at"].endswith("Z")
    assert created.headers["location"] == f"{SESSIONS}/{session['session_id']}"
    assert client.get(created.headers["location"]).json() == session


def test_a_turn_is_counted_and_its_question_previews_the_session(client: TestClient) -> None:
    session_id = client.post(SESSIONS, json={"profile": PROFILE}).json()["session_id"]

    client.post(f"{SESSIONS}/{session_id}/turns", json={"question": "What is inertia?"})

    session = client.get(f"{SESSIONS}/{session_id}").json()
    assert (session["turn_count"], session["preview"]) == (1, "What is inertia?")


def test_an_unknown_session_is_a_404_problem(client: TestClient) -> None:
    response = client.get(f"{SESSIONS}/{'0' * 32}")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "SESSION_NOT_FOUND"


def test_a_class_outside_8_to_12_is_a_validation_problem(client: TestClient) -> None:
    response = client.post(SESSIONS, json={"profile": {"grade": 7, "subject": "science"}})

    assert response.status_code == 422
    problem = response.json()
    assert problem["code"] == "VALIDATION_FAILED"
    assert [error["field"] for error in problem["errors"]] == ["profile.grade"]
