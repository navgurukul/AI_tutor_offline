from fastapi.testclient import TestClient

PROFILES = "/api/v2/profiles"
UNKNOWN = "0" * 32


def test_a_created_profile_can_be_read_back(client: TestClient) -> None:
    created = client.post(PROFILES, json={"name": "  Asha ", "class": 9})

    assert created.status_code == 201
    profile = created.json()
    assert len(profile["profile_id"]) == 32
    assert (profile["name"], profile["class_level"], profile["avatar"]) == ("Asha", 9, None)
    assert profile["created_at"] == profile["updated_at"]
    assert profile["created_at"].endswith("Z")
    assert created.headers["location"] == f"{PROFILES}/{profile['profile_id']}"
    assert client.get(created.headers["location"]).json() == profile


def test_class_level_is_accepted_as_well_as_class(client: TestClient) -> None:
    response = client.post(PROFILES, json={"name": "Ravi", "class_level": 6, "avatar": "owl"})

    assert response.status_code == 201
    assert (response.json()["class_level"], response.json()["avatar"]) == (6, "owl")


def test_names_are_unique_ignoring_case(client: TestClient) -> None:
    client.post(PROFILES, json={"name": "Asha", "class": 9})

    response = client.post(PROFILES, json={"name": "ASHA", "class": 10})

    assert response.status_code == 409
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "PROFILE_NAME_TAKEN"


def test_a_class_outside_6_to_12_or_a_missing_name_is_a_validation_problem(
    client: TestClient,
) -> None:
    for body, field in (
        ({"name": "Asha", "class": 5}, "class"),
        ({"name": "Asha", "class_level": 13}, "class_level"),
        ({"name": "   ", "class": 9}, "name"),
        ({"class": 9}, "name"),
    ):
        response = client.post(PROFILES, json=body)
        assert response.status_code == 422, body
        problem = response.json()
        assert problem["code"] == "VALIDATION_FAILED"
        assert field in problem["errors"][0]["field"], problem


def test_unknown_fields_are_refused(client: TestClient) -> None:
    response = client.post(PROFILES, json={"name": "Asha", "class": 9, "grade": 9})

    assert response.status_code == 422


def test_the_list_is_oldest_first_and_pages(client: TestClient) -> None:
    ids = [
        client.post(PROFILES, json={"name": name, "class": 9}).json()["profile_id"]
        for name in ("A", "B", "C")
    ]

    page = client.get(PROFILES, params={"limit": 2}).json()
    rest = client.get(PROFILES, params={"limit": 2, "offset": 2}).json()

    assert [p["profile_id"] for p in page["profiles"]] == ids[:2]
    assert page["has_more"] is True
    assert [p["profile_id"] for p in rest["profiles"]] == ids[2:]
    assert rest["has_more"] is False


def test_a_patch_changes_only_the_fields_sent(client: TestClient) -> None:
    profile = client.post(PROFILES, json={"name": "Asha", "class": 9, "avatar": "owl"}).json()
    url = f"{PROFILES}/{profile['profile_id']}"

    updated = client.patch(url, json={"class": 10}).json()
    assert (updated["name"], updated["class_level"], updated["avatar"]) == ("Asha", 10, "owl")

    cleared = client.patch(url, json={"avatar": None, "name": "Asha K"}).json()
    assert (cleared["name"], cleared["avatar"]) == ("Asha K", None)
    assert client.get(url).json() == cleared


def test_a_patch_cannot_null_the_name_or_class_or_take_a_used_name(client: TestClient) -> None:
    client.post(PROFILES, json={"name": "Ravi", "class": 9})
    asha = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()
    url = f"{PROFILES}/{asha['profile_id']}"

    assert client.patch(url, json={"name": None}).status_code == 422
    assert client.patch(url, json={"class": None}).status_code == 422
    assert client.patch(url, json={"name": "ravi"}).json()["code"] == "PROFILE_NAME_TAKEN"
    assert client.patch(url, json={"name": "ASHA"}).status_code == 200  # its own name


def test_deleting_a_profile_deletes_its_chats(client: TestClient) -> None:
    profile_id = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()["profile_id"]
    asked = client.post(
        f"{PROFILES}/{profile_id}/turns",
        json={"question": "What is inertia?"},
        headers={"Accept": "application/json"},
    ).json()

    assert client.delete(f"{PROFILES}/{profile_id}").status_code == 204

    assert client.get(f"{PROFILES}/{profile_id}").json()["code"] == "PROFILE_NOT_FOUND"
    session = f"{PROFILES}/{profile_id}/sessions/{asked['session_id']}"
    assert client.get(session).status_code == 404
    assert client.delete(f"{PROFILES}/{profile_id}").status_code == 404
    # The name is free again.
    assert client.post(PROFILES, json={"name": "Asha", "class": 9}).status_code == 201


def test_an_unknown_or_malformed_profile_id(client: TestClient) -> None:
    unknown = client.get(f"{PROFILES}/{UNKNOWN}")
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "PROFILE_NOT_FOUND"
    assert client.get(f"{PROFILES}/not-an-id").status_code == 422


