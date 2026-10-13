"""The state database: student profiles, their sessions and turns (06 §3).

Migrations are the numbered SQL files next to this module. On opening, every file numbered above
`meta.schema_version` runs, each in one transaction with the new version (06 §5).

Profiles are added through the API (ProfileService). Chats are only read for now
(SessionService's SessionStore): nothing the tutor answers is written here yet. `add_session`
and `add_turn` exist for the development seeder (tools/seed_history.py).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import RLock

from ai_tutor.common.errors import ProfileNameTaken, StorageUnavailable
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.profiles import StudentProfile
from ai_tutor.tutor.sessions import PastTurn, Session

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
_MIGRATION_NAME = re.compile(r"^(\d{4})_\w+\.sql$")

_PROFILES = "SELECT id, name, avatar, grade, created_at, updated_at FROM profiles"

# Newest activity first. Times are to the second, so the latest turn breaks a tie.
_SESSIONS = """
    SELECT s.id, s.profile_id, s.grade, s.subject, s.display_name, s.created_at, s.updated_at,
           (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id) AS turn_count,
           (SELECT t.question FROM turns t WHERE t.session_id = s.id AND t.seq = 1) AS preview
    FROM sessions s
"""
_NEWEST_FIRST = """
    ORDER BY s.updated_at DESC,
             (SELECT MAX(t.rowid) FROM turns t WHERE t.session_id = s.id) DESC,
             s.rowid DESC
"""
_TURNS = """
    SELECT id, seq, question, input_mode, model, answer, status, sources_json,
           created_at, completed_at
    FROM turns
