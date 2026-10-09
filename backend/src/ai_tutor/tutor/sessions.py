"""Sessions, and the little each one remembers for its next turn (02 §2, SessionService).

In memory until the storage component lands, so restarting the backend forgets them. The UI
then starts a new session and asks again.

A session never keeps the previous answer: sending it back cost about 3.9 s of prefill per
turn in the POC. Each question is searched and asked on its own. A session keeps one thing:

  excerpts  what each passage was sent as, by chunk id, so a later question that retrieves the
            same passage sends the same text and the engine reuses its prompt cache.
"""

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from ai_tutor.common.errors import SessionNotFound

NOT_FOUND = ("This conversation has ended.", "Start a new chat to keep going.")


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


class SessionService:
    def __init__(self, *, max_sessions: int = 200) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, Session] = OrderedDict()

    def create(self, grade: int, subject: str, display_name: str | None = None) -> Session:
        now = _now()
        session = Session(uuid4().hex, grade, subject, display_name, now, now)
        self._sessions[session.session_id] = session
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)  # the least recently used
        return session

    def get(self, session_id: str) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise SessionNotFound(*NOT_FOUND)
        self._sessions.move_to_end(session_id)
        return session

    def record_question(self, session: Session, question: str) -> int:
        """Counts the turn. Returns its number in the session, starting at 1."""
        session.turn_count += 1
        session.updated_at = _now()
        if session.preview is None:
            session.preview = question[:120]
        return session.turn_count


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)
