"""SqliteTutorStore with the profile and session services: what is kept, and what is refused."""

import sqlite3
from pathlib import Path

import pytest

from ai_tutor.common.errors import (
    AttemptNotFound,
    ProfileNameTaken,
    ProfileNotFound,
    SessionNotFound,
    StorageUnavailable,
    TurnNotFound,
)
from ai_tutor.common.ids import new_id
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor import ProfileService, SessionService
from ai_tutor.tutor.records import PastTurn, Session, now


@pytest.fixture
def store() -> SqliteTutorStore:
    return SqliteTutorStore(":memory:")


def a_turn(session: Session, question: str = "What is inertia?") -> PastTurn:
    return PastTurn(
        turn_id=new_id(),
        session_id=session.session_id,
        profile_id=session.profile_id,
        seq=0,
        question=question,
        input_mode="text",
        subject=session.subject,
        class_level=session.class_level,
        model="fake:scripted",
        created_at=now(),
    )


def test_ids_are_32_hex_uuid7s_that_increase() -> None:
    ids = [new_id() for _ in range(5000)]

    assert all(len(i) == 32 and int(i, 16) >= 0 for i in ids)
    assert all(i[12] == "7" and i[16] in "89ab" for i in ids)  # version 7, RFC 9562 variant
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_profile_names_are_unique_ignoring_case(store: SqliteTutorStore) -> None:
    profiles = ProfileService(store)
    asha = profiles.create("Asha", 9)
    ravi = profiles.create("Ravi", 7)

    with pytest.raises(ProfileNameTaken):
        profiles.create("ASHA", 10)
    with pytest.raises(ProfileNameTaken):
        profiles.update(ravi.profile_id, name="asha")
    assert profiles.update(asha.profile_id, name="asha").name == "asha"  # its own name, recased


def test_a_session_keeps_the_class_its_profile_had_when_it_began(store: SqliteTutorStore) -> None:
    profiles, sessions = ProfileService(store), SessionService(store)
    asha = profiles.create("Asha", 9)
    before = sessions.create(asha.profile_id)

    profiles.update(asha.profile_id, class_level=10)
    after = sessions.create(asha.profile_id, "science")

    assert sessions.get(asha.profile_id, before.session_id).class_level == 9
    assert (after.class_level, after.subject) == (10, "science")


def test_turns_are_numbered_and_the_first_question_titles_the_session(
    store: SqliteTutorStore,
) -> None:
    asha = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    session = sessions.create(asha.profile_id)

    seqs = [sessions.add_turn(a_turn(session, q)) for q in ("What is inertia?", "And mass?")]

    stored = sessions.get(asha.profile_id, session.session_id)
    assert seqs == [1, 2]
    assert (stored.turn_count, stored.title) == (2, "What is inertia?")
    turns = sessions.turns(asha.profile_id, session.session_id, 10).items
    assert [turn.seq for turn in turns] == [1, 2]


def test_records_are_only_found_under_their_own_profile(store: SqliteTutorStore) -> None:
    profiles, sessions = ProfileService(store), SessionService(store)
    asha, ravi = profiles.create("Asha", 9), profiles.create("Ravi", 7)
    session = sessions.create(asha.profile_id)
    turn = a_turn(session)
    sessions.add_turn(turn)

    with pytest.raises(SessionNotFound):
        sessions.get(ravi.profile_id, session.session_id)
    with pytest.raises(SessionNotFound):
        sessions.turn(ravi.profile_id, session.session_id, turn.turn_id)
    with pytest.raises(TurnNotFound):
        sessions.turn(asha.profile_id, session.session_id, "0" * 32)
    with pytest.raises(ProfileNotFound):
        sessions.get("0" * 32, session.session_id)


def test_deleting_a_profile_deletes_its_sessions_and_turns(store: SqliteTutorStore) -> None:
    profiles, sessions = ProfileService(store), SessionService(store)
    asha, ravi = profiles.create("Asha", 9), profiles.create("Ravi", 7)
    sessions.add_turn(a_turn(sessions.create(asha.profile_id)))
    kept = sessions.create(ravi.profile_id)
    sessions.add_turn(a_turn(kept))

    profiles.delete(asha.profile_id)

    with pytest.raises(ProfileNotFound):
        sessions.list(asha.profile_id, 10)
    counts = store._conn.execute(
        "SELECT (SELECT COUNT(*) FROM sessions), (SELECT COUNT(*) FROM turns)"
    ).fetchone()
    assert tuple(counts) == (1, 1)
    [left] = sessions.turns(ravi.profile_id, kept.session_id, 10).items
    assert left.profile_id == ravi.profile_id


