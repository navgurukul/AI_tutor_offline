"""What the tutor stores: profiles, their sessions, and each session's turns.

    profile  a student on this device: a name and a class. Owns its sessions.
    session  one chat. Created with its first question (or explicitly), under one profile.
    turn     one question and its answer. Its id is the reference for everything the backend
             logged while answering it, and the primary key of the turns table.

The records are plain values; TutorStore persists them. Timestamps are UTC with
microseconds (so "most recent first" holds within a second), ids are UUIDv7 as 32 hex characters (common/ids.py).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, Protocol

from ai_tutor.rag.ports import Passage

InputMode = Literal["voice", "text"]
TurnState = Literal["streaming", "completed", "cancelled", "failed"]
FinishReason = Literal["stop", "length"]
# Before the first chat the student reads the privacy points, then agrees to the personal
# questions or skips them (frontend/src/features/privacy/).
PrivacyChoice = Literal["agreed", "skipped"]

MIN_CLASS, MAX_CLASS = 6, 12
DEFAULT_LANGUAGE: Final = "en-IN"
TITLE_MAX_CHARS: Final = 120

# (detail, hint) of the errors a student can meet.
PROFILE_NOT_FOUND = ("That profile is not on this device.", "Pick a profile or create a new one.")
NAME_TAKEN = ("Another profile already uses this name.", "Choose a different name.")
SESSION_NOT_FOUND = ("This conversation has ended.", "Start a new chat to keep going.")
TURN_NOT_FOUND = ("That question is not in this conversation.", None)


class Unset:
    """Marks a field a partial update leaves as it is (as opposed to setting it to None).
    Use the one UNSET instance and compare with `is`."""

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


UNSET: Final = Unset()


@dataclass(frozen=True)
class PrivacyAnswer:
    """The privacy policy version the student was shown, what they chose, and when.

    A newer policy version in the app means the points are shown again.
    """

    version: str
    choice: PrivacyChoice
    answered_at: datetime


@dataclass(frozen=True)
class StudentProfile:
    profile_id: str
    name: str  # unique on the device, ignoring case
    class_level: int  # CBSE class, 6 to 12
    avatar: str | None
    created_at: datetime
    updated_at: datetime
    privacy: PrivacyAnswer | None = None  # None: the privacy points not answered yet


@dataclass(frozen=True)
class Session:
    session_id: str
    profile_id: str
    class_level: int  # the profile's class when the session began; its turns are taught at it
    subject: str | None  # None: any subject
    language: str  # BCP 47 tag; the answer language once the prompts support more than one
    title: str | None  # the first question unless the student renames the chat
    turn_count: int
    created_at: datetime
    updated_at: datetime  # last activity: a turn, or an edit


@dataclass
class PastTurn:
    """A turn as stored. TurnService fills in the outcome as the turn ends."""

    turn_id: str
    session_id: str
    profile_id: str
    seq: int  # 1, 2, 3... within the session
    question: str
    input_mode: InputMode
    subject: str | None  # the subject the turn was searched and asked in, if any
    class_level: int
    model: str
    created_at: datetime
    status: TurnState = "streaming"
    answer: str | None = None
    finish_reason: FinishReason | None = None
    error_code: str | None = None
    sources: tuple[Passage, ...] = ()
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    retrieval_ms: int | None = None
    prefill_ms: int | None = None
    ttft_ms: int | None = None
    total_ms: int | None = None
    completed_at: datetime | None = None
    # How a guardrail changed the answer, if one did: "crisis_card:en" or "crisis_card:hi" (the
    # support card, in that language, in place of an answer), "withdrawn" (an answer taken back
    # after some of it was shown) or "refused" (the model refused). The answer is then the card's
    # text or the safe reply, never what the model wrote.
    guardrail: str | None = None


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    has_more: bool


class TutorStore(Protocol):
    """Durable storage for profiles, sessions and turns.

    Every session and turn lookup is scoped to its owner, so an id from another profile is
    simply not found. Deleting a profile deletes its sessions and turns; deleting a session
    deletes its turns.
    """

    # Profiles
    def add_profile(self, profile: StudentProfile) -> None: ...  # ProfileNameTaken
    def profile(self, profile_id: str) -> StudentProfile: ...  # ProfileNotFound
    def profiles(self, limit: int, offset: int) -> Page[StudentProfile]: ...
    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | Unset = UNSET,
        class_level: int | Unset = UNSET,
        avatar: str | None | Unset = UNSET,
        updated_at: datetime,
    ) -> StudentProfile: ...
    def set_privacy(self, profile_id: str, answer: PrivacyAnswer) -> StudentProfile: ...
    def delete_profile(self, profile_id: str) -> None: ...

    # Sessions
    def add_session(self, session: Session) -> None: ...
    def session(self, profile_id: str, session_id: str) -> Session: ...  # SessionNotFound
    def sessions(self, profile_id: str, limit: int, offset: int) -> Page[Session]: ...
    def update_session(
        self,
        profile_id: str,
        session_id: str,
        *,
        subject: str | None | Unset = UNSET,
        title: str | None | Unset = UNSET,
        updated_at: datetime,
    ) -> Session: ...
    def delete_session(self, profile_id: str, session_id: str) -> None: ...
    def clear_sessions(self, profile_id: str) -> int: ...

    # Turns
    def add_turn(self, turn: PastTurn) -> int:
        """Numbers the turn in its session, stores it and counts it. Returns its seq."""
        ...

    def finish_turn(self, turn: PastTurn) -> None:
        """Stores how the turn ended. Must not raise: it runs in cleanup code."""
        ...

    def turn(self, profile_id: str, session_id: str, turn_id: str) -> PastTurn: ...
    def turns(self, profile_id: str, session_id: str, limit: int, offset: int) -> Page[PastTurn]:
        ...

    def profile_turns(self, profile_id: str, limit: int, offset: int) -> Page[PastTurn]: ...

    def close(self) -> None: ...


def now() -> datetime:
    return datetime.now(UTC)
