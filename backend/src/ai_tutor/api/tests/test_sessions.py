import time

from fastapi.testclient import TestClient

PROFILES = "/api/v2/profiles"
UNKNOWN = "0" * 32


def new_profile(client: TestClient, name: str = "Asha", class_level: int = 9) -> str:
    response = client.post(PROFILES, json={"name": name, "class": class_level})
    assert response.status_code == 201
    profile_id: str = response.json()["profile_id"]
    return profile_id


def sessions_url(profile_id: str) -> str:
    return f"{PROFILES}/{profile_id}/sessions"


def create(client: TestClient, profile_id: str, **body: object) -> str:
    response = client.post(sessions_url(profile_id), json=body)
    assert response.status_code == 201
    session_id: str = response.json()["session_id"]
    return session_id


def ask(client: TestClient, profile_id: str, session_id: str, question: str) -> None:
    response = client.post(
        f"{sessions_url(profile_id)}/{session_id}/turns",
        json={"question": question},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200


def test_a_created_session_can_be_read_back(client: TestClient) -> None:
    profile_id = new_profile(client)

    created = client.post(sessions_url(profile_id), json={"subject": " Science "})

    assert created.status_code == 201
    session = created.json()
    assert session["profile_id"] == profile_id
    assert (session["class_level"], session["subject"], session["language"]) == (
        9,
        "science",
        "en-IN",
    )
    assert (session["title"], session["turn_count"]) == (None, 0)
    assert created.headers["location"] == f"{sessions_url(profile_id)}/{session['session_id']}"
    assert client.get(created.headers["location"]).json() == session


def test_the_subject_is_optional(client: TestClient) -> None:
    profile_id = new_profile(client)

    session = client.post(sessions_url(profile_id), json={}).json()

    assert session["subject"] is None


def test_a_blank_or_null_subject_means_any_subject(client: TestClient) -> None:
    profile_id = new_profile(client)

    for subject in (None, "", "   "):
        response = client.post(sessions_url(profile_id), json={"subject": subject})
        assert response.status_code == 201
        assert response.json()["subject"] is None


def test_a_subject_is_stored_in_the_library_format(client: TestClient) -> None:
    profile_id = new_profile(client)

    for sent in ("Social Science", "social_science", " SOCIAL  science "):
        session = client.post(sessions_url(profile_id), json={"subject": sent}).json()
        assert session["subject"] == "social-science"


def test_a_session_keeps_the_class_it_began_in(client: TestClient) -> None:
    profile_id = new_profile(client)
    before = create(client, profile_id)
    client.patch(f"{PROFILES}/{profile_id}", json={"class": 11})
    after = create(client, profile_id)

    url = sessions_url(profile_id)
    assert client.get(f"{url}/{before}").json()["class_level"] == 9
    assert client.get(f"{url}/{after}").json()["class_level"] == 11


def test_the_first_question_titles_the_session_and_is_counted(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = create(client, profile_id)

    ask(client, profile_id, session_id, "What is inertia?")
    ask(client, profile_id, session_id, "What is mass?")

    session = client.get(f"{sessions_url(profile_id)}/{session_id}").json()
    assert (session["turn_count"], session["title"]) == (2, "What is inertia?")


def test_the_list_is_most_recently_active_first_and_pages(client: TestClient) -> None:
    profile_id = new_profile(client)
    first, second, third = (create(client, profile_id) for _ in range(3))
    time.sleep(0.05)  # past the Windows clock tick, so the question is visibly later
    ask(client, profile_id, first, "What is inertia?")

    listed = client.get(sessions_url(profile_id)).json()
    page = client.get(sessions_url(profile_id), params={"limit": 2}).json()

    assert [s["session_id"] for s in listed["sessions"]] == [first, third, second]
    assert listed["has_more"] is False
    assert (page["sessions"], page["has_more"]) == (listed["sessions"][:2], True)


def test_each_profile_sees_only_its_own_sessions(client: TestClient) -> None:
    asha, ravi = new_profile(client), new_profile(client, "Ravi")
    session_id = create(client, asha)

    assert client.get(sessions_url(ravi)).json() == {"sessions": [], "has_more": False}
    response = client.get(f"{sessions_url(ravi)}/{session_id}")
    assert response.status_code == 404
    assert response.json()["code"] == "SESSION_NOT_FOUND"
    assert client.delete(f"{sessions_url(ravi)}/{session_id}").status_code == 404
    assert client.get(f"{sessions_url(asha)}/{session_id}").status_code == 200


def test_a_patch_changes_the_subject_or_title_and_keeps_the_turns(client: TestClient) -> None:
    profile_id = new_profile(client)
    session_id = create(client, profile_id, subject="science")
    ask(client, profile_id, session_id, "What is inertia?")
    url = f"{sessions_url(profile_id)}/{session_id}"

    renamed = client.patch(url, json={"title": "Motion"}).json()
    assert (renamed["title"], renamed["subject"]) == ("Motion", "science")

    any_subject = client.patch(url, json={"subject": None}).json()
    assert (any_subject["title"], any_subject["subject"], any_subject["turn_count"]) == (
        "Motion",
        None,
        1,
    )
    assert len(client.get(f"{url}/turns").json()["turns"]) == 1


def test_a_deleted_session_is_gone_and_the_others_stay(client: TestClient) -> None:
    profile_id = new_profile(client)
    kept, deleted = create(client, profile_id), create(client, profile_id)
    url = sessions_url(profile_id)

    assert client.delete(f"{url}/{deleted}").status_code == 204

    assert client.get(f"{url}/{deleted}").status_code == 404
    assert client.get(f"{url}/{deleted}/turns").status_code == 404
    assert [s["session_id"] for s in client.get(url).json()["sessions"]] == [kept]


def test_clearing_deletes_every_session_but_keeps_the_profile(client: TestClient) -> None:
    profile_id = new_profile(client)
    create(client, profile_id)
    create(client, profile_id)

    assert client.delete(sessions_url(profile_id)).status_code == 204

    assert client.get(sessions_url(profile_id)).json()["sessions"] == []
    assert client.get(f"{PROFILES}/{profile_id}").status_code == 200


def test_an_unknown_profile_is_a_404_problem(client: TestClient) -> None:
    for response in (
        client.post(sessions_url(UNKNOWN), json={}),
        client.get(sessions_url(UNKNOWN)),
        client.delete(sessions_url(UNKNOWN)),
    ):
        assert response.status_code == 404
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["code"] == "PROFILE_NOT_FOUND"


def test_a_malformed_subject_or_language_is_a_validation_problem(client: TestClient) -> None:
    profile_id = new_profile(client)

    for body in ({"subject": "<script>"}, {"language": "not a tag"}, {"grade": 9}):
        response = client.post(sessions_url(profile_id), json=body)
        assert response.status_code == 422, body
        assert response.json()["code"] == "VALIDATION_FAILED"