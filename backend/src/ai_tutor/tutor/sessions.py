"""Sessions, and the little each one remembers for its next turn (02 §2, SessionService).

Sessions and their turns are stored durably (TutorStore). The session's class is the profile's
class when it began, so its answers stay pitched the same way even if the profile changes.

Each question is searched on its own. The prompt also includes the immediately preceding
turn's question and answer from durable storage, provided that turn completed with an answer.
For the next turn a session keeps one thing in memory only:

  excerpts  what each passage was sent as, by chunk id, so a later question that retrieves the
            same passage sends the same text and the engine reuses its prompt cache.

Losing them on restart costs one cache miss, so they are not stored.
"""

from collections import OrderedDict
from dataclasses import replace
from threading import Lock

from ai_tutor.common.ids import new_id
from ai_tutor.telemetry import hooks
from ai_tutor.tutor.records import (
    DEFAULT_LANGUAGE,
    TITLE_MAX_CHARS,
    UNSET,
    Page,
    PastTurn,
    PracticeAttempt,
    PracticeOutcome,
    SelfCheck,
    Session,
    StudentProfile,
    TutorStore,
    Unset,
    now,
)


class SessionService:
    def __init__(self, store: TutorStore, *, cached_sessions: int = 200) -> None:
        self._store = store
        self._cached_sessions = cached_sessions
        self._excerpts: OrderedDict[str, dict[str, str]] = OrderedDict()
        self._lock = Lock()

    def create(
        self,
        profile_id: str,
        subject: str | None = None,
        language: str = DEFAULT_LANGUAGE,
        title: str | None = None,
    ) -> Session:
        """Raises ProfileNotFound if there is no such profile."""
        profile = self._store.profile(profile_id)
        created = now()
        session = Session(
            session_id=new_id(),
            profile_id=profile_id,
            class_level=profile.class_level,
            subject=subject,
            language=language,
            title=title[:TITLE_MAX_CHARS] if title else None,
            turn_count=0,
            created_at=created,
            updated_at=created,
        )
        self._store.add_session(session)
        hooks.session_created(  # telemetry-hook
            session.session_id, profile_id, session.class_level, subject, language
        )
        return session

    def get(self, profile_id: str, session_id: str) -> Session:
        return self._store.session(profile_id, session_id)

    def check_profile(self, profile_id: str) -> None:
        """Raises ProfileNotFound if there is no such profile."""
        self._store.profile(profile_id)

    def profile(self, profile_id: str) -> StudentProfile:
        """Raises ProfileNotFound if there is no such profile."""
        return self._store.profile(profile_id)

    def profile_for_prompt(self, profile_id: str) -> StudentProfile:
        """The profile as the prompt reads it: what the student entered and what the tutor
        learned from their words, with goals, strengths and difficulties split out."""
        return self._store.profile_for_prompt(profile_id)

    def class_level(self, profile_id: str) -> int:
        """The profile's class. Raises ProfileNotFound if there is no such profile."""
        return self._store.profile(profile_id).class_level

    def list(self, profile_id: str, limit: int, offset: int = 0) -> Page[Session]:
        """Most recently active first."""
        return self._store.sessions(profile_id, limit, offset)

    def update(
        self,
        profile_id: str,
        session_id: str,
        *,
        subject: str | None | Unset = UNSET,
        title: str | None | Unset = UNSET,
    ) -> Session:
        """Changes the subject from the next turn on, or renames the chat. Turns are kept."""
        if isinstance(title, str):
            title = title[:TITLE_MAX_CHARS]
        before = self._store.session(profile_id, session_id)
        session = self._store.update_session(
            profile_id, session_id, subject=subject, title=title, updated_at=now()
        )
        if session.subject != before.subject:
            self._forget(session_id)  # passages from another book would not come back
        return session

    def delete(self, profile_id: str, session_id: str) -> None:
        self._store.delete_session(profile_id, session_id)
        self._forget(session_id)
        hooks.session_deleted(session_id, profile_id)  # telemetry-hook

    def clear(self, profile_id: str) -> int:
        """Deletes all the profile's sessions. Returns how many there were.

        Their cached excerpts can never be used again and age out of the cache.
        """
        return self._store.clear_sessions(profile_id)

    def turns(
        self, profile_id: str, session_id: str, limit: int, offset: int = 0
    ) -> Page[PastTurn]:
        """The session's turns, oldest first."""
        return self._store.turns(profile_id, session_id, limit, offset)

    def turn(self, profile_id: str, session_id: str, turn_id: str) -> PastTurn:
        return self._store.turn(profile_id, session_id, turn_id)

    def profile_turns(self, profile_id: str, limit: int, offset: int = 0) -> Page[PastTurn]:
        """All the profile's turns across sessions, newest first."""
        return self._store.profile_turns(profile_id, limit, offset)

    # Practice attempts

    def add_attempt(
        self,
        profile_id: str,
        session_id: str,
        turn_id: str,
        question: str,
        reply: str,
        outcome: PracticeOutcome,
        concept_id: str | None = None,
        item_id: str | None = None,
    ) -> PracticeAttempt:
        """Stores the student's answer to a turn's practice question. Raises SessionNotFound."""
        attempt = PracticeAttempt(
            new_id(), profile_id, session_id, turn_id, question, reply, outcome, 0, now(),
            concept_id=concept_id, item_id=item_id,
        )
        number = self._store.add_attempt(attempt)
        return replace(attempt, attempt=number)

    def self_check(self, profile_id: str, attempt_id: str, check: SelfCheck) -> PracticeAttempt:
        """What the student said once they saw the right answer. Raises AttemptNotFound."""
        return self._store.set_self_check(profile_id, attempt_id, check, now())

    def attempts(self, profile_id: str, limit: int, offset: int = 0) -> Page[PracticeAttempt]:
        """The profile's practice attempts, newest first. Raises ProfileNotFound."""
        return self._store.attempts(profile_id, limit, offset)

    def has_attempt(self, profile_id: str, turn_id: str) -> bool:
        """Whether this turn's practice question was answered in its card."""
        return self._store.has_attempt(profile_id, turn_id)

    # Used by TurnService

    def add_turn(self, turn: PastTurn) -> int:
        return self._store.add_turn(turn)

    def finish_turn(self, turn: PastTurn) -> None:
        self._store.finish_turn(turn)

    def excerpts(self, session_id: str) -> dict[str, str]:
        with self._lock:
            return dict(self._excerpts.get(session_id, {}))

    def set_excerpts(self, session_id: str, excerpts: dict[str, str]) -> None:
        with self._lock:
            self._excerpts[session_id] = excerpts
            self._excerpts.move_to_end(session_id)
            while len(self._excerpts) > self._cached_sessions:
                self._excerpts.popitem(last=False)

    def _forget(self, session_id: str) -> None:
        with self._lock:
            self._excerpts.pop(session_id, None)
