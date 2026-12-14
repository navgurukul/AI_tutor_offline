"""Memory-backed profile reads, writes, migration, and rollback projection."""

import asyncio
import json

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_tutor.common.ids import new_id
from ai_tutor.storage.providers.sqlite.tutor import _MIGRATIONS, SqliteTutorStore
from ai_tutor.tutor.memory.domains import (
    DOMAIN_CODES,
    LEXICON_ENTRIES,
    classify_memory_domain,
    lexicon_domain,
)
from ai_tutor.tutor.memory.models import (
    MemoryCandidate,
    MemoryDomainClassification,
    MemoryExtractionJob,
)
from ai_tutor.tutor.memory.extractor import MemoryExtractor
from ai_tutor.tutor.memory.service import MemoryService, MemorySettings
from ai_tutor.tutor.memory.store import MemoryStore
from ai_tutor.tutor.profiles import ProfileService
from ai_tutor.tutor.records import PastTurn, StudentProfile, now
from ai_tutor.tutor.sessions import SessionService
from ai_tutor.llm import ChatModel
from ai_tutor.llm.testing import FakeChatModel

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


@pytest.fixture
def store() -> SqliteTutorStore:
    return SqliteTutorStore(":memory:")


def _completed_turn(
    store: SqliteTutorStore, profile_id: str, session_id: str, question: str
) -> PastTurn:
    session = SessionService(store).get(profile_id, session_id)
    turn = PastTurn(
        turn_id=new_id(), session_id=session_id, profile_id=profile_id, seq=0,
        question=question, input_mode="text", subject=session.subject,
        class_level=session.class_level, model="openai_compat:test",
        created_at=datetime.now(UTC) + timedelta(minutes=1),  # after "I'm in"
        status="completed", answer="A tutor answer.",
    )
    SessionService(store).add_turn(turn)
    turn.completed_at = NOW
    SessionService(store).finish_turn(turn)
    return turn


def _agreed_profile(store: SqliteTutorStore) -> StudentProfile:
    """A student who agreed to the personal questions: only theirs are learned about."""
    profiles = ProfileService(store)
    profile = profiles.create("Asha", 9)
    return profiles.answer_privacy(profile.profile_id, "2026-11-25-draft", "agreed")


def _pending_job(store: SqliteTutorStore, profile_id: str, turn_id: str) -> None:
    job, inserted = store.enqueue_memory_job(
        MemoryExtractionJob(
            job_id=new_id(), profile_id=profile_id, turn_id=turn_id,
            status="pending", attempts=0, prompt_version=None, created_at=datetime.now(UTC),
        )
    )
    assert inserted and job is not None


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("cricket", "sports"), ("क्रिकेट", "sports"), ("IPL", "sports"),
        ("football", "sports"), ("कबड्डी", "sports"), ("badminton", "sports"),
        ("basketball", "sports"), ("table tennis", "sports"), ("gilli danda", "sports"),
        ("Bollywood", "movies_tv"), ("Spider-Man", "movies_tv"), ("anime", "movies_tv"),
        ("web series", "movies_tv"), ("Marvel", "movies_tv"), ("फिल्में", "movies_tv"),
        ("music", "music"), ("गाना", "music"), ("tabla", "music"),
        ("Bollywood songs", "music"), ("guitar", "music"),
        ("Minecraft", "gaming"), ("माइनक्राफ्ट", "gaming"), ("BGMI", "gaming"),
        ("Roblox", "gaming"), ("लूडो", "gaming"),
        ("reading books", "books_reading"), ("किताबें", "books_reading"),
        ("novels", "books_reading"),
        ("drawing", "art_creative"), ("painting", "art_creative"),
        ("नृत्य", "art_creative"), ("photography", "art_creative"),
        ("science", "science_tech"), ("astronomy", "science_tech"),
        ("robotics", "science_tech"), ("विज्ञान", "science_tech"),
        ("coding", "coding_computers"), ("Python programming", "coding_computers"),
        ("web development", "coding_computers"), ("कंप्यूटर", "coding_computers"),
        ("biryani", "food_cooking"), ("खाना बनाना", "food_cooking"),
        ("street food", "food_cooking"),
        ("travel", "travel_places"), ("पहाड़", "travel_places"),
        ("places to visit", "travel_places"),
        ("dogs", "animals_nature"), ("पौधे", "animals_nature"),
        ("gardening", "animals_nature"),
        ("fashion", "fashion"), ("कपड़े", "fashion"),
        ("motorcycles", "vehicles"), ("trains", "vehicles"),
        ("YouTube", "online_media"), ("podcasts", "online_media"),
        ("Instagram", "online_media"),
        ("finds fractions hard", "academics"), ("मुझे बीजगणित मुश्किल लगता है", "academics"),
        ("board exams", "academics"),
        ("prefers Hindi", "learning_preferences"), ("हिंदी में", "learning_preferences"),
        ("step by step", "learning_preferences"),
    ],
)
def test_domain_lexicon_classifies_labelled_english_hindi_and_hinglish_examples(
    phrase: str, expected: str,
) -> None:
    assert lexicon_domain(phrase) == expected


