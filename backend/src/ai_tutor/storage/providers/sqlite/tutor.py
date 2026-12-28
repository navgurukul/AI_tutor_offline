"""Profiles, sessions and turns in their own SQLite database (data/tutor.db).

Separate from the library database: a student's conversations and the indexed books have
different lifetimes, and either can be reset without touching the other.

The schema is versioned with PRAGMA user_version. Each migration runs once, in order, inside
one transaction; a database written by a newer backend is refused rather than damaged.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any, cast

from ai_tutor.common.errors import (
    AttemptNotFound,
    ProfileNameTaken,
    ProfileNotFound,
    SessionNotFound,
    StorageUnavailable,
    TurnNotFound,
)
from ai_tutor.common.ids import new_id
from ai_tutor.common.logs import log_event
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.memory.domains import (
    DOMAIN_CODES,
    classify_memory_domain,
    normalize_profile_value,
)
from ai_tutor.tutor.memory.validator import difficulty_topic
from ai_tutor.telemetry import hooks
from ai_tutor.tutor.memory.models import (
    JobStatus,
    MemoryCandidate,
    MemoryDomainClassification,
    MemoryExtractionJob,
    MemoryKind,
    MemoryRecord,
)
from ai_tutor.tutor.records import (
    ATTEMPT_NOT_FOUND,
    NAME_TAKEN,
    PROFILE_NOT_FOUND,
    SESSION_NOT_FOUND,
    TITLE_MAX_CHARS,
    TURN_NOT_FOUND,
    UNSET,
    ExplainStyle,
    INTEREST_MAX_CHARS,
    MAX_INTERESTS,
    MAX_NOTES,
    NOTE_MAX_CHARS,
    Page,
    PastTurn,
    PracticeAttempt,
    PrivacyAnswer,
    SelfCheck,
    Session,
    StudentProfile,
    Unset,
    now,
)

logger = logging.getLogger(__name__)

_MIGRATIONS: tuple[str, ...] = (
    # 1: profiles, sessions, turns
    """
    CREATE TABLE profiles (
        profile_id   TEXT PRIMARY KEY,
        name         TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(name) BETWEEN 1 AND 40),
        class_level  INTEGER NOT NULL CHECK (class_level BETWEEN 6 AND 12),
        avatar       TEXT,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    );

    CREATE TABLE sessions (
        session_id   TEXT PRIMARY KEY,
        profile_id   TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        class_level  INTEGER NOT NULL CHECK (class_level BETWEEN 6 AND 12),
        subject      TEXT,
        language     TEXT NOT NULL DEFAULT 'en-IN',
        title        TEXT,
        turn_count   INTEGER NOT NULL DEFAULT 0 CHECK (turn_count >= 0),
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    );
    CREATE INDEX idx_sessions_profile_updated ON sessions(profile_id, updated_at DESC);

    CREATE TABLE turns (
        turn_id            TEXT PRIMARY KEY,
        session_id         TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
        profile_id         TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        seq                INTEGER NOT NULL CHECK (seq >= 1),
        question           TEXT NOT NULL,
        input_mode         TEXT NOT NULL CHECK (input_mode IN ('text', 'voice')),
        subject            TEXT,
        class_level        INTEGER NOT NULL CHECK (class_level BETWEEN 6 AND 12),
        status             TEXT NOT NULL
                           CHECK (status IN ('streaming', 'completed', 'cancelled', 'failed')),
        answer             TEXT,
        finish_reason      TEXT CHECK (finish_reason IN ('stop', 'length')),
        error_code         TEXT,
        sources            TEXT NOT NULL DEFAULT '[]',
        model              TEXT NOT NULL,
        prompt_tokens      INTEGER,
        completion_tokens  INTEGER,
        retrieval_ms       INTEGER,
        prefill_ms         INTEGER,
        ttft_ms            INTEGER,
        total_ms           INTEGER,
        created_at         TEXT NOT NULL,
        completed_at       TEXT,
        UNIQUE (session_id, seq)
    );
    CREATE INDEX idx_turns_profile_created ON turns(profile_id, created_at);
    """,
    # 2: what the student told the tutor when it first met them
    """
    ALTER TABLE profiles ADD COLUMN interests TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE profiles ADD COLUMN explain_style TEXT
        CHECK (explain_style IN ('short', 'steps'));
    ALTER TABLE profiles ADD COLUMN onboarded_at TEXT;
    """,
    # 3: the student's answers to practice questions, apart from the conversation
    """
    CREATE TABLE practice_attempts (
        attempt_id   TEXT PRIMARY KEY,
        profile_id   TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        session_id   TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
        turn_id      TEXT NOT NULL REFERENCES turns(turn_id) ON DELETE CASCADE,
        question     TEXT NOT NULL,
        reply        TEXT NOT NULL,
        outcome      TEXT NOT NULL CHECK (outcome IN ('right', 'shown')),
        attempt      INTEGER NOT NULL CHECK (attempt >= 1),
        self_check   TEXT CHECK (self_check IN ('got_it', 'missed')),
        created_at   TEXT NOT NULL,
        updated_at   TEXT,
        UNIQUE (turn_id, attempt)
    );
    CREATE INDEX idx_attempts_profile_created ON practice_attempts(profile_id, created_at);
    """,
    # 4: the curriculum concept of each turn and attempt. concept_progress and the practice item
    # columns are no longer written (practice questions are the model's), but stay: migrations
    # that ran on students' laptops are never changed.
    """
    ALTER TABLE turns ADD COLUMN concept_id TEXT;
    ALTER TABLE turns ADD COLUMN practice_item_id TEXT;
    ALTER TABLE practice_attempts ADD COLUMN concept_id TEXT;
    ALTER TABLE practice_attempts ADD COLUMN item_id TEXT;
    CREATE TABLE concept_progress (
        profile_id    TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        concept_id    TEXT NOT NULL,
        taught        INTEGER NOT NULL DEFAULT 0,
        proved_right  INTEGER NOT NULL DEFAULT 0,
        had_it        INTEGER NOT NULL DEFAULT 0,
        missed        INTEGER NOT NULL DEFAULT 0,
        updated_at    TEXT NOT NULL,
        PRIMARY KEY (profile_id, concept_id)
    );
    """,
    # 5: study notes the online tutor learned from the student's own words
    """
    ALTER TABLE profiles ADD COLUMN notes TEXT NOT NULL DEFAULT '[]';
    """,
    # 6: personalization preferences
    """
    ALTER TABLE profiles ADD COLUMN hobbies TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE profiles ADD COLUMN favourite_games TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE profiles ADD COLUMN movie_preferences TEXT NOT NULL DEFAULT '[]';
    """,
    # 7: persistent, profile-scoped memories extracted from chat.
    # Rollback: DROP INDEX IF EXISTS idx_memory_job_status; DROP INDEX IF EXISTS
    # idx_student_memory_profile_status; DROP TABLE IF EXISTS memory_extraction_job;
    # DROP TABLE IF EXISTS student_memory;
    """
    CREATE TABLE IF NOT EXISTS student_memory (
        memory_id       TEXT PRIMARY KEY,
        profile_id      TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        kind            TEXT NOT NULL CHECK (kind IN
                        ('interest','preference','goal','strength','difficulty','activity','event')),
        norm_key        TEXT NOT NULL,
        value           TEXT NOT NULL,
        persistence     TEXT NOT NULL CHECK (persistence IN ('persistent','temporary')),
        status          TEXT NOT NULL DEFAULT 'candidate'
                        CHECK (status IN ('candidate','active','expired','deleted')),
        confidence      REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
        evidence_count  INTEGER NOT NULL DEFAULT 1 CHECK (evidence_count >= 1),
        source_turn_id  TEXT REFERENCES turns(turn_id) ON DELETE SET NULL,
        evidence_quote  TEXT,
        first_seen_at   TEXT NOT NULL,
        last_seen_at    TEXT NOT NULL,
        expires_at      TEXT,
        created_by      TEXT NOT NULL DEFAULT 'llm'
                        CHECK (created_by IN ('llm','rule','user')),
        UNIQUE (profile_id, kind, norm_key)
    );
    CREATE INDEX IF NOT EXISTS idx_student_memory_profile_status
        ON student_memory (profile_id, status, kind);

    CREATE TABLE IF NOT EXISTS memory_extraction_job (
        job_id          TEXT PRIMARY KEY,
        profile_id      TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        session_id      TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
        turn_id         TEXT NOT NULL UNIQUE REFERENCES turns(turn_id) ON DELETE CASCADE,
        trigger          TEXT NOT NULL DEFAULT 'gate' CHECK (trigger IN ('gate','sweep')),
        status           TEXT NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending','done','failed','skipped')),
        attempts         INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        prompt_version   TEXT,
        model            TEXT,
        error            TEXT,
        created_at       TEXT NOT NULL,
        finished_at      TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_memory_job_status
        ON memory_extraction_job (status, created_at);
    """,
    # 8: profile projections, durable per-job results, and local extraction call budgets.
    # Rollback: DROP TABLE memory_job_projection; DROP TABLE memory_call; rebuild
    # student_memory without projected_text and projected_field on SQLite versions that
    # cannot drop columns.
    """
    ALTER TABLE student_memory ADD COLUMN projected_text TEXT;
    ALTER TABLE student_memory ADD COLUMN projected_field TEXT
        CHECK (projected_field IN ('interests', 'notes'));

    CREATE TABLE memory_job_projection (
        job_id          TEXT NOT NULL REFERENCES memory_extraction_job(job_id) ON DELETE CASCADE,
        memory_id       TEXT NOT NULL REFERENCES student_memory(memory_id) ON DELETE CASCADE,
        projected_field TEXT NOT NULL CHECK (projected_field IN ('interests', 'notes')),
        projected_text  TEXT NOT NULL,
        PRIMARY KEY (job_id, memory_id)
    );
    CREATE INDEX idx_memory_job_projection_memory
        ON memory_job_projection (memory_id);

    CREATE TABLE memory_call (
        call_id         TEXT PRIMARY KEY,
        reserved_at     TEXT NOT NULL
    );
    CREATE INDEX idx_memory_call_reserved_at ON memory_call (reserved_at);
    """,
    # 9: unify profile values and memory. Rollback: first call
    # regenerate_legacy_profile_fields(); then rebuild v8 student_memory and
    # memory_extraction_job, recreate idx_student_memory_profile_status,
    # idx_memory_job_status, and idx_memory_job_projection_memory, and recreate
    # memory_job_projection and memory_call with idx_memory_call_reserved_at empty.
    # memory_job_projection and memory_call are bookkeeping only; their rows are discarded.
    # Drop memory_domain, idx_student_memory_profile_domain_status, and
    # idx_memory_job_created_at when rolling back.
    """
    CREATE TABLE memory_domain (
        code    TEXT PRIMARY KEY,
        label   TEXT NOT NULL,
        active  INTEGER NOT NULL DEFAULT 1
    );
    INSERT INTO memory_domain (code, label) VALUES
        ('sports', 'Sports'),
        ('movies_tv', 'Movies and TV'),
        ('music', 'Music'),
        ('gaming', 'Gaming'),
        ('books_reading', 'Books and reading'),
        ('art_creative', 'Art and creative activities'),
        ('science_tech', 'Science and technology'),
        ('coding_computers', 'Coding and computers'),
        ('food_cooking', 'Food and cooking'),
        ('travel_places', 'Travel and places'),
        ('animals_nature', 'Animals and nature'),
        ('fashion', 'Fashion'),
        ('vehicles', 'Vehicles'),
        ('online_media', 'Online media'),
        ('academics', 'Academics'),
        ('learning_preferences', 'Learning preferences'),
        ('other', 'Other'),
        ('unclassified', 'Unclassified');

    DROP TABLE memory_job_projection;
    DROP TABLE memory_call;
    DROP INDEX IF EXISTS idx_memory_job_projection_memory;
    DROP INDEX IF EXISTS idx_memory_call_reserved_at;

    CREATE TABLE memory_v9_profile_items (
        profile_id     TEXT NOT NULL,
        kind           TEXT NOT NULL,
        norm_key       TEXT NOT NULL,
        value          TEXT NOT NULL,
        domain         TEXT NOT NULL,
        domain_source  TEXT NOT NULL,
        PRIMARY KEY (profile_id, kind, norm_key)
    );
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT p.profile_id, 'interest', memory_profile_normalize(item.value), trim(item.value),
           'gaming', 'user'
    FROM profiles p, json_each(
        CASE WHEN json_valid(p.favourite_games) THEN p.favourite_games ELSE '[]' END
    ) AS item
    WHERE trim(item.value) != '';
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT p.profile_id, 'interest', memory_profile_normalize(item.value), trim(item.value),
           'movies_tv', 'user'
    FROM profiles p, json_each(
        CASE WHEN json_valid(p.movie_preferences) THEN p.movie_preferences ELSE '[]' END
    ) AS item
    WHERE trim(item.value) != '';
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT p.profile_id, 'interest', memory_profile_normalize(item.value), trim(item.value),
           memory_domain_for('interest', memory_profile_normalize(item.value), trim(item.value), ''),
           memory_domain_source_for('interest', memory_profile_normalize(item.value), trim(item.value), '')
    FROM profiles p, json_each(
        CASE WHEN json_valid(p.interests) THEN p.interests ELSE '[]' END
    ) AS item
    WHERE trim(item.value) != '';
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT p.profile_id, 'interest', memory_profile_normalize(item.value), trim(item.value),
           memory_domain_for('interest', memory_profile_normalize(item.value), trim(item.value), ''),
           memory_domain_source_for('interest', memory_profile_normalize(item.value), trim(item.value), '')
    FROM profiles p, json_each(
        CASE WHEN json_valid(p.hobbies) THEN p.hobbies ELSE '[]' END
    ) AS item
    WHERE trim(item.value) != '';
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT p.profile_id, 'note', memory_profile_normalize(item.value), trim(item.value),
           memory_domain_for('note', memory_profile_normalize(item.value), trim(item.value), ''),
           memory_domain_source_for('note', memory_profile_normalize(item.value), trim(item.value), '')
    FROM profiles p, json_each(
        CASE WHEN json_valid(p.notes) THEN p.notes ELSE '[]' END
    ) AS item
    WHERE trim(item.value) != '';
    INSERT OR IGNORE INTO memory_v9_profile_items
        (profile_id, kind, norm_key, value, domain, domain_source)
    SELECT profile_id, 'preference', 'explain_style', explain_style,
           'learning_preferences', 'user'
    FROM profiles WHERE explain_style IS NOT NULL AND trim(explain_style) != '';

    CREATE TABLE student_memory_v9 (
        memory_id       TEXT PRIMARY KEY,
        profile_id      TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        kind            TEXT NOT NULL CHECK (kind IN
                        ('interest','preference','goal','strength','difficulty','activity','event','note')),
        norm_key        TEXT NOT NULL,
        value           TEXT NOT NULL,
        persistence     TEXT NOT NULL CHECK (persistence IN ('persistent','temporary')),
        status          TEXT NOT NULL DEFAULT 'candidate'
                        CHECK (status IN ('candidate','active','expired','deleted')),
        confidence      REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
        domain          TEXT NOT NULL DEFAULT 'unclassified'
                        REFERENCES memory_domain(code),
        domain_source   TEXT NOT NULL DEFAULT 'unclassified'
                        CHECK (domain_source IN ('lexicon','llm','user','unclassified')),
        evidence_count  INTEGER NOT NULL DEFAULT 1 CHECK (evidence_count >= 1),
        source_turn_id  TEXT REFERENCES turns(turn_id) ON DELETE SET NULL,
        first_seen_at   TEXT NOT NULL,
        last_seen_at    TEXT NOT NULL,
        expires_at      TEXT,
        created_by      TEXT NOT NULL DEFAULT 'llm'
                        CHECK (created_by IN ('llm','rule','user')),
        UNIQUE (profile_id, kind, norm_key)
    );
    INSERT INTO student_memory_v9 (
        memory_id, profile_id, kind, norm_key, value, persistence, status,
        confidence, domain, domain_source, evidence_count, source_turn_id,
        first_seen_at, last_seen_at, expires_at, created_by
    )
    SELECT memory_id, profile_id, kind, norm_key, value, persistence, status,
           confidence,
           memory_domain_for(kind, norm_key, value, COALESCE(projected_text, '')),
           memory_domain_source_for(kind, norm_key, value, COALESCE(projected_text, '')),
           evidence_count, source_turn_id, first_seen_at, last_seen_at, expires_at, created_by
    FROM student_memory;

    CREATE TEMP TABLE memory_v9_profile_matches AS
    SELECT old.memory_id, item.profile_id, item.kind, item.norm_key,
           item.value, item.domain, item.domain_source
    FROM student_memory old
    JOIN memory_v9_profile_items item
      ON item.profile_id = old.profile_id
     AND (
         item.kind = old.kind
         OR (
             item.kind = 'note'
             AND old.kind IN ('note','goal','difficulty','strength','preference')
             AND old.norm_key NOT IN ('explain_style','language')
         )
     )
     AND (
         memory_profile_normalize(old.projected_text) = item.norm_key
         OR memory_profile_normalize(old.norm_key) = item.norm_key
         OR memory_profile_normalize(old.value) = item.norm_key
     );

    UPDATE student_memory_v9
    SET value = (
            SELECT match.value FROM memory_v9_profile_matches match
            WHERE match.memory_id = student_memory_v9.memory_id LIMIT 1
        ),
        persistence = 'persistent',
        status = 'active',
        confidence = 1.0,
        domain = (
            SELECT match.domain FROM memory_v9_profile_matches match
            WHERE match.memory_id = student_memory_v9.memory_id LIMIT 1
        ),
        domain_source = (
            SELECT match.domain_source FROM memory_v9_profile_matches match
            WHERE match.memory_id = student_memory_v9.memory_id LIMIT 1
        ),
        source_turn_id = NULL,
        expires_at = NULL,
        created_by = 'user'
    WHERE memory_id IN (SELECT memory_id FROM memory_v9_profile_matches);

    INSERT OR IGNORE INTO student_memory_v9 (
        memory_id, profile_id, kind, norm_key, value, persistence, status,
        confidence, domain, domain_source, evidence_count, source_turn_id,
        first_seen_at, last_seen_at, expires_at, created_by
    )
    SELECT lower(hex(randomblob(16))), item.profile_id, item.kind, item.norm_key, item.value,
           'persistent', 'active', 1.0, item.domain, item.domain_source, 1, NULL,
           strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'),
           strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), NULL, 'user'
    FROM memory_v9_profile_items item
    WHERE NOT EXISTS (
        SELECT 1 FROM memory_v9_profile_matches match
        WHERE match.profile_id = item.profile_id
          AND match.kind = item.kind
          AND match.norm_key = item.norm_key
    );
    DROP TABLE memory_v9_profile_matches;
    DROP TABLE memory_v9_profile_items;

    DROP TABLE student_memory;
    ALTER TABLE student_memory_v9 RENAME TO student_memory;
    CREATE INDEX idx_student_memory_profile_domain_status
        ON student_memory (profile_id, domain, status);

    CREATE TABLE memory_extraction_job_v9 (
        job_id         TEXT PRIMARY KEY,
        profile_id     TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        turn_id        TEXT NOT NULL UNIQUE REFERENCES turns(turn_id) ON DELETE CASCADE,
        status         TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending','done','failed','skipped')),
        attempts       INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        prompt_version TEXT,
        created_at     TEXT NOT NULL
    );
    INSERT INTO memory_extraction_job_v9
        (job_id, profile_id, turn_id, status, attempts, prompt_version, created_at)
    SELECT job_id, profile_id, turn_id, status, attempts, prompt_version, created_at
    FROM memory_extraction_job;
    DROP TABLE memory_extraction_job;
    ALTER TABLE memory_extraction_job_v9 RENAME TO memory_extraction_job;
    CREATE INDEX idx_memory_job_status ON memory_extraction_job (status, created_at);
    CREATE INDEX idx_memory_job_created_at ON memory_extraction_job (created_at);
    PRAGMA foreign_key_check;
    """,
)

# Columns added outside the numbered migrations, each only when it is missing. Other branches
# number their own migrations from 2 (the learner profile, Hindi), so a numbered guardrail
# migration would collide with theirs when they merge; a check by name can't.
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    # How a guardrail changed a turn's answer (PastTurn.guardrail).
    ("turns", "guardrail", "TEXT"),
    # The chunk ids of the pages the answer cites, as JSON (PastTurn.cited); NULL: all of them.
    ("turns", "cited", "TEXT"),
    # Target practice card turn id when a turn explains a practice answer (PastTurn.practice_turn_id).
    ("turns", "practice_turn_id", "TEXT"),
    # The privacy points the student answered (StudentProfile.privacy): all three, or none.
    ("profiles", "privacy_version", "TEXT"),
    ("profiles", "privacy_choice", "TEXT"),
    ("profiles", "privacy_answered_at", "TEXT"),
)

_PROFILE_COLUMNS = (
    "profile_id, name, class_level, avatar, created_at, updated_at, onboarded_at, "
    "privacy_version, privacy_choice, privacy_answered_at"
)
_SESSION_COLUMNS = (
    "session_id, profile_id, class_level, subject, language, title, turn_count, "
    "created_at, updated_at"
)
_ATTEMPT_COLUMNS = (
    "attempt_id, profile_id, session_id, turn_id, question, reply, outcome, attempt, "
    "self_check, created_at, updated_at, concept_id, item_id"
)
_TURN_COLUMNS = (
    "turn_id, session_id, profile_id, seq, question, input_mode, subject, class_level, status, "
    "answer, finish_reason, error_code, sources, model, prompt_tokens, completion_tokens, "
    "retrieval_ms, prefill_ms, ttft_ms, total_ms, created_at, completed_at, concept_id, "
    "practice_item_id, guardrail, cited, practice_turn_id"
)


class SqliteTutorStore:
    """TutorStore on one SQLite connection, shared by threads behind a lock.

    `path` may be ":memory:" for tests.
    """

    def __init__(self, path: Path | str) -> None:
        self._lock = RLock()
        in_memory = str(path) == ":memory:"
        try:
            if not in_memory:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(path), check_same_thread=False, timeout=30, isolation_level=None
            )
        except (sqlite3.Error, OSError) as exc:
            raise StorageUnavailable(f"Cannot open the tutor database: {exc}") from exc
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.create_function(
                "memory_profile_normalize",
                1,
                lambda value: "" if value is None else normalize_profile_value(str(value)),
            )
            self._conn.create_function(
                "memory_domain_for",
                4,
                lambda kind, key, value, evidence: classify_memory_domain(
                    str(kind or ""),
                    str(key or ""),
                    str(value or ""),
                    str(evidence or ""),
                )[0],
            )
            self._conn.create_function(
                "memory_domain_source_for",
                4,
                lambda kind, key, value, evidence: classify_memory_domain(
                    str(kind or ""),
                    str(key or ""),
                    str(value or ""),
                    str(evidence or ""),
                )[1],
            )
            if not in_memory:
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")
            self._migrate()
            self._recover()
        except Exception:
            self._conn.close()
            raise

    # Setup

    def _migrate(self) -> None:
        with self._lock:
            try:
                version = cast(int, self._conn.execute("PRAGMA user_version").fetchone()[0])
                if version > len(_MIGRATIONS):
                    raise StorageUnavailable(
                        f"The tutor database is at schema version {version}, newer than this "
                        f"backend understands ({len(_MIGRATIONS)})."
                    )
                for number, script in enumerate(_MIGRATIONS[version:], start=version + 1):
                    self._conn.executescript(
                        f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;"
                    )
                    if number == 9:
                        violations = self._conn.execute("PRAGMA foreign_key_check").fetchall()
                        if violations:
                            raise sqlite3.IntegrityError(
                                f"Foreign key check failed after migration 9: {len(violations)} rows"
                            )
                    log_event(logger, "tutor_db.migrated", version=number)
                for table, column, kind in _ADDED_COLUMNS:
                    present = {
                        row[1] for row in self._conn.execute(f"PRAGMA table_info({table})")
                    }
                    if column not in present:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                        log_event(logger, "tutor_db.column_added", table=table, column=column)
            except sqlite3.Error as exc:
                if self._conn.in_transaction:
                    self._conn.rollback()
                raise StorageUnavailable(f"Cannot prepare the tutor database: {exc}") from exc

    def _recover(self) -> None:
        """A turn still streaming when the backend stopped will never finish: mark it failed."""
        with self._write() as conn:
            stale = conn.execute(
                "UPDATE turns SET status = 'failed', error_code = 'INTERRUPTED', "
                "completed_at = ? WHERE status = 'streaming'",
                (_iso(now()),),
            ).rowcount
        if stale:
            log_event(logger, "tutor_db.recovered", turns=stale, level=logging.WARNING)

    @contextmanager
    def _read(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
            except sqlite3.Error as exc:
                raise StorageUnavailable(f"Tutor storage failed: {exc}") from exc

    @contextmanager
    def _write(self) -> Generator[sqlite3.Connection]:
        """One transaction: committed if the block ends normally, rolled back otherwise."""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    yield self._conn
                except BaseException:
                    self._conn.rollback()
                    raise
                self._conn.commit()
            except sqlite3.Error as exc:
                raise StorageUnavailable(f"Tutor storage failed: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # Student memory

    def enqueue_memory_job(
        self, job: MemoryExtractionJob
    ) -> tuple[MemoryExtractionJob | None, bool]:
        with self._write() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO memory_extraction_job (
                    job_id, profile_id, turn_id, status, attempts, prompt_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                _memory_job_values(job),
            )
            row = conn.execute(
                "SELECT * FROM memory_extraction_job WHERE profile_id = ? AND turn_id = ?",
                (job.profile_id, job.turn_id),
            ).fetchone()
        return (None if row is None else _memory_job(row), cursor.rowcount == 1)

    def memory_job(self, profile_id: str, turn_id: str) -> MemoryExtractionJob | None:
        with self._read() as conn:
            row = conn.execute(
                "SELECT * FROM memory_extraction_job WHERE profile_id = ? AND turn_id = ?",
                (profile_id, turn_id),
            ).fetchone()
        return None if row is None else _memory_job(row)

    def memory_turn_completed(self, profile_id: str, session_id: str, turn_id: str) -> bool:
        with self._read() as conn:
            row = conn.execute(
                "SELECT 1 FROM turns WHERE profile_id = ? AND session_id = ? "
                "AND turn_id = ? AND status = 'completed'",
                (profile_id, session_id, turn_id),
            ).fetchone()
        return row is not None

    def pending_memory_jobs(self, limit: int = 20) -> list[MemoryExtractionJob]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT * FROM memory_extraction_job WHERE status = 'pending' "
                "ORDER BY created_at, job_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [_memory_job(row) for row in rows]

    def memory_job_context(
        self, profile_id: str, turn_id: str
    ) -> tuple[str, str, int] | None:
        with self._read() as conn:
            # Only what was asked, and answered, after the student agreed ("I'm in") is read.
            agreed_at = (
                "(SELECT privacy_answered_at FROM profiles "
                "WHERE profile_id = ? AND privacy_choice = 'agreed')"
            )
            current = conn.execute(
                f"SELECT question, seq, session_id, created_at >= {agreed_at} AS after "
                "FROM turns WHERE profile_id = ? AND turn_id = ? AND status = 'completed'",
                (profile_id, profile_id, turn_id),
            ).fetchone()
            if current is None:
                return None
            if not current["after"]:
                return "", "", current["seq"]
            previous = conn.execute(
                "SELECT answer FROM turns WHERE profile_id = ? AND session_id = ? "
                "AND seq < ? AND status = 'completed' AND answer IS NOT NULL "
                f"AND created_at >= {agreed_at} ORDER BY seq DESC LIMIT 1",
                (profile_id, current["session_id"], current["seq"], profile_id),
            ).fetchone()
        return (
            current["question"],
            "" if previous is None else previous["answer"],
            current["seq"],
        )

    def memory_sweep_context(
        self,
        profile_id: str,
        through_turn_id: str,
        *,
        limit: int = 20,
        online_model_prefix: str = "openai_compat:",
    ) -> tuple[tuple[str, str], ...]:
        if limit < 0:
            raise ValueError("The sweep-context limit cannot be negative.")
        if not online_model_prefix:
            raise ValueError("An online-model prefix is required for sweep context.")
        with self._read() as conn:
            current = conn.execute(
                "SELECT seq, session_id FROM turns "
                "WHERE profile_id = ? AND turn_id = ? AND status = 'completed'",
                (profile_id, through_turn_id),
            ).fetchone()
            if current is None:
                return ()
            rows = conn.execute(
                "SELECT turn_id, question FROM turns WHERE profile_id = ? AND session_id = ? "
                "AND seq <= ? AND status = 'completed' "
                "AND model LIKE ? "
                # Only what was asked after the student agreed (Privacy page, "I'm in").
                "AND created_at >= (SELECT privacy_answered_at FROM profiles "
                "WHERE profile_id = ? AND privacy_choice = 'agreed') "
                "ORDER BY seq DESC LIMIT ?",
                (
                    profile_id, current["session_id"], current["seq"],
                    f"{online_model_prefix}%", profile_id, limit,
                ),
            ).fetchall()
        return tuple((row["turn_id"], row["question"]) for row in reversed(rows))

    def memory_chat_questions(self, profile_id: str, turn_id: str) -> tuple[str, ...]:
        """The questions of the turn's chat up to and including it, oldest first."""
        with self._read() as conn:
            rows = conn.execute(
                "SELECT asked.question FROM turns AS current JOIN turns AS asked "
                "ON asked.session_id = current.session_id AND asked.seq <= current.seq "
                "WHERE current.profile_id = ? AND current.turn_id = ? ORDER BY asked.seq",
                (profile_id, turn_id),
            ).fetchall()
        return tuple(row["question"] for row in rows)

    def memory_keys(self, profile_id: str, *, now: datetime) -> tuple[str, ...]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT norm_key FROM student_memory WHERE profile_id = ? "
                "AND status IN ('candidate','active','deleted') "
                "AND (expires_at IS NULL OR expires_at > ?) "
                "ORDER BY last_seen_at DESC, memory_id LIMIT 100",
                (profile_id, _iso(now)),
            ).fetchall()
        return tuple(row["norm_key"] for row in rows)

    def unclassified_memories(
        self, profile_id: str, *, limit: int, now: datetime
    ) -> tuple[tuple[str, str], ...]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT memory_id, value FROM student_memory "
                "WHERE profile_id = ? AND domain = 'unclassified' "
                "AND domain_source = 'unclassified' AND status = 'active' "
                "AND persistence = 'persistent' AND created_by = 'llm' "
                "AND (expires_at IS NULL OR expires_at > ?) "
                "ORDER BY first_seen_at, memory_id LIMIT ?",
                (profile_id, _iso(now), limit),
            ).fetchall()
        return tuple((row["memory_id"], row["value"]) for row in rows)

    def project_memory_job(
        self,
        profile_id: str,
        turn_id: str,
        candidate_sources: Sequence[tuple[MemoryCandidate, str]],
        domain_classifications: Sequence[MemoryDomainClassification],
        *,
        attempts: int,
        now: datetime,
        prompt_version: str,
    ) -> int:
        accepted = 0
        with self._write() as conn:
            job = conn.execute(
                "SELECT status FROM memory_extraction_job "
                "WHERE profile_id = ? AND turn_id = ?",
                (profile_id, turn_id),
            ).fetchone()
            if job is None or job["status"] != "pending":
                return 0
            for candidate, source_turn_id in candidate_sources:
                accepted += _upsert_memory_candidates(
                    conn, profile_id, source_turn_id, (candidate,), now
                )
            for classification in domain_classifications:
                if classification.domain not in DOMAIN_CODES - {"unclassified"}:
                    continue
                conn.execute(
                    "UPDATE student_memory SET domain = ?, domain_source = 'llm' "
                    "WHERE profile_id = ? AND memory_id = ? AND domain = 'unclassified' "
                    "AND domain_source = 'unclassified' AND status = 'active' "
                    "AND persistence = 'persistent' AND created_by = 'llm' "
                    "AND (expires_at IS NULL OR expires_at > ?)",
                    (
                        classification.domain, profile_id, classification.memory_id,
                        _iso(now),
                    ),
                )
            conn.execute(
                "UPDATE memory_extraction_job SET status = 'done', attempts = ?, "
                "prompt_version = ? WHERE profile_id = ? AND turn_id = ? "
                "AND status = 'pending'",
                (attempts, prompt_version, profile_id, turn_id),
            )
        return accepted

    def learned_memories_for_turn(
        self, profile_id: str, turn_id: str, *, now: datetime
    ) -> tuple[tuple[MemoryKind, str], ...]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT kind, value FROM student_memory WHERE profile_id = ? "
                "AND source_turn_id = ? AND status = 'active' AND created_by = 'llm' "
                "AND persistence = 'persistent' "
                "AND kind IN ('interest','note','goal','difficulty','strength','preference') "
                "AND (kind != 'preference' OR norm_key NOT IN ('explain_style','language')) "
                "AND (expires_at IS NULL OR expires_at > ?) "
                "ORDER BY first_seen_at, memory_id",
                (profile_id, turn_id, _iso(now)),
            ).fetchall()
        return tuple((cast(MemoryKind, row["kind"]), row["value"]) for row in rows)

    def memory_domains(self) -> tuple[tuple[str, str], ...]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT code, label FROM memory_domain WHERE active = 1 ORDER BY code"
            ).fetchall()
        return tuple((row["code"], row["label"]) for row in rows)

    def fail_memory_job(
        self,
        profile_id: str,
        turn_id: str,
        *,
        attempts: int,
        status: JobStatus,
        prompt_version: str,
    ) -> None:
        with self._write() as conn:
            conn.execute(
                "UPDATE memory_extraction_job SET attempts = ?, status = ?, prompt_version = ? "
                "WHERE profile_id = ? AND turn_id = ? AND status = 'pending'",
                (attempts, status, prompt_version, profile_id, turn_id),
            )

    def begin_memory_attempt(
        self, profile_id: str, turn_id: str, attempts: int
    ) -> bool:
        with self._write() as conn:
            cursor = conn.execute(
                "UPDATE memory_extraction_job SET attempts = ? "
                "WHERE profile_id = ? AND turn_id = ? AND status = 'pending' "
                "AND attempts = ?",
                (attempts, profile_id, turn_id, attempts - 1),
            )
        return cursor.rowcount == 1

    def memory_attempts_between(self, start: datetime, end: datetime) -> int:
        with self._read() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM memory_extraction_job "
                "WHERE created_at >= ? AND created_at < ?",
                (_iso(start), _iso(end)),
            ).fetchone()
        return int(row[0])

    def expire_due_memories(self, now: datetime) -> int:
        with self._write() as conn:
            return conn.execute(
                "UPDATE student_memory SET status = 'expired' "
                "WHERE status IN ('candidate', 'active') AND expires_at IS NOT NULL "
                "AND expires_at <= ?",
                (_iso(now),),
            ).rowcount

    def profile_memories(self, profile_id: str, *, now: datetime) -> list[MemoryRecord]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT m.* FROM student_memory m JOIN memory_domain d ON d.code = m.domain "
                "WHERE m.profile_id = ? AND m.status = 'active' "
                "AND m.persistence = 'persistent' AND d.active = 1 "
                "AND (m.expires_at IS NULL OR m.expires_at > ?) "
                "ORDER BY m.first_seen_at, m.memory_id",
                (profile_id, _iso(now)),
            ).fetchall()
        return [_memory_record(row) for row in rows]

    def list_by_domain(
        self,
        profile_id: str,
        domain: str,
        *,
        status: str = "active",
        now: datetime,
    ) -> list[MemoryRecord]:
        with self._read() as conn:
            active_domain = conn.execute(
                "SELECT 1 FROM memory_domain WHERE code = ? AND active = 1", (domain,)
            ).fetchone()
            if active_domain is None:
                raise ValueError(f"Unknown or inactive memory domain: {domain}")
            rows = conn.execute(
                "SELECT m.* FROM student_memory m JOIN memory_domain d ON d.code = m.domain "
                "WHERE m.profile_id = ? AND m.domain = ? AND m.status = ? "
                "AND d.active = 1 AND (m.expires_at IS NULL OR m.expires_at > ?) "
                "ORDER BY m.first_seen_at, m.memory_id",
                (profile_id, domain, status, _iso(now)),
            ).fetchall()
        return [_memory_record(row) for row in rows]

    # Profiles

    def add_profile(self, profile: StudentProfile) -> None:
        with self._write() as conn:
            try:
                conn.execute(
                    f"INSERT INTO profiles ({_PROFILE_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        profile.profile_id, profile.name, profile.class_level, profile.avatar,
                        _iso(profile.created_at), _iso(profile.updated_at),
                        _iso_or_none(profile.onboarded_at),
                        *_privacy_values(profile.privacy),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise _name_taken(exc) from exc
            for value in profile.favourite_games:
                _write_manual_profile_memory(
                    conn, profile.profile_id, "interest", value, "gaming", "user",
                    profile.created_at,
                )
            for value in profile.movie_preferences:
                _write_manual_profile_memory(
                    conn, profile.profile_id, "interest", value, "movies_tv", "user",
                    profile.created_at,
                )
            for value in (*profile.interests, *profile.hobbies):
                domain, domain_source = classify_memory_domain(
                    "interest", normalize_profile_value(value), value
                )
                _write_manual_profile_memory(
                    conn, profile.profile_id, "interest", value, domain, domain_source,
                    profile.created_at,
                )
            for value in profile.notes:
                domain, domain_source = classify_memory_domain(
                    "note", normalize_profile_value(value), value
                )
                _write_manual_profile_memory(
                    conn, profile.profile_id, "note", value, domain, domain_source,
                    profile.created_at,
                )
            if profile.explain_style is not None:
                _write_manual_profile_memory(
                    conn, profile.profile_id, "preference", str(profile.explain_style),
                    "learning_preferences", "user", profile.created_at,
                    norm_key="explain_style",
                )

    def profile(self, profile_id: str) -> StudentProfile:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone()
            if row is None:
                raise ProfileNotFound(*PROFILE_NOT_FOUND)
            return self._profile_with_memory(conn, row)

    def profile_for_prompt(self, profile_id: str) -> StudentProfile:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone()
            if row is None:
                raise ProfileNotFound(*PROFILE_NOT_FOUND)
            # Everything the student told the tutor, typed into the profile or learned from
            # their own words in chat (validated, active, persistent), newest kept when long.
            # Newest first (last mentioned): the tutor tries the student's latest interests
            # first, and still takes an older one when it fits the topic better.
            profile = _profile(row)
            records = sorted(
                _prompt_memories(_profile_memories_conn(conn, profile.profile_id, now())),
                key=lambda r: (r.last_seen_at, r.first_seen_at, r.memory_id),
                reverse=True,
            )
            hooks.profile_memories([(r.memory_id, r.value) for r in records])  # telemetry-hook
            interests, games, movies, _, style = _profile_values(records)
            return replace(
                profile,
                interests=interests,
                hobbies=(),
                favourite_games=games,
                movie_preferences=movies,
                explain_style=cast(ExplainStyle | None, style),
                notes=_unique_values(
                    r.value for r in records
                    if r.kind == "note"
                    or (r.kind == "preference" and r.norm_key not in {"explain_style", "language"})
                ),
                goals=_unique_values(r.value for r in records if r.kind == "goal"),
                strengths=_unique_values(r.value for r in records if r.kind == "strength"),
                difficulties=_unique_values(_difficulties(records, now())),
                recent_interests=_unique_values(r.value for r in records if r.kind == "interest"),
            )

    def profiles(self, limit: int, offset: int) -> Page[StudentProfile]:
        with self._read() as conn:
            rows = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles "
                "ORDER BY created_at, profile_id LIMIT ? OFFSET ?",
                (limit + 1, offset),
            ).fetchall()
            return _page([self._profile_with_memory(conn, row) for row in rows], limit)

    def _profile_with_memory(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        created_by: str | None = None,
    ) -> StudentProfile:
        profile = _profile(row)
        moment = now()
        records = _profile_memories_conn(
            conn, profile.profile_id, moment, created_by=created_by
        )
        interests, games, movies, notes, style = _profile_values(records)
        return replace(
            profile,
            interests=interests,
            hobbies=(),
            favourite_games=games,
            movie_preferences=movies,
            explain_style=cast(ExplainStyle | None, style),
            notes=notes,
        )

    def regenerate_legacy_profile_fields(self) -> int:
        """Rebuild frozen profile columns before rolling the application back to v8."""
        with self._write() as conn:
            rows = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles ORDER BY profile_id"
            ).fetchall()
            for row in rows:
                profile = self._profile_with_memory(conn, row)
                conn.execute(
                    "UPDATE profiles SET interests = ?, explain_style = ?, notes = ?, "
                    "hobbies = ?, favourite_games = ?, movie_preferences = ? "
                    "WHERE profile_id = ?",
                    (
                        json.dumps(list(profile.interests[:MAX_INTERESTS]), ensure_ascii=False),
                        profile.explain_style,
                        json.dumps(list(profile.notes[:MAX_NOTES]), ensure_ascii=False),
                        "[]",
                        json.dumps(list(profile.favourite_games[:MAX_INTERESTS]), ensure_ascii=False),
                        json.dumps(list(profile.movie_preferences[:MAX_INTERESTS]), ensure_ascii=False),
                        profile.profile_id,
                    ),
                )
        return len(rows)

    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | Unset = UNSET,
        class_level: int | Unset = UNSET,
        avatar: str | None | Unset = UNSET,
        interests: tuple[str, ...] | Unset = UNSET,
        explain_style: ExplainStyle | None | Unset = UNSET,
        onboarded_at: datetime | None | Unset = UNSET,
        notes: tuple[str, ...] | Unset = UNSET,
        hobbies: tuple[str, ...] | Unset = UNSET,
        favourite_games: tuple[str, ...] | Unset = UNSET,
        movie_preferences: tuple[str, ...] | Unset = UNSET,
        updated_at: datetime,
    ) -> StudentProfile:
        changes = _changes(
            name=name,
            class_level=class_level,
            avatar=avatar,
            onboarded_at=(
                onboarded_at if isinstance(onboarded_at, Unset) else _iso_or_none(onboarded_at)
            ),
        )
        with self._write() as conn:
            try:
                profile_row = conn.execute(
                    f"SELECT {_PROFILE_COLUMNS} FROM profiles WHERE profile_id = ?",
                    (profile_id,),
                ).fetchone()
                if profile_row is None:
                    raise ProfileNotFound(*PROFILE_NOT_FOUND)
                previous = self._profile_with_memory(conn, profile_row)
                if not isinstance(interests, Unset) or not isinstance(hobbies, Unset):
                    if not isinstance(interests, Unset) and not isinstance(hobbies, Unset):
                        next_interests = tuple(dict.fromkeys((*interests, *hobbies)))
                    elif not isinstance(interests, Unset):
                        next_interests = interests
                    else:
                        next_interests = tuple(
                            dict.fromkeys(
                                (*previous.interests, *cast(tuple[str, ...], hobbies))
                            )
                        )
                    _sync_profile_memory_list(
                        conn, profile_id, "interest", previous.interests,
                        next_interests, updated_at, domain_filter="interests",
                    )
                if not isinstance(favourite_games, Unset):
                    _sync_profile_memory_list(
                        conn, profile_id, "interest",
                        previous.favourite_games, favourite_games,
                        updated_at, domain_filter="gaming", forced_domain="gaming",
                    )
                if not isinstance(movie_preferences, Unset):
                    _sync_profile_memory_list(
                        conn, profile_id, "interest",
                        previous.movie_preferences, movie_preferences,
                        updated_at, domain_filter="movies_tv", forced_domain="movies_tv",
                    )
                if not isinstance(notes, Unset):
                    _sync_profile_memory_list(
                        conn, profile_id, "note", previous.notes, notes,
                        updated_at, domain_filter="notes",
                    )
                if not isinstance(explain_style, Unset):
                    if explain_style is None:
                        conn.execute(
                            "UPDATE student_memory SET status = 'deleted', last_seen_at = ? "
                            "WHERE profile_id = ? AND kind = 'preference' "
                            "AND norm_key = 'explain_style' AND status = 'active'",
                            (_iso(updated_at), profile_id),
                        )
                    else:
                        _write_manual_profile_memory(
                            conn, profile_id, "preference", str(explain_style),
                            "learning_preferences", "user", updated_at,
                            norm_key="explain_style",
                        )
                updated = _update(
                    conn, "profiles", changes, updated_at,
                    "profile_id = ?", (profile_id,),
                )
            except sqlite3.IntegrityError as exc:
                raise _name_taken(exc) from exc
            if not updated:
                raise ProfileNotFound(*PROFILE_NOT_FOUND)
        return self.profile(profile_id)

    def set_privacy(self, profile_id: str, answer: PrivacyAnswer) -> StudentProfile:
        changes = dict(zip(_PRIVACY_FIELDS, _privacy_values(answer), strict=True))
        with self._write() as conn:
            if not _update(
                conn, "profiles", changes, answer.answered_at, "profile_id = ?", (profile_id,)
            ):
                raise ProfileNotFound(*PROFILE_NOT_FOUND)
        return self.profile(profile_id)

    def delete_profile(self, profile_id: str) -> None:
        with self._write() as conn:
            if not conn.execute(
                "DELETE FROM profiles WHERE profile_id = ?", (profile_id,)
            ).rowcount:
                raise ProfileNotFound(*PROFILE_NOT_FOUND)

    # Sessions

    def add_session(self, session: Session) -> None:
        with self._write() as conn:
            self._require_profile(conn, session.profile_id)
            conn.execute(
                f"INSERT INTO sessions ({_SESSION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session.session_id, session.profile_id, session.class_level,
                    session.subject, session.language, session.title, session.turn_count,
                    _iso(session.created_at), _iso(session.updated_at),
                ),
            )

    def session(self, profile_id: str, session_id: str) -> Session:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE session_id = ? AND profile_id = ?",
                (session_id, profile_id),
            ).fetchone()
            if row is None:
                self._require_profile(conn, profile_id)
                raise SessionNotFound(*SESSION_NOT_FOUND)
        return _session(row)

    def sessions(self, profile_id: str, limit: int, offset: int) -> Page[Session]:
        with self._read() as conn:
            self._require_profile(conn, profile_id)
            rows = conn.execute(
                f"SELECT {_SESSION_COLUMNS} FROM sessions WHERE profile_id = ? "
                "ORDER BY updated_at DESC, session_id DESC LIMIT ? OFFSET ?",
                (profile_id, limit + 1, offset),
            ).fetchall()
        return _page([_session(row) for row in rows], limit)

    def update_session(
        self,
        profile_id: str,
        session_id: str,
        *,
        subject: str | None | Unset = UNSET,
        title: str | None | Unset = UNSET,
        updated_at: datetime,
    ) -> Session:
        changes = _changes(subject=subject, title=title)
        with self._write() as conn:
            if not _update(
                conn, "sessions", changes, updated_at,
                "session_id = ? AND profile_id = ?", (session_id, profile_id),
            ):
                self._require_profile(conn, profile_id)
                raise SessionNotFound(*SESSION_NOT_FOUND)
        return self.session(profile_id, session_id)

    def delete_session(self, profile_id: str, session_id: str) -> None:
        with self._write() as conn:
            if not conn.execute(
                "DELETE FROM sessions WHERE session_id = ? AND profile_id = ?",
                (session_id, profile_id),
            ).rowcount:
                self._require_profile(conn, profile_id)
                raise SessionNotFound(*SESSION_NOT_FOUND)

    def clear_sessions(self, profile_id: str) -> int:
        with self._write() as conn:
            self._require_profile(conn, profile_id)
            return conn.execute(
                "DELETE FROM sessions WHERE profile_id = ?", (profile_id,)
            ).rowcount

    # Turns

    def add_turn(self, turn: PastTurn) -> int:
        with self._write() as conn:
            row = conn.execute(
                "SELECT turn_count FROM sessions WHERE session_id = ? AND profile_id = ?",
                (turn.session_id, turn.profile_id),
            ).fetchone()
            if row is None:
                self._require_profile(conn, turn.profile_id)
                raise SessionNotFound(*SESSION_NOT_FOUND)
            seq = cast(int, row["turn_count"]) + 1
            turn.seq = seq
            conn.execute(
                f"INSERT INTO turns ({_TURN_COLUMNS}) VALUES ({', '.join('?' * 27)})",
                _turn_values(turn),
            )
            conn.execute(
                "UPDATE sessions SET turn_count = ?, updated_at = ?, "
                "title = COALESCE(title, ?) WHERE session_id = ?",
                (seq, _iso(turn.created_at), turn.question[:TITLE_MAX_CHARS], turn.session_id),
            )
        return seq

    def finish_turn(self, turn: PastTurn) -> None:
        try:
            with self._write() as conn:
                conn.execute(
                    "UPDATE turns SET status = ?, answer = ?, finish_reason = ?, error_code = ?, "
                    "sources = ?, model = ?, prompt_tokens = ?, completion_tokens = ?, "
                    "retrieval_ms = ?, prefill_ms = ?, ttft_ms = ?, total_ms = ?, "
                    "completed_at = ?, concept_id = ?, practice_item_id = ?, guardrail = ?, cited = ? "
                    "WHERE turn_id = ?",
                    (
                        turn.status, turn.answer, turn.finish_reason, turn.error_code,
                        _sources_json(turn.sources), turn.model, turn.prompt_tokens,
                        turn.completion_tokens,
                        turn.retrieval_ms, turn.prefill_ms, turn.ttft_ms, turn.total_ms,
                        _iso_or_none(turn.completed_at), turn.concept_id,
                        turn.practice_item_id, turn.guardrail, _cited_json(turn.cited),
                        turn.turn_id,
                    ),
                )
        except Exception:
            # The student already has the answer; losing its record must not break the stream.
            logger.exception("Could not store the outcome of turn %s", turn.turn_id)

    def turn(self, profile_id: str, session_id: str, turn_id: str) -> PastTurn:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_TURN_COLUMNS} FROM turns "
                "WHERE turn_id = ? AND session_id = ? AND profile_id = ?",
                (turn_id, session_id, profile_id),
            ).fetchone()
            if row is None:
                self._require_session(conn, profile_id, session_id)
                raise TurnNotFound(*TURN_NOT_FOUND)
        return _turn(row)

    def turns(self, profile_id: str, session_id: str, limit: int, offset: int) -> Page[PastTurn]:
        with self._read() as conn:
            self._require_session(conn, profile_id, session_id)
            rows = conn.execute(
                f"SELECT {_TURN_COLUMNS} FROM turns WHERE session_id = ? "
                "ORDER BY seq LIMIT ? OFFSET ?",
                (session_id, limit + 1, offset),
            ).fetchall()
        return _page([_turn(row) for row in rows], limit)

    def profile_turns(self, profile_id: str, limit: int, offset: int) -> Page[PastTurn]:
        with self._read() as conn:
            self._require_profile(conn, profile_id)
            rows = conn.execute(
                f"SELECT {_TURN_COLUMNS} FROM turns WHERE profile_id = ? "
                "ORDER BY created_at DESC, turn_id DESC LIMIT ? OFFSET ?",
                (profile_id, limit + 1, offset),
            ).fetchall()
        return _page([_turn(row) for row in rows], limit)

    # Practice attempts

    def add_attempt(self, attempt: PracticeAttempt) -> int:
        with self._write() as conn:
            self._require_session(conn, attempt.profile_id, attempt.session_id)
            number = cast(
                int,
                conn.execute(
                    "SELECT COUNT(*) FROM practice_attempts WHERE turn_id = ?", (attempt.turn_id,)
                ).fetchone()[0],
            ) + 1
            conn.execute(
                f"INSERT INTO practice_attempts ({_ATTEMPT_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    attempt.attempt_id, attempt.profile_id, attempt.session_id, attempt.turn_id,
                    attempt.question, attempt.reply, attempt.outcome, number,
                    attempt.self_check, _iso(attempt.created_at),
                    _iso_or_none(attempt.updated_at), attempt.concept_id, attempt.item_id,
                ),
            )
        return number

    def set_self_check(
        self, profile_id: str, attempt_id: str, self_check: SelfCheck, updated_at: datetime
    ) -> PracticeAttempt:
        with self._write() as conn:
            if not conn.execute(
                "UPDATE practice_attempts SET self_check = ?, updated_at = ? "
                "WHERE attempt_id = ? AND profile_id = ?",
                (self_check, _iso(updated_at), attempt_id, profile_id),
            ).rowcount:
                self._require_profile(conn, profile_id)
                raise AttemptNotFound(*ATTEMPT_NOT_FOUND)
            row = conn.execute(
                f"SELECT {_ATTEMPT_COLUMNS} FROM practice_attempts WHERE attempt_id = ?",
                (attempt_id,),
            ).fetchone()
        return _attempt(row)

    def attempts(self, profile_id: str, limit: int, offset: int) -> Page[PracticeAttempt]:
        with self._read() as conn:
            self._require_profile(conn, profile_id)
            rows = conn.execute(
                f"SELECT {_ATTEMPT_COLUMNS} FROM practice_attempts WHERE profile_id = ? "
                "ORDER BY created_at DESC, attempt_id DESC LIMIT ? OFFSET ?",
                (profile_id, limit + 1, offset),
            ).fetchall()
        return _page([_attempt(row) for row in rows], limit)

    def has_attempt(self, profile_id: str, turn_id: str) -> bool:
        with self._read() as conn:
            row = conn.execute(
                "SELECT 1 FROM practice_attempts WHERE profile_id = ? AND turn_id = ? LIMIT 1",
                (profile_id, turn_id),
            ).fetchone()
        return row is not None

    # Ownership: tells "no such profile" from "no such session in it".

    @staticmethod
    def _require_profile(conn: sqlite3.Connection, profile_id: str) -> None:
        if conn.execute("SELECT 1 FROM profiles WHERE profile_id = ?", (profile_id,)).fetchone():
            return
        raise ProfileNotFound(*PROFILE_NOT_FOUND)

    def _require_session(self, conn: sqlite3.Connection, profile_id: str, session_id: str) -> None:
        if conn.execute(
            "SELECT 1 FROM sessions WHERE session_id = ? AND profile_id = ?",
            (session_id, profile_id),
        ).fetchone():
            return
        self._require_profile(conn, profile_id)
        raise SessionNotFound(*SESSION_NOT_FOUND)