def test_interests_style_and_onboarding_are_set_by_a_patch(client: TestClient) -> None:
    profile = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()
    assert (profile["interests"], profile["explain_style"], profile["onboarded_at"]) == (
        [], None, None,
    )
    url = f"{PROFILES}/{profile['profile_id']}"

    updated = client.patch(
        url, json={"interests": ["cricket", "Cricket", "cooking"], "explain_style": "short",
                   "onboarded": True},
    ).json()

    assert updated["interests"] == ["cricket", "cooking"]
    assert updated["explain_style"] == "short"
    assert updated["onboarded_at"].endswith("Z")
    assert updated["name"] == "Asha"
    assert client.get(url).json() == updated


def test_too_many_or_too_long_interests_or_an_unknown_style_are_refused(
    client: TestClient,
) -> None:
    url = f"{PROFILES}/{client.post(PROFILES, json={'name': 'Asha', 'class': 9}).json()['profile_id']}"

    for body in (
        {"interests": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]},
        {"interests": ["x" * 31]},
        {"interests": None},
        {"explain_style": "long"},
        {"onboarded": None},
    ):
        assert client.patch(url, json=body).status_code == 422, body



def test_a_profile_can_be_made_with_its_hobbies_and_style(client: TestClient) -> None:
    both = client.post(
        PROFILES,
        json={"name": "Asha", "class": 9, "interests": ["football"], "explain_style": "short"},
    ).json()
    skipped = client.post(PROFILES, json={"name": "Ravi", "class": 9}).json()

    assert (both["interests"], both["explain_style"]) == (["football"], "short")
    assert both["onboarded_at"] is not None  # nothing left for the first chat to ask
    assert (skipped["interests"], skipped["explain_style"], skipped["onboarded_at"]) == (
        [], None, None,
    )
    assert both["notes"] == skipped["notes"] == []


def test_a_study_note_can_be_forgotten(client: TestClient) -> None:
    profile_id = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()["profile_id"]
    url = f"{PROFILES}/{profile_id}"

    client.patch(url, json={"notes": ["finds fractions hard", "likes diagrams"]})
    kept = client.patch(url, json={"notes": ["likes diagrams"]}).json()

    assert kept["notes"] == ["likes diagrams"]
    assert client.patch(url, json={"notes": None}).status_code == 422


def test_a_first_chat_reply_is_read_and_saved(client: TestClient) -> None:
    profile_id = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()["profile_id"]
    about = f"{PROFILES}/{profile_id}/about"

    hobby = client.post(about, json={"asked": "interests", "reply": "I love cricket"}).json()
    style = client.post(about, json={"asked": "style", "reply": "short and quick"}).json()
    question = client.post(about, json={"asked": "interests", "reply": "What is inertia?"}).json()

    assert (hobby["kind"], hobby["interests"]) == ("answer", ["cricket"])
    assert (style["kind"], style["explain_style"]) == ("answer", "short")
    assert style["profile"]["interests"] == ["cricket"]
    assert question["kind"] == "question"
    assert client.post(about, json={"asked": "age", "reply": "12"}).status_code == 422


def test_a_new_profile_has_not_answered_the_privacy_points(client: TestClient) -> None:
    profile = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()

    assert profile["privacy"] is None


def test_the_privacy_answer_is_kept_and_can_be_given_again(client: TestClient) -> None:
    profile_id = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()["profile_id"]
    url = f"{PROFILES}/{profile_id}/privacy"

    skipped = client.put(url, json={"version": "2026-11-25-draft", "choice": "skipped"})
    assert skipped.status_code == 200
    privacy = skipped.json()["privacy"]
    assert (privacy["version"], privacy["choice"]) == ("2026-11-25-draft", "skipped")
    assert privacy["answered_at"].endswith("Z")
    assert client.get(f"{PROFILES}/{profile_id}").json()["privacy"] == privacy

    # A newer policy: shown again, answered again.
    agreed = client.put(url, json={"version": "2027-01-10", "choice": "agreed"}).json()
    assert (agreed["privacy"]["version"], agreed["privacy"]["choice"]) == ("2027-01-10", "agreed")
    assert agreed["updated_at"] == agreed["privacy"]["answered_at"]


def test_a_privacy_answer_is_checked(client: TestClient) -> None:
    profile_id = client.post(PROFILES, json={"name": "Asha", "class": 9}).json()["profile_id"]
    url = f"{PROFILES}/{profile_id}/privacy"

    for body in (
        {"version": "2026-11-25", "choice": "maybe"},
        {"version": "", "choice": "agreed"},
        {"version": "../etc", "choice": "agreed"},
        {"choice": "agreed"},
        {"version": "2026-11-25", "choice": "agreed", "name": "x"},
    ):
        assert client.put(url, json=body).status_code == 422, body
    unknown = client.put(f"{PROFILES}/{UNKNOWN}/privacy", json={"version": "1", "choice": "agreed"})
    assert unknown.status_code == 404