def test_every_lexicon_domain_is_seeded_and_unknown_is_not_guessed(
    store: SqliteTutorStore,
) -> None:
    active_domains = {code for code, _ in store.memory_domains()}
    assert LEXICON_ENTRIES
    assert {domain for _, domain in LEXICON_ENTRIES} <= active_domains
    assert {domain for _, domain in LEXICON_ENTRIES} <= DOMAIN_CODES
    assert classify_memory_domain(
        "interest", "something unknown", "something unknown"
    ) == ("unclassified", "unclassified")


def test_worker_reclassifies_unclassified_memory_in_a_following_job(
    store: SqliteTutorStore,
) -> None:
    class OnlineFake(FakeChatModel):
        async def online_model(self) -> FakeChatModel:
            return self

    class ReclassifyingExtractor(MemoryExtractor):
        async def extract(
            self,
            model: ChatModel,
            student_message: str,
            last_assistant_message: str = "",
            existing_keys: tuple[str, ...] = (),
            unclassified: tuple[tuple[str, str], ...] = (),
            domain_catalog: tuple[tuple[str, str], ...] = (),
        ) -> str:
            assert model is not None and student_message
            assert last_assistant_message and existing_keys
            assert len(unclassified) == 1
            assert ("gaming", "Gaming") in domain_catalog
            memory_id, _ = unclassified[0]
            return json.dumps({
                "candidates": [],
                "domain_classifications": [{"memory_id": memory_id, "domain": "gaming"}],
            })

    profile = _agreed_profile(store)
    session = SessionService(store).create(profile.profile_id)
    source_turn = _completed_turn(store, profile.profile_id, session.session_id, "I love Minecraft")
    _pending_job(store, profile.profile_id, source_turn.turn_id)
    assert store.begin_memory_attempt(profile.profile_id, source_turn.turn_id, 1)
    store.project_memory_job(
        profile.profile_id, source_turn.turn_id,
        [(_candidate(), source_turn.turn_id)], (), attempts=1, now=NOW,
        prompt_version="memory-extract-v2",
    )
    [record] = store.profile_memories(profile.profile_id, now=NOW)
    assert (record.domain, record.domain_source) == ("unclassified", "unclassified")

    next_turn = _completed_turn(store, profile.profile_id, session.session_id, "Explain inertia")
    _pending_job(store, profile.profile_id, next_turn.turn_id)
    service = MemoryService(
        MemoryStore(store), OnlineFake("unused"),
        settings=MemorySettings(enabled=True, quiet_seconds=0, sweep_every_n_turns=5),
        extractor=ReclassifyingExtractor(),
    )
    result = asyncio.run(service.process_job(profile.profile_id, next_turn.turn_id))

    assert result is not None and result.status == "done"
    [reclassified] = store.profile_memories(profile.profile_id, now=NOW)
    assert (reclassified.domain, reclassified.domain_source) == ("gaming", "llm")


