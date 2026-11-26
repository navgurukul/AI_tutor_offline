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
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Any, cast

from ai_tutor.common.errors import (
    ProfileNameTaken,
    ProfileNotFound,
    SessionNotFound,
    StorageUnavailable,
    TurnNotFound,
)
from ai_tutor.common.logs import log_event
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.records import (
    NAME_TAKEN,
    PROFILE_NOT_FOUND,
    SESSION_NOT_FOUND,
    TITLE_MAX_CHARS,
    TURN_NOT_FOUND,
    UNSET,
    Page,
    PastTurn,
    PrivacyAnswer,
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
)

# Columns added outside the numbered migrations, each only when it is missing. Other branches
# number their own migrations from 2 (the learner profile, Hindi), so a numbered guardrail
# migration would collide with theirs when they merge; a check by name can't.
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    # How a guardrail changed a turn's answer (PastTurn.guardrail).
    ("turns", "guardrail", "TEXT"),
    # The privacy points the student answered (StudentProfile.privacy): all three, or none.
    ("profiles", "privacy_version", "TEXT"),
    ("profiles", "privacy_choice", "TEXT"),
    ("profiles", "privacy_answered_at", "TEXT"),
)

_PROFILE_COLUMNS = (
    "profile_id, name, class_level, avatar, created_at, updated_at, "
    "privacy_version, privacy_choice, privacy_answered_at"
)
_SESSION_COLUMNS = (
    "session_id, profile_id, class_level, subject, language, title, turn_count, "
    "created_at, updated_at"
)
_TURN_COLUMNS = (
    "turn_id, session_id, profile_id, seq, question, input_mode, subject, class_level, status, "
    "answer, finish_reason, error_code, sources, model, prompt_tokens, completion_tokens, "
    "retrieval_ms, prefill_ms, ttft_ms, total_ms, created_at, completed_at, guardrail"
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

    # Profiles

    def add_profile(self, profile: StudentProfile) -> None:
        with self._write() as conn:
            try:
                conn.execute(
                    f"INSERT INTO profiles ({_PROFILE_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        profile.profile_id, profile.name, profile.class_level, profile.avatar,
                        _iso(profile.created_at), _iso(profile.updated_at),
                        *_privacy_values(profile.privacy),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise _name_taken(exc) from exc

    def profile(self, profile_id: str) -> StudentProfile:
        with self._read() as conn:
            row = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone()
        if row is None:
            raise ProfileNotFound(*PROFILE_NOT_FOUND)
        return _profile(row)

    def profiles(self, limit: int, offset: int) -> Page[StudentProfile]:
        with self._read() as conn:
            rows = conn.execute(
                f"SELECT {_PROFILE_COLUMNS} FROM profiles "
                "ORDER BY created_at, profile_id LIMIT ? OFFSET ?",
                (limit + 1, offset),
            ).fetchall()
        return _page([_profile(row) for row in rows], limit)

    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | Unset = UNSET,
        class_level: int | Unset = UNSET,
        avatar: str | None | Unset = UNSET,
        updated_at: datetime,
    ) -> StudentProfile:
        changes = _changes(name=name, class_level=class_level, avatar=avatar)
        with self._write() as conn:
            try:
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
                f"INSERT INTO turns ({_TURN_COLUMNS}) VALUES ({', '.join('?' * 23)})",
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
                    "completed_at = ?, guardrail = ? WHERE turn_id = ?",
                    (
                        turn.status, turn.answer, turn.finish_reason, turn.error_code,
                        _sources_json(turn.sources), turn.model, turn.prompt_tokens,
                        turn.completion_tokens,
                        turn.retrieval_ms, turn.prefill_ms, turn.ttft_ms, turn.total_ms,
                        _iso_or_none(turn.completed_at), turn.guardrail, turn.turn_id,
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
        guardrail=row["guardrail"],
    )


def _turn_values(turn: PastTurn) -> tuple[object, ...]:
    return (
        turn.turn_id, turn.session_id, turn.profile_id, turn.seq, turn.question,
        turn.input_mode, turn.subject, turn.class_level, turn.status, turn.answer,
        turn.finish_reason, turn.error_code, _sources_json(turn.sources), turn.model,
        turn.prompt_tokens, turn.completion_tokens, turn.retrieval_ms, turn.prefill_ms,
        turn.ttft_ms, turn.total_ms, _iso(turn.created_at), _iso_or_none(turn.completed_at),
        turn.guardrail,
    )