def test_clearing_a_profiles_sessions_deletes_their_turns(store: SqliteTutorStore) -> None:
    asha = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    for _ in range(3):
        sessions.add_turn(a_turn(sessions.create(asha.profile_id)))

    assert sessions.clear(asha.profile_id) == 3
    assert sessions.profile_turns(asha.profile_id, 10).items == []


def test_a_finished_turn_keeps_its_answer_and_a_failed_save_does_not_raise(
    store: SqliteTutorStore,
) -> None:
    asha = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    session = sessions.create(asha.profile_id)
    turn = a_turn(session)
    sessions.add_turn(turn)
    turn.status, turn.answer, turn.finish_reason = "completed", "Inertia is...", "stop"
    turn.completed_at = now()

    sessions.finish_turn(turn)

    stored = sessions.turn(asha.profile_id, session.session_id, turn.turn_id)
    assert (stored.status, stored.answer, stored.finish_reason) == (
        "completed",
        "Inertia is...",
        "stop",
    )
    store.close()
    sessions.finish_turn(turn)  # logged, not raised: the student already has the answer


def test_a_turn_left_streaming_by_a_crash_is_marked_interrupted(tmp_path: Path) -> None:
    path = tmp_path / "tutor.db"
    store = SqliteTutorStore(path)
    asha = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    session = sessions.create(asha.profile_id)
    turn = a_turn(session)
    sessions.add_turn(turn)
    store.close()

    reopened = SqliteTutorStore(path)

    stored = reopened.turn(asha.profile_id, session.session_id, turn.turn_id)
    reopened.close()
    assert (stored.status, stored.error_code) == ("failed", "INTERRUPTED")
    assert stored.completed_at is not None


def test_a_database_from_a_newer_backend_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "tutor.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 999")
    conn.close()

    with pytest.raises(StorageUnavailable, match="newer"):
        SqliteTutorStore(path)

def test_what_the_student_told_the_tutor_is_kept(store: SqliteTutorStore) -> None:
    profiles = ProfileService(store)
    asha = profiles.create("Asha", 9)
    assert (asha.interests, asha.explain_style, asha.onboarded_at) == ((), None, None)

    updated = profiles.update(
        asha.profile_id,
        interests=[" Cricket ", "cricket", "", "Cooking", "a", "b", "c", "d", "e", "f", "g"],
        explain_style="steps",
        onboarded=True,
    )

    # Tidy and deduplicate in storage; the API applies its display cap.
    assert updated.interests == ("Cricket", "Cooking", "a", "b", "c", "d", "e", "f", "g")
    assert updated == profiles.get(asha.profile_id)
    assert updated.explain_style == "steps"
    assert updated.onboarded_at is not None
    again = profiles.update(asha.profile_id, onboarded=False, explain_style=None)
    assert (again.onboarded_at, again.explain_style, again.interests) == (
        None, None, ("Cricket", "Cooking", "a", "b", "c", "d", "e", "f", "g"),
    )


def test_profile_edit_can_remove_values_beyond_the_api_response_cap(
    store: SqliteTutorStore,
) -> None:
    profiles = ProfileService(store)
    profile = profiles.create("Asha", 9, interests=[f"interest-{index}" for index in range(9)])

    updated = profiles.update(profile.profile_id, interests=profile.interests[:8])

    assert updated.interests == profile.interests[:8]


def test_a_database_from_before_interests_gains_them_and_keeps_its_profiles(
    tmp_path: Path,
) -> None:
    path = tmp_path / "tutor.db"
    old = sqlite3.connect(path)
    from ai_tutor.storage.providers.sqlite.tutor import _MIGRATIONS

    old.executescript(f"BEGIN;\n{_MIGRATIONS[0]}\nPRAGMA user_version = 1;\nCOMMIT;")
    old.execute(
        "INSERT INTO profiles VALUES ('p1', 'Asha', 9, 'owl', "
        "'2026-01-01T00:00:00.000000+00:00', '2026-01-01T00:00:00.000000+00:00')"
    )
    old.commit()
    old.close()

    store = SqliteTutorStore(path)
    asha = store.profile("p1")

    assert (asha.name, asha.interests, asha.explain_style, asha.onboarded_at) == (
        "Asha", (), None, None,
    )
    store.close()