def test_exhausted_pending_job_is_failed_without_an_extra_model_call(
    store: SqliteTutorStore,
) -> None:
    class OnlineFake(FakeChatModel):
        async def online_model(self) -> FakeChatModel:
            return self

    class NeverCalledExtractor(MemoryExtractor):
        async def extract(
            self,
            model: ChatModel,
            student_message: str,
            last_assistant_message: str = "",
            existing_keys: tuple[str, ...] = (),
            unclassified: tuple[tuple[str, str], ...] = (),
            domain_catalog: tuple[tuple[str, str], ...] = (),
        ) -> str:
            _ = (
                model, student_message, last_assistant_message, existing_keys,
                unclassified, domain_catalog,
            )
            raise AssertionError("an exhausted job must not call the extractor")

    profile = _agreed_profile(store)
    session = SessionService(store).create(profile.profile_id)
    turn = _completed_turn(store, profile.profile_id, session.session_id, "I love cricket")
    _pending_job(store, profile.profile_id, turn.turn_id)
    assert store.begin_memory_attempt(profile.profile_id, turn.turn_id, 1)

    service = MemoryService(
        MemoryStore(store),
        OnlineFake("unused"),
        settings=MemorySettings(enabled=True, max_attempts=1),
        extractor=NeverCalledExtractor(),
    )
    result = asyncio.run(service.process_job(profile.profile_id, turn.turn_id))

    assert result is not None and (result.status, result.attempts) == ("failed", 1)
    assert store.profile_memories(profile.profile_id, now=NOW) == []


def test_call_budget_defers_third_request_and_daily_budget_survives_restart(
    store: SqliteTutorStore,
) -> None:
    class OnlineFake(FakeChatModel):
        async def online_model(self) -> FakeChatModel:
            return self

    class EmptyExtractor(MemoryExtractor):
        async def extract(
            self,
            model: ChatModel,
            student_message: str,
            last_assistant_message: str = "",
            existing_keys: tuple[str, ...] = (),
            unclassified: tuple[tuple[str, str], ...] = (),
            domain_catalog: tuple[tuple[str, str], ...] = (),
        ) -> str:
            _ = model, student_message, last_assistant_message, existing_keys
            _ = unclassified, domain_catalog
            return '{"candidates":[],"domain_classifications":[]}'

    profile = _agreed_profile(store)
    session = SessionService(store).create(profile.profile_id)
    turns = [
        _completed_turn(store, profile.profile_id, session.session_id, f"Question {i}")
        for i in range(3)
    ]
    for turn in turns:
        _pending_job(store, profile.profile_id, turn.turn_id)

    service = MemoryService(
        MemoryStore(store), OnlineFake("unused"),
        settings=MemorySettings(
            enabled=True, quiet_seconds=0, max_calls_per_minute=2, max_calls_per_day=40,
        ),
        extractor=EmptyExtractor(),
    )

    async def run_first_two() -> None:
        for turn in turns[:2]:
            job = await service.process_job(profile.profile_id, turn.turn_id)
            assert job is not None and job.status == "done"

    asyncio.run(run_first_two())
    third = asyncio.run(service.process_job(profile.profile_id, turns[2].turn_id))
    assert third is not None and third.status == "pending" and third.attempts == 0
    assert len(service._call_times) == 2

    restarted = MemoryService(
        MemoryStore(store), OnlineFake("unused"),
        settings=MemorySettings(
            enabled=True, quiet_seconds=0, max_calls_per_minute=2, max_calls_per_day=2,
        ),
        extractor=EmptyExtractor(),
    )
    fourth = _completed_turn(store, profile.profile_id, session.session_id, "Question four")
    _pending_job(store, profile.profile_id, fourth.turn_id)
    assert not restarted._call_times
    daily_limited = asyncio.run(restarted.process_job(profile.profile_id, fourth.turn_id))
    assert daily_limited is not None and daily_limited.status == "pending"
    assert daily_limited.attempts == 0