"""


class SqliteStateStore:
    """A SessionStore in one SQLite file, or in memory for `:memory:`."""

    def __init__(self, path: Path | str) -> None:
        self._lock = RLock()
        try:
            if str(path) != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(path), check_same_thread=False, timeout=5, isolation_level=None
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._migrate()
        except (sqlite3.Error, OSError) as exc:
            raise StorageUnavailable(f"Cannot open the state database: {exc}") from exc

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @property
    def schema_version(self) -> int:
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        return int(row["value"])

    # Profiles

    def has_profile(self, profile_id: str) -> bool:
        with self._access() as conn:
            row = conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        return row is not None

    def profiles(self, limit: int, offset: int) -> list[StudentProfile]:
        """Oldest first."""
        with self._access() as conn:
            rows = conn.execute(
                _PROFILES + " ORDER BY created_at, rowid LIMIT ? OFFSET ?", (limit, offset)
            ).fetchall()
        return [_profile(row) for row in rows]

    def profile(self, profile_id: str) -> StudentProfile | None:
        with self._access() as conn:
            row = conn.execute(_PROFILES + " WHERE id = ?", (profile_id,)).fetchone()
        return None if row is None else _profile(row)

    def add_profile(self, profile: StudentProfile) -> None:
        """Raises ProfileNameTaken when another profile has the name, ignoring case (the
        column is `unique collate nocase`)."""
        with self._write() as conn:
            try:
                conn.execute(
                    "INSERT INTO profiles (id, name, avatar, grade, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        profile.profile_id,
                        profile.name,
                        profile.avatar or "",  # the column is NOT NULL: "" is no avatar
                        profile.grade,
                        profile.created_at.isoformat(),
                        profile.updated_at.isoformat(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                if "profiles.name" not in str(exc):
                    raise
                raise ProfileNameTaken(
                    f"Another profile is already called {profile.name}.",
                    "Choose a different name.",
                ) from exc

    # Sessions

    def session(self, session_id: str) -> Session | None:
        with self._access() as conn:
            row = conn.execute(_SESSIONS + " WHERE s.id = ?", (session_id,)).fetchone()
        return None if row is None else _session(row)

    def sessions(self, profile_id: str | None, limit: int | None) -> list[Session]:
        """Most recently active first: one profile's, or every profile's for None."""
        where, args = ("WHERE s.profile_id = ?", [profile_id]) if profile_id else ("", [])
        query = f"{_SESSIONS} {where} {_NEWEST_FIRST} LIMIT ?"
        with self._access() as conn:
            rows = conn.execute(query, (*args, -1 if limit is None else limit)).fetchall()
        return [_session(row) for row in rows]

    def add_session(self, session: Session) -> None:
        with self._write() as conn:
            conn.execute(
                "INSERT INTO sessions (id, profile_id, grade, subject, language, display_name,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session.session_id,
                    session.profile_id,
                    session.grade,
                    session.subject,
                    "en-IN",
                    session.display_name,
                    session.created_at.isoformat(),
                    session.updated_at.isoformat(),
                ),
            )

    # Turns

    def turns(self, session_id: str, limit: int | None) -> list[PastTurn]:
        """Oldest first."""
        with self._access() as conn:
            rows = conn.execute(
                _TURNS + " WHERE session_id = ? ORDER BY seq LIMIT ?",
                (session_id, -1 if limit is None else limit),
            ).fetchall()
        return [_turn(row) for row in rows]

    def add_turn(self, session_id: str, turn: PastTurn) -> None:
        sources = json.dumps([asdict(passage) for passage in turn.sources], ensure_ascii=False)
        with self._write() as conn:
            conn.execute(
                "INSERT INTO turns (id, session_id, seq, question, input_mode, model, answer,"
                " status, sources_json, created_at, completed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.turn_id,
                    session_id,
                    turn.seq,
                    turn.question,
                    turn.input_mode,
                    turn.model,
                    turn.answer,
                    turn.status,
                    sources,
                    turn.created_at.isoformat(),
                    turn.completed_at.isoformat() if turn.completed_at else None,
                ),
            )

    # Plumbing

    @contextmanager
    def _access(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
            except sqlite3.Error as exc:
                raise StorageUnavailable(f"The state database failed: {exc}") from exc

    @contextmanager
    def _write(self) -> Generator[sqlite3.Connection]:
        with self._access() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def _migrate(self) -> None:
        has_meta = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
        ).fetchone()
        current = self.schema_version if has_meta else 0
        for version, script in _migrations():
            if version <= current:
                continue
            # executescript commits first, so the transaction is part of the script itself.
            try:
                self._conn.executescript(
                    f"BEGIN IMMEDIATE;\n{script}\n"
                    "INSERT INTO meta (key, value) VALUES ('schema_version', "
                    f"'{version}') ON CONFLICT (key) DO UPDATE SET value = excluded.value;\n"
                    "COMMIT;"
                )
            except sqlite3.Error as exc:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise sqlite3.Error(f"migration {version:04d} failed: {exc}") from exc


def _migrations() -> list[tuple[int, str]]:
    found = []
    for path in MIGRATIONS.glob("*.sql"):
        match = _MIGRATION_NAME.match(path.name)
        if match:
            found.append((int(match.group(1)), path.read_text(encoding="utf-8")))
    return sorted(found)


def _profile(row: sqlite3.Row) -> StudentProfile:
    return StudentProfile(
        profile_id=row["id"],
        name=row["name"],
        avatar=row["avatar"] or None,
        grade=row["grade"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _session(row: sqlite3.Row) -> Session:
    return Session(
        session_id=row["id"],
        profile_id=row["profile_id"],
        grade=row["grade"],
        subject=row["subject"],
        display_name=row["display_name"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        turn_count=row["turn_count"],
        preview=None if row["preview"] is None else row["preview"][:120],
    )


def _turn(row: sqlite3.Row) -> PastTurn:
    completed_at = row["completed_at"]
    return PastTurn(
        turn_id=row["id"],
        seq=row["seq"],
        question=row["question"],
        input_mode=row["input_mode"],
        model=row["model"],
        created_at=datetime.fromisoformat(row["created_at"]),
        status=row["status"],
        answer=row["answer"],
        sources=tuple(Passage(**passage) for passage in json.loads(row["sources_json"])),
        completed_at=None if completed_at is None else datetime.fromisoformat(completed_at),
    )