def _changes(**fields: object) -> dict[str, object]:
    return {column: value for column, value in fields.items() if value is not UNSET}


def _update(
    conn: sqlite3.Connection,
    table: str,
    changes: dict[str, object],
    updated_at: datetime,
    where: str,
    key: tuple[str, ...],
) -> bool:
    """Applies `changes` (column names are ours, never the client's). True if the row exists."""
    assignments = ", ".join(f"{column} = ?" for column in [*changes, "updated_at"])
    cursor = conn.execute(
        f"UPDATE {table} SET {assignments} WHERE {where}",
        (*changes.values(), _iso(updated_at), *key),
    )
    return cursor.rowcount > 0


def _name_taken(exc: sqlite3.IntegrityError) -> Exception:
    if "profiles.name" in str(exc):
        return ProfileNameTaken(*NAME_TAKEN)
    return StorageUnavailable(f"Tutor storage refused a profile: {exc}")


def _page[T](items: list[T], limit: int) -> Page[T]:
    return Page(items[:limit], has_more=len(items) > limit)


def _iso(moment: datetime) -> str:
    # A fixed width keeps the text sortable: isoformat() drops zero microseconds.
    return moment.isoformat(timespec="microseconds")


def _iso_or_none(moment: datetime | None) -> str | None:
    return None if moment is None else _iso(moment)