def _candidate(
    *,
    key: str = "minecraft",
    value: str = "likes Minecraft",
    domain: str = "unclassified",
    domain_source: str = "unclassified",
) -> MemoryCandidate:
    return MemoryCandidate(
        kind="interest",
        norm_key=key,
        value=value,
        persistence="persistent",
        statement_type="explicit_self_report",
        confidence=0.9,
        evidence_quote="I love Minecraft",
        domain=domain,
        domain_source=domain_source,
        status="active",
    )


def test_profile_values_are_backed_by_memory_and_restore_exact_matches(
    store: SqliteTutorStore,
) -> None:
    profiles = ProfileService(store)
    profile = profiles.create(
        "Asha", 9,
        interests=("Cricket", "Cricket coaching"),
        hobbies=("Drawing",),
        favourite_games=("Minecraft",),
        movie_preferences=("Spider-Man",),
        explain_style="short",
    )
    assert set(profile.interests) == {"Cricket", "Cricket coaching", "Drawing"}
    assert profile.hobbies == ()
    assert profile.favourite_games == ("Minecraft",)
    assert profile.movie_preferences == ("Spider-Man",)

    profiles.update(
        profile.profile_id,
        interests=("Cricket coaching", "Drawing"),
    )
    visible = profiles.get(profile.profile_id)
    assert set(visible.interests) == {"Cricket coaching", "Drawing"}
    assert store._conn.execute(
        "SELECT status FROM student_memory WHERE profile_id = ? AND norm_key = 'cricket'",
        (profile.profile_id,),
    ).fetchone()["status"] == "deleted"
    assert "cricket" in store.memory_keys(profile.profile_id, now=now())
    assert store._conn.execute(
        "SELECT status FROM student_memory WHERE profile_id = ? "
        "AND norm_key = 'cricket coaching'",
        (profile.profile_id,),
    ).fetchone()["status"] == "active"

    profiles.update(
        profile.profile_id,
        interests=("Cricket", "Cricket coaching", "Drawing"),
        notes=("finds fractions hard",),
        explain_style="examples",
    )
    restored = profiles.get(profile.profile_id)
    assert set(restored.interests) == {"Cricket", "Cricket coaching", "Drawing"}
    assert restored.notes == ("finds fractions hard",)
    assert restored.explain_style == "examples"
    assert store._conn.execute(
        "SELECT COUNT(*) FROM student_memory WHERE profile_id = ? "
        "AND kind = 'preference' AND norm_key = 'explain_style'",
        (profile.profile_id,),
    ).fetchone()[0] == 1
    records = store.profile_memories(profile.profile_id, now=now())
    expected_interest_order = tuple(
        row.value for row in records
        if row.kind == "interest" and row.domain not in {"gaming", "movies_tv"}
    )
    assert restored.interests == expected_interest_order
    assert next(row for row in records if row.value == "Minecraft").domain == "gaming"
    assert next(row for row in records if row.value == "Spider-Man").domain == "movies_tv"
    assert next(row for row in records if row.value == "finds fractions hard").kind == "note"


def test_hobbies_only_patch_preserves_the_unified_interest_list(
    store: SqliteTutorStore,
) -> None:
    profiles = ProfileService(store)
    profile = profiles.create("Asha", 9, interests=("cricket",))

    updated = profiles.update(profile.profile_id, hobbies=("drawing",))

    assert set(updated.interests) == {"cricket", "drawing"}
    assert updated.hobbies == ()


