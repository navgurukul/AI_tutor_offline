"""What the tutor stores: profiles, their sessions, and each session's turns.

    profile  a student on this device: a name and a class. Owns its sessions.
    session  one chat. Created with its first question (or explicitly), under one profile.
    turn     one question and its answer. Its id is the reference for everything the backend
             logged while answering it, and the primary key of the turns table.

The records are plain values; TutorStore persists them. Timestamps are UTC with
microseconds (so "most recent first" holds within a second), ids are UUIDv7 as 32 hex characters (common/ids.py).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol

from ai_tutor.rag.ports import Passage

InputMode = Literal["voice", "text"]
# How a student likes things explained, chosen when the tutor first meets them.
ExplainStyle = Literal["short", "steps"]
TurnState = Literal["streaming", "completed", "cancelled", "failed"]
FinishReason = Literal["stop", "length"]
# Before the first chat the student reads the privacy points, then agrees to the personal
# questions or skips them (frontend/src/features/privacy/).
PrivacyChoice = Literal["agreed", "skipped"]

MIN_CLASS, MAX_CLASS = 6, 12
DEFAULT_LANGUAGE: Final = "en-IN"
# What the tutor may remember of a student's interests: a few short words each. The app's
# picker offers five; the rest are room for what the tutor learns from the chat.
MAX_INTERESTS: Final = 8
INTEREST_MAX_CHARS: Final = 30
# Study notes the tutor learned from the chat ("finds fractions hard"): a few, short. The
# oldest goes when a new one comes and the list is full.
MAX_NOTES: Final = 6
NOTE_MAX_CHARS: Final = 80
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
    # What the student told the tutor: as the profile was made, in My Preferences, or in passing
    # in a question ("I love football"), which the online tutor learns (tutor/learning.py).
    interests: tuple[str, ...] = ()  # hobbies, as they read: "cricket", "cooking"
    hobbies: tuple[str, ...] = ()
    favourite_games: tuple[str, ...] = ()
    movie_preferences: tuple[str, ...] = ()
    explain_style: ExplainStyle | None = None
    onboarded_at: datetime | None = None  # None: the preferences nudge is not answered or put away yet
    notes: tuple[str, ...] = ()  # study notes, oldest first: "finds fractions hard"
    # Set only for the prompt (TutorStore.profile_for_prompt), split out of `notes` so the
    # online tutor reads them under their own heading: "wants to become a doctor".
    goals: tuple[str, ...] = ()
    strengths: tuple[str, ...] = ()
    difficulties: tuple[str, ...] = ()
    # Every interest, game and movie, newest first (last mentioned), for the reminder that
    # names the few to take an example from. Prompt only, like the three above.
    recent_interests: tuple[str, ...] = ()
    privacy: PrivacyAnswer | None = None  # None: the privacy points not answered yet

    @property
    def agreed_to_personal(self) -> bool:
        """The student said "I'm in" to the personal questions. Only then is what they enjoy,
        how they like things explained, what the tutor learned about them and what they have not
        shared yet sent online, or their words read online to learn more (privacy policy, "For
        an online answer"). Skipped, or not answered yet, none of it is."""
        return self.privacy is not None and self.privacy.choice == "agreed"

    @property
    def preferences_status(self) -> dict[str, Any]:
        """Check which preference categories are filled vs. skipped."""
        missing = []
        if not self.interests:
            missing.append("interests")
        if not self.favourite_games:
            missing.append("favourite_games")
        if not self.movie_preferences:
            missing.append("movie_preferences")
        return {
            "is_complete": len(missing) == 0,
            "missing_fields": missing,
        }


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
    # The curriculum concept the turn taught, where a reviewed chapter covers it.
    concept_id: str | None = None
    practice_item_id: str | None = None  # unused: practice questions are the model's
    # How a guardrail changed the answer, if one did: "crisis_card:en" or "crisis_card:hi" (the
    # support card, in that language, in place of an answer), "withdrawn" (an answer taken back
    # after some of it was shown) or "refused" (the model refused). The answer is then the card's
    # text or the safe reply, never what the model wrote. "distress_card:en" or ":hi": the model
    # wrote the support marker, and the card was shown above its reply, which is kept (its safe
    # reply, if the answer was also withdrawn).
    guardrail: str | None = None
    # Turn id of the answered practice card when this turn explains a practice answer.
    practice_turn_id: str | None = None
    # The chunk ids of the pages the answer cites, which are what the student sees: the excerpts
    # DeepSeek named in its app block (excerpts_used), () when it used none (it said so, or
    # passages.written_from_elsewhere found so). None: it did not say, so all of `sources` (offline, no block, or a turn from before 1 Dec 2026; online,
    # pages_unnamed then hides the book line). `sources` stays every page
    # the model read, which a follow-up ("make it simpler") and a practice answer key go back to.
    cited: tuple[str, ...] | None = None

    def cited_sources(self) -> tuple[Passage, ...]:
        """The pages the answer cites: the ones it named, or all it read when it named none."""
        if self.cited is None:
            return self.sources
        return tuple(passage for passage in self.sources if passage.chunk_id in self.cited)

    def not_from_books(self) -> bool:
        """As the module's not_from_books, for this turn."""
        return not_from_books(self.cited, self.sources, self.guardrail)

    def pages_unnamed(self) -> bool:
        """As the module's pages_unnamed, for this turn."""
        return self.status == "completed" and pages_unnamed(
            self.cited, self.sources, self.guardrail, self.model
        )


def not_from_books(
    cited: Sequence[str] | None, sent: Sequence[Passage], guardrail: str | None
) -> bool:
    """The model was sent textbook pages and used none of them (`cited` is (): it said so, or it
    did not say and its answer has next to nothing in common with them). The
    answer is from its general knowledge, and the app says so under it (#139: "What is inertia?"
    found only English and Social Science pages). False offline, where the model names no pages
    (`cited` is None), with no pages sent (a greeting), and where a guardrail wrote the reply."""
    return cited is not None and not cited and bool(sent) and guardrail is None


def pages_unnamed(
    cited: Sequence[str] | None, sent: Sequence[Passage], guardrail: str | None, model: str
) -> bool:
    """The online model was sent textbook pages and did not say which it used (`cited` is None:
    it left its block out, or the answer was cut off before it). Nobody knows whether the answer
    is from the textbook, so the app shows neither a book line nor "Not from your textbook"
    (#139). The pages still count as the answer's for examples and questions to ask next."""
    return (
        cited is None and bool(sent) and guardrail is None and model.startswith("openai_compat:")
    )


PracticeOutcome = Literal["right", "shown"]  # right: proved by code; shown: the answer was shown
SelfCheck = Literal["got_it", "missed"]  # what the student said after seeing the answer
ATTEMPT_NOT_FOUND = ("That answer is not in this conversation.", None)


@dataclass(frozen=True)
class PracticeAttempt:
    """A student's answer to the practice question a turn's answer ended with. Kept apart from
    the conversation, so what a student actually knows can be told from what they discussed."""

    attempt_id: str
    profile_id: str
    session_id: str
    turn_id: str  # the turn whose answer asked the question
    question: str
    reply: str
    outcome: PracticeOutcome
    attempt: int  # 1, 2, 3... for this turn's question
    created_at: datetime
    self_check: SelfCheck | None = None
    updated_at: datetime | None = None
    concept_id: str | None = None  # the curriculum concept the question was about
    item_id: str | None = None  # unused: practice questions are the model's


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
    def profile_for_prompt(self, profile_id: str) -> StudentProfile: ...  # ProfileNotFound
    def profiles(self, limit: int, offset: int) -> Page[StudentProfile]: ...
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

    # Practice attempts
    def add_attempt(self, attempt: PracticeAttempt) -> int:
        """Numbers the attempt for its turn, stores it and returns its number."""
        ...

    def set_self_check(
        self, profile_id: str, attempt_id: str, self_check: SelfCheck, updated_at: datetime
    ) -> PracticeAttempt: ...  # AttemptNotFound

    def attempts(self, profile_id: str, limit: int, offset: int) -> Page[PracticeAttempt]:
        """The profile's attempts, newest first."""
        ...

    def has_attempt(self, profile_id: str, turn_id: str) -> bool:
        """Whether the student answered this turn's practice question in its card."""
        ...

    def close(self) -> None: ...


def now() -> datetime:
    return datetime.now(UTC)