def _time(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _cited_json(cited: tuple[str, ...] | None) -> str | None:
    return None if cited is None else json.dumps(list(cited))


def _sources_json(sources: tuple[Passage, ...]) -> str:
    return json.dumps([asdict(passage) for passage in sources], ensure_ascii=False)


def _profile(row: sqlite3.Row) -> StudentProfile:
    return StudentProfile(
        profile_id=row["profile_id"],
        name=row["name"],
        class_level=row["class_level"],
        avatar=row["avatar"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        onboarded_at=_time(row["onboarded_at"]),
        privacy=_privacy(row),
    )


_PRIVACY_FIELDS = ("privacy_version", "privacy_choice", "privacy_answered_at")


def _privacy_values(answer: PrivacyAnswer | None) -> tuple[str | None, str | None, str | None]:
    if answer is None:
        return None, None, None
    return answer.version, answer.choice, _iso(answer.answered_at)


def _privacy(row: sqlite3.Row) -> PrivacyAnswer | None:
    if row["privacy_version"] is None:
        return None
    return PrivacyAnswer(
        version=row["privacy_version"],
        choice=row["privacy_choice"],
        answered_at=datetime.fromisoformat(row["privacy_answered_at"]),
    )


def _session(row: sqlite3.Row) -> Session:
    return Session(
        session_id=row["session_id"],
        profile_id=row["profile_id"],
        class_level=row["class_level"],
        subject=row["subject"],
        language=row["language"],
        title=row["title"],
        turn_count=row["turn_count"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _memory_job_values(job: MemoryExtractionJob) -> tuple[object, ...]:
    return (
        job.job_id, job.profile_id, job.turn_id, job.status, job.attempts,
        job.prompt_version, _iso(job.created_at),
    )


def _memory_job(row: sqlite3.Row) -> MemoryExtractionJob:
    return MemoryExtractionJob(
        job_id=row["job_id"],
        profile_id=row["profile_id"],
        turn_id=row["turn_id"],
        status=row["status"],
        attempts=row["attempts"],
        prompt_version=row["prompt_version"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _memory_record(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(
        memory_id=row["memory_id"],
        profile_id=row["profile_id"],
        kind=row["kind"],
        norm_key=row["norm_key"],
        value=row["value"],
        persistence=row["persistence"],
        status=row["status"],
        confidence=row["confidence"],
        domain=row["domain"],
        domain_source=row["domain_source"],
        evidence_count=row["evidence_count"],
        source_turn_id=row["source_turn_id"],
        first_seen_at=datetime.fromisoformat(row["first_seen_at"]),
        last_seen_at=datetime.fromisoformat(row["last_seen_at"]),
        expires_at=_time(row["expires_at"]),
        created_by=row["created_by"],
    )


def _profile_memories_conn(
    conn: sqlite3.Connection,
    profile_id: str,
    moment: datetime,
    *,
    created_by: str | None = None,
) -> list[MemoryRecord]:
    creator_filter = "" if created_by is None else "AND m.created_by = ? "
    params: tuple[object, ...] = (profile_id, _iso(moment))
    if created_by is not None:
        params += (created_by,)
    rows = conn.execute(
        "SELECT m.* FROM student_memory m JOIN memory_domain d ON d.code = m.domain "
        "WHERE m.profile_id = ? AND m.status = 'active' AND m.persistence = 'persistent' "
        f"AND d.active = 1 AND (m.expires_at IS NULL OR m.expires_at > ?) {creator_filter}"
        "ORDER BY m.first_seen_at, m.memory_id",
        params,
    ).fetchall()
    return [_memory_record(row) for row in rows]


# At most this many learned memories go into a prompt, the most recently seen kept: what the
# student typed into their profile always goes, being few and chosen by them.
MAX_PROMPT_LEARNED_MEMORIES = 12


# A learned difficulty not mentioned again for this long is left out of the prompt: a topic
# found hard once is not hard for good. One the student typed into the profile always stays.
DIFFICULTY_FRESH_DAYS = 30


def _difficulties(records: Sequence[MemoryRecord], moment: datetime) -> Iterable[str]:
    """The topics the prompt says the student finds hard. A learned one must name a topic, so
    one saved before that rule ("asks for clarification about protons") is never said."""
    since = moment - timedelta(days=DIFFICULTY_FRESH_DAYS)
    for record in records:
        if record.kind != "difficulty":
            continue
        if record.created_by == "user":
            yield record.value
        elif record.last_seen_at >= since and (topic := difficulty_topic(record.value)):
            yield topic


def _prompt_memories(records: Sequence[MemoryRecord]) -> list[MemoryRecord]:
    """The memories a prompt reads: every user-entered one and the newest learned ones, in
    their original order."""
    learned = [r for r in records if r.created_by != "user"]
    newest = sorted(learned, key=lambda r: (r.last_seen_at, r.memory_id), reverse=True)
    kept = {r.memory_id for r in newest[:MAX_PROMPT_LEARNED_MEMORIES]}
    return [r for r in records if r.created_by == "user" or r.memory_id in kept]


def _profile_values(
    records: Sequence[MemoryRecord],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...], str | None]:
    interests = _unique_values(
        record.value for record in records
        if record.kind == "interest" and record.domain not in {"gaming", "movies_tv"}
    )
    games = _unique_values(
        record.value for record in records
        if record.kind == "interest" and record.domain == "gaming"
    )
    movies = _unique_values(
        record.value for record in records
        if record.kind == "interest" and record.domain == "movies_tv"
    )
    notes = _unique_values(
        record.value for record in records
        if record.kind in {"note", "goal", "difficulty", "strength"}
        or (
            record.kind == "preference"
            and record.norm_key not in {"explain_style", "language"}
        )
    )
    style = next(
        (
            record.value for record in records
            if record.kind == "preference" and record.norm_key == "explain_style"
        ),
        None,
    )
    return interests, games, movies, notes, style


def _unique_values(values: Iterable[str]) -> tuple[str, ...]:
    kept: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = normalize_profile_value(value)
        if normalized and normalized not in seen:
            kept.append(value)
            seen.add(normalized)
    return tuple(kept)


def _write_manual_profile_memory(
    conn: sqlite3.Connection,
    profile_id: str,
    kind: str,
    value: str,
    domain: str,
    domain_source: str,
    moment: datetime,
    *,
    norm_key: str | None = None,
) -> None:
    limit = NOTE_MAX_CHARS if kind == "note" else INTEREST_MAX_CHARS
    cleaned = " ".join(value.split())[:limit].strip()
    if not cleaned:
        return
    key = norm_key or normalize_profile_value(cleaned)
    stamp = _iso(moment)
    existing = conn.execute(
        "SELECT memory_id, status, first_seen_at FROM student_memory "
        "WHERE profile_id = ? AND kind = ? AND norm_key = ?",
        (profile_id, kind, key),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
            "persistence, status, confidence, domain, domain_source, evidence_count, "
            "source_turn_id, first_seen_at, last_seen_at, expires_at, created_by) "
            "VALUES (?, ?, ?, ?, ?, 'persistent', 'active', 1.0, ?, ?, 1, NULL, ?, ?, NULL, 'user')",
            (new_id(), profile_id, kind, key, cleaned, domain, domain_source, stamp, stamp),
        )
        return
    first_seen = stamp if existing["status"] in {"deleted", "expired"} else existing["first_seen_at"]
    conn.execute(
        "UPDATE student_memory SET value = ?, persistence = 'persistent', status = 'active', "
        "confidence = 1.0, domain = ?, domain_source = ?, source_turn_id = NULL, "
        "first_seen_at = ?, last_seen_at = ?, expires_at = NULL, created_by = 'user' "
        "WHERE memory_id = ? AND profile_id = ?",
        (cleaned, domain, domain_source, first_seen, stamp, existing["memory_id"], profile_id),
    )


def _sync_profile_memory_list(
    conn: sqlite3.Connection,
    profile_id: str,
    kind: str,
    previous_values: Sequence[str],
    current_values: Sequence[str],
    updated_at: datetime,
    *,
    domain_filter: str,
    forced_domain: str | None = None,
) -> None:
    previous = {normalize_profile_value(value) for value in previous_values}
    current = {normalize_profile_value(value) for value in current_values}
    if domain_filter == "interests":
        scope = "kind = 'interest' AND domain NOT IN ('gaming','movies_tv')"
    elif domain_filter == "gaming":
        scope = "kind = 'interest' AND domain = 'gaming'"
    elif domain_filter == "movies_tv":
        scope = "kind = 'interest' AND domain = 'movies_tv'"
    else:
        scope = (
            "kind IN ('note','goal','difficulty','strength','preference') "
            "AND (kind != 'preference' OR norm_key NOT IN ('explain_style','language'))"
        )
    for value in previous_values:
        normalized = normalize_profile_value(value)
        if normalized not in current:
            conn.execute(
                "UPDATE student_memory SET status = 'deleted', last_seen_at = ? "
                f"WHERE profile_id = ? AND status = 'active' AND persistence = 'persistent' "
                f"AND (expires_at IS NULL OR expires_at > ?) AND {scope} "
                "AND (memory_profile_normalize(value) = ? "
                "OR memory_profile_normalize(norm_key) = ?)",
                (_iso(updated_at), profile_id, _iso(updated_at), normalized, normalized),
            )
    for value in current_values:
        normalized = normalize_profile_value(value)
        if normalized in previous:
            continue
        if forced_domain is not None:
            domain, domain_source = forced_domain, "user"
        else:
            domain, domain_source = classify_memory_domain(
                kind, normalized, value
            )
        _write_manual_profile_memory(
            conn, profile_id, kind, value, domain, domain_source, updated_at
        )


def _upsert_memory_candidates(
    conn: sqlite3.Connection,
    profile_id: str,
    turn_id: str,
    candidates: Sequence[MemoryCandidate],
    now: datetime,
) -> int:
    stamp = _iso(now)
    changed = 0
    for candidate in candidates:
        row = conn.execute(
            "SELECT * FROM student_memory WHERE profile_id = ? AND kind = ? AND norm_key = ?",
            (profile_id, candidate.kind, candidate.norm_key),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO student_memory (
                    memory_id, profile_id, kind, norm_key, value, persistence, status,
                    confidence, domain, domain_source, evidence_count, source_turn_id,
                    first_seen_at, last_seen_at, expires_at, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 'llm')
                """,
                (
                    new_id(), profile_id, candidate.kind, candidate.norm_key, candidate.value,
                    candidate.persistence, candidate.status, candidate.confidence,
                    candidate.domain, candidate.domain_source, turn_id,
                    stamp, stamp, _iso_or_none(candidate.expires_at),
                ),
            )
            changed += 1
            continue

        if row["status"] == "deleted" or row["created_by"] == "user":
            continue
        is_new_evidence = row["source_turn_id"] != turn_id
        evidence_count = row["evidence_count"] + int(is_new_evidence)
        confidence = min(
            0.95,
            max(row["confidence"], candidate.confidence) + (0.05 if is_new_evidence else 0.0),
        )
        status = "candidate" if row["status"] == "expired" else row["status"]
        if status != "active" and candidate.statement_type != "inferred":
            if candidate.status == "active" or (is_new_evidence and evidence_count >= 2):
                status = "active"

        expiry = None
        if candidate.persistence == "temporary":
            expiries = [
                value for value in (row["expires_at"], _iso_or_none(candidate.expires_at))
                if value is not None
            ]
            expiry = max(expiries) if expiries else None
        domain, domain_source = row["domain"], row["domain_source"]
        if domain_source != "user":
            if candidate.domain_source == "lexicon":
                domain, domain_source = candidate.domain, "lexicon"
            elif domain_source != "lexicon" and candidate.domain_source == "llm":
                domain, domain_source = candidate.domain, "llm"
        conn.execute(
            """
            UPDATE student_memory SET value = ?, persistence = ?, status = ?, confidence = ?,
                domain = ?, domain_source = ?, evidence_count = ?, source_turn_id = ?,
                last_seen_at = ?, expires_at = ?
            WHERE profile_id = ? AND kind = ? AND norm_key = ?
                AND status != 'deleted' AND created_by != 'user'
            """,
            (
                candidate.value, candidate.persistence, status, confidence, domain,
                domain_source, evidence_count, turn_id, stamp, expiry, profile_id,
                candidate.kind, candidate.norm_key,
            ),
        )
        changed += 1
    return changed


def _turn(row: sqlite3.Row) -> PastTurn:
    sources: list[dict[str, Any]] = json.loads(row["sources"])
    return PastTurn(
        turn_id=row["turn_id"],
        session_id=row["session_id"],
        profile_id=row["profile_id"],
        seq=row["seq"],
        question=row["question"],
        input_mode=row["input_mode"],
        subject=row["subject"],
        class_level=row["class_level"],
        model=row["model"],
        created_at=datetime.fromisoformat(row["created_at"]),
        status=row["status"],
        answer=row["answer"],
        finish_reason=row["finish_reason"],
        error_code=row["error_code"],
        sources=tuple(Passage(**source) for source in sources),
        prompt_tokens=row["prompt_tokens"],
        completion_tokens=row["completion_tokens"],
        retrieval_ms=row["retrieval_ms"],
        prefill_ms=row["prefill_ms"],
        ttft_ms=row["ttft_ms"],
        total_ms=row["total_ms"],
        completed_at=_time(row["completed_at"]),
        concept_id=row["concept_id"],
        practice_item_id=row["practice_item_id"],
        guardrail=row["guardrail"],
        cited=None if row["cited"] is None else tuple(json.loads(row["cited"])),
        practice_turn_id=row["practice_turn_id"],
    )


def _turn_values(turn: PastTurn) -> tuple[object, ...]:
    return (
        turn.turn_id, turn.session_id, turn.profile_id, turn.seq, turn.question,
        turn.input_mode, turn.subject, turn.class_level, turn.status, turn.answer,
        turn.finish_reason, turn.error_code, _sources_json(turn.sources), turn.model,
        turn.prompt_tokens, turn.completion_tokens, turn.retrieval_ms, turn.prefill_ms,
        turn.ttft_ms, turn.total_ms, _iso(turn.created_at), _iso_or_none(turn.completed_at),
        turn.concept_id, turn.practice_item_id, turn.guardrail, _cited_json(turn.cited),
        turn.practice_turn_id,
    )


def _attempt(row: sqlite3.Row) -> PracticeAttempt:
    return PracticeAttempt(
        attempt_id=row["attempt_id"],
        profile_id=row["profile_id"],
        session_id=row["session_id"],
        turn_id=row["turn_id"],
        question=row["question"],
        reply=row["reply"],
        outcome=row["outcome"],
        attempt=row["attempt"],
        created_at=datetime.fromisoformat(row["created_at"]),
        self_check=row["self_check"],
        updated_at=_time(row["updated_at"]),
        concept_id=row["concept_id"],
        item_id=row["item_id"],
    )