def test_manual_domain_and_profile_rows_are_not_overwritten_by_reclassification(
    store: SqliteTutorStore,
) -> None:
    profiles = ProfileService(store)
    profile = profiles.create("Asha", 9, favourite_games=("Chess",))
    session = SessionService(store).create(profile.profile_id)
    turn_id = new_id()
    memory = store._conn.execute(
        "SELECT memory_id, domain, domain_source, created_by FROM student_memory "
        "WHERE profile_id = ?",
        (profile.profile_id,),
    ).fetchone()
    assert tuple(memory)[1:] == ("gaming", "user", "user")

    classification = MemoryDomainClassification(memory["memory_id"], "sports")
    store._conn.execute(
        "INSERT INTO turns (turn_id, session_id, profile_id, seq, question, input_mode, "
        "class_level, status, sources, model, created_at, completed_at) "
        "VALUES (?, ?, ?, 1, ?, 'text', 9, 'completed', '[]', 'fake', ?, ?)",
        (turn_id, session.session_id, profile.profile_id, "I love Minecraft",
         NOW.isoformat(), NOW.isoformat()),
    )
    created, inserted = store.enqueue_memory_job(
        MemoryExtractionJob(
            job_id=new_id(), profile_id=profile.profile_id, turn_id=turn_id,
            status="pending", attempts=0, prompt_version=None, created_at=NOW,
        )
    )
    assert inserted and created is not None
    assert store.begin_memory_attempt(profile.profile_id, turn_id, 1)
    store.project_memory_job(
        profile.profile_id, turn_id, (), (classification,), attempts=1,
        now=NOW, prompt_version="memory-extract-v2",
    )
    after = store._conn.execute(
        "SELECT domain, domain_source, created_by FROM student_memory WHERE memory_id = ?",
        (memory["memory_id"],),
    ).fetchone()
    assert tuple(after) == ("gaming", "user", "user")


def test_rollback_helper_regenerates_frozen_profile_columns(store: SqliteTutorStore) -> None:
    profiles = ProfileService(store)
    profile = profiles.create(
        "Asha", 9, interests=("cricket",), favourite_games=("Minecraft",),
        movie_preferences=("Spider-Man",), explain_style="short",
    )
    profiles.update(profile.profile_id, notes=("finds fractions hard",))

    assert store.regenerate_legacy_profile_fields() == 1
    row = store._conn.execute(
        "SELECT interests, explain_style, notes, hobbies, favourite_games, movie_preferences "
        "FROM profiles WHERE profile_id = ?",
        (profile.profile_id,),
    ).fetchone()
    assert tuple(row) == (
        '["cricket"]', "short", '["finds fractions hard"]', "[]",
        '["Minecraft"]', '["Spider-Man"]',
    )
    assert store.regenerate_legacy_profile_fields() == 1


