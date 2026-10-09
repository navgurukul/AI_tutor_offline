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


def create(client: TestClient, grade: int = 9, subject: str = "science") -> str:
    response = client.post(SESSIONS, json={"profile": {"grade": grade, "subject": subject}})
    assert response.status_code == 201
    session_id: str = response.json()["session_id"]
    return session_id


def test_the_list_holds_the_created_sessions_most_recently_active_first(
    client: TestClient,
) -> None:
    first, second, third = create(client), create(client, 10), create(client, 11, "physics")
    client.post(f"{SESSIONS}/{first}/turns", json={"question": "What is inertia?"})

    listed = client.get(SESSIONS).json()["sessions"]

    assert [session["session_id"] for session in listed] == [first, third, second]
    assert listed[0]["preview"] == "What is inertia?"
    assert listed[1]["profile"]["subject"] == "physics"
    assert client.get(SESSIONS, params={"limit": 2}).json()["sessions"] == listed[:2]


def test_the_list_is_empty_before_any_session_starts(client: TestClient) -> None:
    assert client.get(SESSIONS).json() == {"sessions": []}


def test_a_patch_changes_the_profile_and_keeps_the_history(client: TestClient) -> None:
    session_id = create(client)
    client.post(f"{SESSIONS}/{session_id}/turns", json={"question": "What is inertia?"})
    profile = {"grade": 10, "subject": "physics", "display_name": "Asha"}

    updated = client.patch(f"{SESSIONS}/{session_id}", json={"profile": profile})

    assert updated.status_code == 200
    session = updated.json()
    assert session["profile"] == profile
    assert (session["turn_count"], session["preview"]) == (1, "What is inertia?")
    assert client.get(f"{SESSIONS}/{session_id}").json() == session
    assert client.get(SESSIONS).json()["sessions"] == [session]
    assert len(client.get(f"{SESSIONS}/{session_id}/turns").json()["turns"]) == 1


def test_a_patch_to_an_unknown_session_is_a_404_problem(client: TestClient) -> None:
    response = client.patch(f"{SESSIONS}/{'0' * 32}", json={"profile": PROFILE})

    assert response.status_code == 404
    assert response.json()["code"] == "SESSION_NOT_FOUND"


def test_a_deleted_session_is_gone_and_the_others_stay(client: TestClient) -> None:
    kept, deleted = create(client), create(client)

    assert client.delete(f"{SESSIONS}/{deleted}").status_code == 204

    assert client.get(f"{SESSIONS}/{deleted}").status_code == 404
    assert client.get(f"{SESSIONS}/{deleted}/turns").status_code == 404
    assert [s["session_id"] for s in client.get(SESSIONS).json()["sessions"]] == [kept]
    assert client.delete(f"{SESSIONS}/{deleted}").json()["code"] == "SESSION_NOT_FOUND"


def test_clearing_the_history_deletes_every_session(client: TestClient) -> None:
    session_id = create(client)
    create(client)

    assert client.delete(SESSIONS).status_code == 204

    assert client.get(SESSIONS).json() == {"sessions": []}
    assert client.get(f"{SESSIONS}/{session_id}").status_code == 404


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