def test_practice_attempts_are_numbered_per_turn_and_take_the_students_own_check(
    store: SqliteTutorStore,
) -> None:
    profile = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    session = sessions.create(profile.profile_id, "science")
    turn = a_turn(session)
    sessions.add_turn(turn)

    first = sessions.add_attempt(
        profile.profile_id, session.session_id, turn.turn_id, "Q?", "cat", "shown"
    )
    second = sessions.add_attempt(
        profile.profile_id, session.session_id, turn.turn_id, "Q?", "elephant", "right"
    )
    checked = sessions.self_check(profile.profile_id, first.attempt_id, "missed")

    assert (first.attempt, second.attempt) == (1, 2)
    assert (checked.self_check, checked.reply, checked.outcome) == ("missed", "cat", "shown")
    other = ProfileService(store).create("Ravi", 9)
    with pytest.raises(AttemptNotFound):  # another student's attempt is not found
        sessions.self_check(other.profile_id, first.attempt_id, "got_it")
    sessions.delete(profile.profile_id, session.session_id)  # its attempts go with it
    with pytest.raises(AttemptNotFound):
        sessions.self_check(profile.profile_id, first.attempt_id, "got_it")


def test_profile_personalization_preferences_and_completion_status(
    store: SqliteTutorStore,
) -> None:
    profiles = ProfileService(store)
    # 1. Create with only interests
    asha = profiles.create("Asha", 9, interests=["space", "science"])
    assert asha.interests == ("space", "science")
    assert asha.hobbies == ()
    assert asha.favourite_games == ()
    assert asha.movie_preferences == ()
    assert asha.preferences_status == {
        "is_complete": False,
        "missing_fields": ["favourite_games", "movie_preferences"],
    }

    # 2. Partial update: add movie_preferences without overwriting interests
    updated = profiles.update(asha.profile_id, movie_preferences=["sci-fi", "animation"])
    assert updated.interests == ("space", "science")
    assert updated.movie_preferences == ("sci-fi", "animation")
    assert updated.preferences_status == {
        "is_complete": False,
        "missing_fields": ["favourite_games"],
    }

    # 3. Add remaining fields -> is_complete becomes True
    complete_profile = profiles.update(
        asha.profile_id,
        hobbies=["drawing"],
        favourite_games=["cricket"],
    )
    assert complete_profile.preferences_status == {
        "is_complete": True,
        "missing_fields": [],
    }


def test_a_database_from_before_the_privacy_points_gains_them_unanswered(tmp_path: Path) -> None:
    path = tmp_path / "tutor.db"
    store = SqliteTutorStore(path)
    asha = ProfileService(store).create("Asha", 9)
    store.close()
    conn = sqlite3.connect(path)
    for column in ("privacy_version", "privacy_choice", "privacy_answered_at"):
        conn.execute(f"ALTER TABLE profiles DROP COLUMN {column}")
    conn.commit()
    conn.close()

    reopened = SqliteTutorStore(path)
    profiles = ProfileService(reopened)
    assert profiles.get(asha.profile_id).privacy is None

    answered = profiles.answer_privacy(asha.profile_id, "2026-11-25-draft", "skipped")
    reopened.close()
    assert answered.privacy is not None
    assert (answered.privacy.version, answered.privacy.choice) == ("2026-11-25-draft", "skipped")
    assert answered.updated_at == answered.privacy.answered_at


def test_the_pages_an_answer_cites_are_kept_apart_from_those_it_read(tmp_path: Path) -> None:
    path = tmp_path / "tutor.db"
    store = SqliteTutorStore(path)
    asha = ProfileService(store).create("Asha", 9)
    sessions = SessionService(store)
    session = sessions.create(asha.profile_id)
    turns = [a_turn(session, question) for question in ("named", "none", "unsaid")]
    for turn, cited in zip(turns, (("c2",), (), None), strict=True):
        sessions.add_turn(turn)
        turn.status, turn.answer, turn.cited = "completed", "Inertia is...", cited
        sessions.finish_turn(turn)
    store.close()
    reopened = SqliteTutorStore(path)

    stored = [
        SessionService(reopened).turn(asha.profile_id, session.session_id, turn.turn_id)
        for turn in turns
    ]
    assert [turn.cited for turn in stored] == [("c2",), (), None]
    reopened.close()
    # A database from before 1 Dec 2026 gains the column; its turns cite every page they read.
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE turns DROP COLUMN cited")
    conn.commit()
    conn.close()
    again = SqliteTutorStore(path)
    first = SessionService(again).turn(asha.profile_id, session.session_id, turns[0].turn_id)
    again.close()
    assert first.cited is None