def test_v9_migration_preserves_rows_backfills_and_drops_bookkeeping(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v8-copy.db"
    conn = sqlite3.connect(path)
    for version, migration in enumerate(_MIGRATIONS[:8], start=1):
        conn.executescript(
            f"BEGIN;\n{migration}\nPRAGMA user_version = {version};\nCOMMIT;"
        )
    stamp = NOW.isoformat(timespec="microseconds")
    conn.execute(
        "INSERT INTO profiles (profile_id, name, class_level, created_at, updated_at, "
        "interests, explain_style, onboarded_at, notes, hobbies, favourite_games, "
        "movie_preferences) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("p1", "Asha", 9, stamp, stamp, '["cricket", "cricket coaching"]', "short",
         stamp, '["finds fractions hard"]', '["drawing"]', '["Minecraft"]',
         '["Spider-Man"]'),
    )
    conn.execute(
        "INSERT INTO sessions (session_id, profile_id, class_level, subject, language, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("s1", "p1", 9, "science", "en-IN", stamp, stamp),
    )
    conn.execute(
        "INSERT INTO turns (turn_id, session_id, profile_id, seq, question, input_mode, "
        "class_level, status, sources, model, created_at, completed_at) "
        "VALUES (?, ?, ?, 1, ?, 'text', 9, 'completed', '[]', 'fake', ?, ?)",
        ("t1", "s1", "p1", "I love cricket", stamp, stamp),
    )
    conn.execute(
        "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
        "persistence, status, confidence, evidence_count, source_turn_id, first_seen_at, "
        "last_seen_at, created_by, projected_text, projected_field) "
        "VALUES (?, ?, 'interest', ?, ?, 'persistent', 'active', 0.9, 1, ?, ?, ?, "
        "'llm', ?, 'interests')",
        ("m1", "p1", "cricket", "likes cricket", "t1", stamp, stamp, "cricket"),
    )
    conn.execute(
        "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
        "persistence, status, confidence, evidence_count, source_turn_id, first_seen_at, "
        "last_seen_at, created_by, projected_text, projected_field) "
        "VALUES (?, ?, 'difficulty', 'fractions', ?, 'persistent', 'active', 0.9, 1, "
        "?, ?, ?, 'llm', ?, 'notes')",
        ("m2", "p1", "finds fractions hard", "t1", stamp, stamp, "finds fractions hard"),
    )
    conn.execute(
        "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
        "persistence, status, confidence, evidence_count, source_turn_id, first_seen_at, "
        "last_seen_at, created_by) VALUES (?, ?, 'event', 'watched cricket', ?, "
        "'temporary', 'active', 0.9, 1, ?, ?, ?, 'llm')",
        ("m3", "p1", "watched cricket", "t1", stamp, stamp),
    )
    conn.execute(
        "INSERT INTO memory_extraction_job (job_id, profile_id, session_id, turn_id, "
        "trigger, status, attempts, prompt_version, created_at, model, error, finished_at) "
        "VALUES (?, ?, ?, ?, 'sweep', 'pending', 2, 'memory-extract-v1', ?, 'legacy', "
        "'old error', NULL)",
        ("j1", "p1", "s1", "t1", stamp),
    )
    conn.execute(
        "INSERT INTO memory_job_projection (job_id, memory_id, projected_field, "
        "projected_text) VALUES ('j1', 'm1', 'interests', 'cricket')"
    )
    conn.execute(
        "INSERT INTO memory_call (call_id, reserved_at) VALUES ('c1', ?)", (stamp,)
    )
    conn.commit()
    conn.close()

    migrated = SqliteTutorStore(path)
    assert migrated._conn.execute("PRAGMA user_version").fetchone()[0] == 9
    assert migrated._conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert migrated._conn.execute("SELECT COUNT(*) FROM student_memory").fetchone()[0] == 8
    assert migrated._conn.execute(
        "SELECT COUNT(*) FROM student_memory WHERE created_by = 'user' AND status = 'active'"
    ).fetchone()[0] == 7
    matching = migrated._conn.execute(
        "SELECT created_by, status, confidence, source_turn_id, domain, domain_source "
        "FROM student_memory WHERE memory_id = 'm1'"
    ).fetchone()
    assert tuple(matching) == ("user", "active", 1.0, None, "sports", "lexicon")
    note = migrated._conn.execute(
        "SELECT created_by, status, kind FROM student_memory WHERE memory_id = 'm2'"
    ).fetchone()
    assert tuple(note) == ("user", "active", "difficulty")
    job = migrated._conn.execute(
        "SELECT job_id, profile_id, turn_id, status, attempts, prompt_version, created_at "
        "FROM memory_extraction_job"
    ).fetchone()
    assert tuple(job) == ("j1", "p1", "t1", "pending", 2, "memory-extract-v1", stamp)
    tables = {
        row["name"] for row in migrated._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "memory_call" not in tables and "memory_job_projection" not in tables
    columns = {
        row["name"] for row in migrated._conn.execute("PRAGMA table_info(student_memory)")
    }
    assert not columns.intersection({"projected_text", "projected_field", "evidence_quote"})
    assert {"domain", "domain_source", "evidence_count", "source_turn_id"} <= columns
    before = tuple(
        tuple(row) for row in migrated._conn.execute(
            "SELECT memory_id, profile_id, kind, norm_key, value, status, created_by "
            "FROM student_memory ORDER BY memory_id"
        )
    )
    migrated.close()

    reopened = SqliteTutorStore(path)
    after = tuple(
        tuple(row) for row in reopened._conn.execute(
            "SELECT memory_id, profile_id, kind, norm_key, value, status, created_by "
            "FROM student_memory ORDER BY memory_id"
        )
    )
    assert after == before
    assert reopened.profile("p1").interests
    reopened.close()
