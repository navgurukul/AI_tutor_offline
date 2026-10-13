"""Sessions, and the little each one remembers for its next turn (02 §2, SessionService).

In memory, so restarting the backend forgets them. The UI then starts a new session and asks
again. Chats saved in the state database (the history) are read from it when first asked for
and then kept here like any other; nothing is written back to it yet.

A session never sends the previous answer to the model: sending it back cost about 3.9 s of
prefill per turn in the POC. Each question is searched and asked on its own. For the next turn a
session keeps one thing:

  excerpts  what each passage was sent as, by chunk id, so a later question that retrieves the
            same passage sends the same text and the engine reuses its prompt cache.

It also keeps its turns, for the history screens only (GET .../turns); they never reach a prompt.
"""

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import uuid4

from ai_tutor.common.errors import ProfileNotFound, SessionNotFound, TurnNotFound
from ai_tutor.rag.ports import Passage

NOT_FOUND = ("This conversation has ended.", "Start a new chat to keep going.")
TURN_NOT_FOUND = ("That question is not in this conversation.", None)
PROFILE_NOT_FOUND = ("That profile is not on this laptop.", "Choose your profile again.")

# The one student 0001_init.sql adds, until profiles can be created through the API.
DEFAULT_PROFILE_ID = "e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26"

InputMode = Literal["voice", "text"]
PastTurnStatus = Literal["streaming", "completed", "cancelled", "failed"]


@dataclass
class PastTurn:
    """A turn as the history shows it. TurnService fills it in as the turn runs."""

    turn_id: str
    seq: int
    question: str
    input_mode: InputMode
    model: str
    created_at: datetime
    status: PastTurnStatus = "streaming"
    answer: str | None = None
    sources: tuple[Passage, ...] = ()
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    # Present only for a completed turn, as in its answer.completed event.
    retrieval_ms: int | None = None
    prefill_ms: int | None = None
    ttft_ms: int | None = None
    total_ms: int | None = None
    completed_at: datetime | None = None


@dataclass
class Session:
    session_id: str
    grade: int
    subject: str
    display_name: str | None
    created_at: datetime
    updated_at: datetime
    turn_count: int = 0
    preview: str | None = None  # the first question, for the history list
    excerpts: dict[str, str] = field(default_factory=dict)
    turns: list[PastTurn] = field(default_factory=list)  # oldest first
    profile_id: str | None = None  # the student the chat belongs to, when the UI said


class SessionStore(Protocol):
    """Where saved sessions and turns are kept (06 §3). Read only for now: nothing the tutor
    answers is saved yet. `turn_count` and `preview` come from the turns."""

    def has_profile(self, profile_id: str) -> bool: ...
    def session(self, session_id: str) -> Session | None: ...
    def sessions(self, profile_id: str | None, limit: int | None) -> list[Session]: ...
    def turns(self, session_id: str, limit: int | None) -> list[PastTurn]: ...


class SessionService:
    """Keeps the sessions most recently active last, so the history lists them newest first and
    the least recently active one is dropped first when there are too many."""

    def __init__(self, *, max_sessions: int = 200, store: SessionStore | None = None) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._store = store

    def create(
        self,
        grade: int,
        subject: str,
        display_name: str | None = None,
        profile_id: str | None = None,
    ) -> Session:
        now = _now()
        session = Session(uuid4().hex, grade, subject, display_name, now, now, profile_id=profile_id)
        self._keep(session)
        return session

    def get(self, session_id: str) -> Session:
        session = self._sessions.get(session_id)
        if session is None and self._store is not None:
            # A saved chat: read with its turns, then kept here like any other.
            session = self._store.session(session_id)
            if session is not None:
                session.turns = self._store.turns(session_id, None)
                self._keep(session)
        if session is None:
            raise SessionNotFound(*NOT_FOUND)
        return session

    def of_profile(self, profile_id: str, limit: int | None = None) -> list[Session]:
        """One profile's chats, most recently active first: those of this run and the saved ones.

        Raises ProfileNotFound for a profile the database doesn't know that has no chats here.
        """
        here = [s for s in self._sessions.values() if s.profile_id == profile_id]
        known = self._store is not None and self._store.has_profile(profile_id)
        if not here and not known:
            raise ProfileNotFound(*PROFILE_NOT_FOUND)
        saved = self._store.sessions(profile_id, limit) if known and self._store else []
        ids = {s.session_id for s in here}
        chats = here + [s for s in saved if s.session_id not in ids]
        chats.sort(key=lambda s: s.updated_at, reverse=True)
        return chats if limit is None else chats[:limit]

    def recent(self, limit: int | None = None) -> list[Session]:
        """The sessions, most recently active first."""
        sessions = list(reversed(self._sessions.values()))
        return sessions if limit is None else sessions[:limit]

    def update(
        self, session_id: str, grade: int, subject: str, display_name: str | None
    ) -> Session:
        """Changes the profile from the next turn on. The turns so far are kept."""
        session = self.get(session_id)
        if (grade, subject) != (session.grade, session.subject):
            session.excerpts = {}  # passages from another book would not come back
        session.grade, session.subject, session.display_name = grade, subject, display_name
        self._touch(session)
        return session

    def delete(self, session_id: str) -> None:
        if self._sessions.pop(session_id, None) is None:
            raise SessionNotFound(*NOT_FOUND)

    def clear(self) -> None:
        self._sessions.clear()

    def turns(self, session_id: str, limit: int | None = None) -> list[PastTurn]:
        """The session's turns, oldest first."""
        turns = self.get(session_id).turns
        return list(turns if limit is None else turns[:limit])

    def turn(self, session_id: str, turn_id: str) -> PastTurn:
        for turn in self.get(session_id).turns:
            if turn.turn_id == turn_id:
                return turn
        raise TurnNotFound(*TURN_NOT_FOUND)

    def record_question(self, session: Session, question: str) -> int:
        """Counts the turn. Returns its number in the session, starting at 1."""
        session.turn_count += 1
        self._touch(session)
        if session.preview is None:
            session.preview = question[:120]
        return session.turn_count

    def _keep(self, session: Session) -> None:
        self._sessions[session.session_id] = session
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)  # the least recently active

    def _touch(self, session: Session) -> None:
        session.updated_at = _now()
        if session.session_id in self._sessions:  # not if it was deleted meanwhile
            self._sessions.move_to_end(session.session_id)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)
