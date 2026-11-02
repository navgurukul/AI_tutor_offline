"""SqliteTutorStore with the profile and session services: what is kept, and what is refused."""

import sqlite3
from pathlib import Path

import pytest

from ai_tutor.common.errors import (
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

def test_a_turn_keeps_its_language_and_its_english(store: SqliteTutorStore) -> None:
    sessions = SessionService(store)
    session = sessions.create(ProfileService(store).create("Asha", 9).profile_id, language="hi-IN")
    turn = a_turn(session, "जड़त्व क्या है?")
    turn.language = "hi-IN"
    sessions.add_turn(turn)

    turn.status, turn.answer = "completed", "जड़त्व एक प्रवृत्ति है।"
    turn.question_en, turn.answer_en = "What is inertia?", "Inertia is a tendency."
    sessions.finish_turn(turn)

    stored = sessions.turn(session.profile_id, session.session_id, turn.turn_id)
    assert sessions.get(session.profile_id, session.session_id).language == "hi-IN"
    assert (stored.question, stored.answer) == ("जड़त्व क्या है?", "जड़त्व एक प्रवृत्ति है।")
    assert stored.language == "hi-IN"
    assert (stored.english_question, stored.english_answer) == (
        "What is inertia?",
        "Inertia is a tendency.",
    )


def test_an_english_turn_reads_as_its_own_english(store: SqliteTutorStore) -> None:
    sessions = SessionService(store)
    session = sessions.create(ProfileService(store).create("Asha", 9).profile_id)
    turn = a_turn(session)
    sessions.add_turn(turn)
    turn.answer = "It is a tendency."
    sessions.finish_turn(turn)

    stored = sessions.turn(session.profile_id, session.session_id, turn.turn_id)

    assert stored.language == "en-IN"
    assert (stored.question_en, stored.answer_en) == (None, None)
    assert (stored.english_question, stored.english_answer) == (turn.question, turn.answer)


def test_a_database_from_before_languages_keeps_its_turns_as_english(tmp_path: Path) -> None:
    path = tmp_path / "tutor.db"
    store = SqliteTutorStore(path)
    sessions = SessionService(store)
    session = sessions.create(ProfileService(store).create("Asha", 9).profile_id)
    turn = a_turn(session)
    sessions.add_turn(turn)
    store.close()
    conn = sqlite3.connect(path)
    for column in ("language", "question_en", "answer_en"):
        conn.execute(f"ALTER TABLE turns DROP COLUMN {column}")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()

    reopened = SqliteTutorStore(path)
    stored = SessionService(reopened).turn(session.profile_id, session.session_id, turn.turn_id)
    version = reopened._conn.execute("PRAGMA user_version").fetchone()[0]
    reopened.close()

    assert version == 2
    assert stored.question == turn.question
    assert stored.language == "en-IN"
