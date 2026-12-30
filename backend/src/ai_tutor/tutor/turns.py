"""TurnService: one question, answered from the textbook (02 §5).

A turn runs in two steps so the API can keep the contract's promise (03 §3): `start` checks
everything that must hold before an answer streams and raises a plain error otherwise, then
`run` streams the turn's events. `start` also claims the tutor for its turn, so a second
question sent meanwhile is refused there, as a plain error, and never in the middle of a stream.
Closing `run` early, as when the student presses Stop, closes the model's stream, which stops
the generation and frees the CPU.

Every turn that starts leaves one TurnRecord, timings and sizes only, through the TurnLog
(15 §4). Its clock starts when `start()` is called, which is "the backend receives the question"
in 01 §5.1, so the model health check counts toward the wait. A turn whose `run` never begins,
as when its client went away first, is recorded as cancelled when the next question replaces
it, or at `close`.
"""

import asyncio
import contextlib
import contextvars
import logging
import math
import re
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal

from ai_tutor.common import logs, machine
from ai_tutor.common.errors import (
    ContentRefused,
    ModelTimeout,
    ModelUnavailable,
    TurnInProgress,
    TutorError,
)
from ai_tutor.common.ids import new_id
from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.telemetry import (
    NoTurnLog,
    PromptCapture,
    TurnLog,
    TurnRecord,
    TurnStage,
    TurnStatus,
)
from ai_tutor.curriculum import Curriculum, teaching_notes
from ai_tutor.guardrails import (
    CARE_NOTE,
    HIDDEN_QUESTION,
    PERSONAL_DETAILS_NOTE,
    REFUSED_REPLY,
    WITHDRAWN_REPLY,
    InputCheck,
    OutputFilter,
    Redactor,
    SupportCard,
    SupportMarker,
    check_question,
    computer_name,
    may_repeat,
    stated_names,
    support_card,
)
from ai_tutor.llm import ChatEvent, ChatMessage, ChatModel, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.rag import KnowledgeBase, Passage, RetrievalQuery, RetrievalResult
from ai_tutor.tutor.followups import _ASKING, is_follow_up, names_no_topic, topic_question
from ai_tutor.tutor.interactions import (
    MAX_PRACTICE_REPLY_WORDS,
    STYLED,
    ReplyTo,
    asks_for_more,
    asks_to_be_quizzed,
    choose_interaction,
    ends_with_question,
    fits_practice_question,
    is_greeting,
    is_new_request,
    is_question,
    is_short_reply,
    feelings_language,
    tells_feelings,
)
from ai_tutor.tutor.closings import ClosingFilter
from ai_tutor.tutor.labels import LabelFilter
from ai_tutor.tutor.openers import OpenerFilter
from ai_tutor.tutor.memory.service import MemoryService
from ai_tutor.tutor.passages import (
    _stems,
    format_excerpts,
    prompt_passages,
    written_from_elsewhere,
)
from ai_tutor.tutor.practice import (
    AppBlock,
    PracticeFilter,
    answer_body,
    marked_open_practice,
    practice_question,
)
from ai_tutor.tutor.quiz_topic import UNREADABLE, named_topic
from ai_tutor.tutor.prompts import (
    StudentContext,
    TemplateSet,
    build_messages,
    student_context,
    system_prefix,
)
from ai_tutor.tutor.records import InputMode, PastTurn, Session, not_from_books, now, pages_unnamed
from ai_tutor.tutor.remote_prompts import OnlinePrompts
from ai_tutor.tutor.sessions import SessionService
from ai_tutor.telemetry import hooks

logger = logging.getLogger(__name__)

BUSY = ("The tutor is still answering the last question.", "Wait for it to finish, or press Stop.")
CUT_SHORT = ("The answer stopped before it was finished.", "Please ask again.")
# Said instead of an answer when nothing in the books is close enough. A small model asked
# without excerpts answers from its own knowledge, and too often wrongly.
NOT_IN_BOOKS = (
    "I couldn’t find this in your Class {grade} books. "
    "Try asking it another way, or ask your teacher."
)
# Offline, to a request to be quizzed, written by code with no model call (#89). The laptop's
# 2B asked "which of the following…?" with its options cut, and repeated the question just
# answered (review of #92), so offline quizzes wait for a question code builds from the book.
QUIZ_OFFLINE = (
    "I can't make quiz questions offline yet. Ask me anything from your lessons and I'll "
    "explain it."
)
# The same, naming what the chat's last answer was about: "from your lessons" left the student
# with nothing to ask, and "Can you explain the various questions?" found unrelated pages.
QUIZ_OFFLINE_ON = (
    "I can't make quiz questions offline yet. Ask me anything about {topic} and I'll explain it."
)
# Page headings that name a box, not a topic: "More to Know!", "Activity 6.2", "Do You Know?".
_NOT_A_TOPIC = re.compile(
    r"^(?:more to know|activity|do you|question|questions|think|what you have learnt|"
    r"exercises?|chapter|revise|meet a|ready to|the quest|the journey|none|table|figure|fig|"
    r"text\s*book|book)\b",
    re.IGNORECASE,
)
# How a reply ends when its practice question, only the last one with new numbers, is dropped.
REPEAT_OFFER = "Would you like a harder question on this, or shall we go to the next idea?"
# Before the student's request for the answer to the last answer's practice question. The
# model is never given the student's own answer: asked to, a small model calls a wrong answer
# right. It only explains the right one, and the student compares it with theirs.
PRACTICE_NOTE = (
    "The student has answered the practice question at the end of your last answer, and wants "
    "to see the right answer to compare with their own. Explain the correct answer to that "
    "practice question simply, in two or three short sentences. You have not seen their "
    "answer, so never say or hint that it was right, wrong or on the right track. Do not ask "
    "a new practice question."
)


def _simplify_note(target: PastTurn) -> str:
    """Bind Make It Simpler to the targeted turn's original question and answer."""
    body = answer_body(target.answer or "")
    if not body:
        return (
            f'The student tapped "Make It Simpler" on the answer to: "{target.question}". '
            "Explain ONLY that topic in simpler, clearer words grounded in the textbook excerpts. "
            "Do NOT simplify or refer to any other or newer answers in the conversation."
        )
    return (
        f'The student tapped "Make It Simpler" on this earlier answer (original question: '
        f'"{target.question}"):\n"{body}"\n'
        "Explain ONLY that specific answer in simpler, clearer words grounded in the "
        "textbook excerpts. Do NOT simplify or refer to any other or newer answers in the "
        "conversation."
    )


def _practice_note(question: str | None) -> str:
    if not question:
        return PRACTICE_NOTE
    return (
        f'The student has answered the practice question "{question}", and wants '
        "to see the right answer to compare with their own. Explain the correct answer to this "
        "specific practice question simply, in two or three short sentences, grounded in the "
        "textbook excerpts. You have not seen their answer, so never say or hint that it was "
        "right, wrong or on the right track. Do not ask a new practice question."
    )


# The usage of an answer no model wrote, or whose counts never arrived.
_NO_USAGE = UsageReport(0, 0, None, None, None)
# How many earlier questions are looked through for the topic a follow-up is about.
_TOPIC_LOOKBACK = 6

# An accepted turn starts streaming within milliseconds. One whose client went away in between
# never starts, and must not keep the tutor busy for good.
_START_WITHIN_S = 10.0

# Set to 0 to restore sentence-only streaming. To remove the feature, delete _LivePreview,
# _live_checked_stream, and the provisional branch in run; keep the normal filter branch.
EARLY_RELEASE_WORDS = 20

# How long a prime is trusted after it was last primed or used (TurnService._prime). Ollama
# drops its checkpoints when it unloads or restarts the model, which the API cannot see.
_PRIME_FRESH_S = 10 * 60


@dataclass(frozen=True)
class GenerationSettings:
    temperature: float = 0.3
    max_tokens: int = 1600  # permits a complete multi-section Class 11 explanation


@dataclass(frozen=True)
class ContextSettings:
    passage_max_chars: int = 600
    budget_chars: int = 1000  # every character of excerpt delays the first word
    # How many of the passages found the prompt may hold, best first; None, all of them
    # (knowledge_base.k). Lets the online prompt hold more than the local one.
    passages: int | None = None
    history_turns: int = 1  # earlier exchanges of this chat the prompt carries
    # Each earlier answer but the last cut to about this many characters; None, kept whole.
    # The last is kept whole: a follow-up or a practice answer is about all of it.
    history_answer_max_chars: int | None = None

    def __post_init__(self) -> None:
        if self.history_answer_max_chars is not None and self.history_answer_max_chars < 100:
            raise ProfileError("context.history_answer_max_chars: expected at least 100")
        if self.passages is not None and self.passages < 1:
            raise ProfileError("context.passages: expected at least 1")
        if not 0 <= self.history_turns <= 10:
            raise ProfileError("context.history_turns: expected a value from 0 to 10")


@dataclass(frozen=True)
class PromptSettings:
    template_set: str = "poc-v1"
    # Which gateway versions an online prompt is fetched from (#79): dev in a developer's
    # checkout, prod in an installed app. Only [prompts.online] uses it.
    channel: str = "prod"
    # The prod version a release installer was built with (#79), from its launcher.json: the app
    # asks for at least this one and never uses an older one. None in a checkout or test build.
    min_version: int | None = None

    def __post_init__(self) -> None:
        if self.channel not in ("dev", "prod"):
            raise ProfileError(f"prompts.channel: expected dev or prod, not {self.channel!r}")
        if self.min_version is not None and self.min_version < 1:
            raise ProfileError(
                f"prompts.min_version: expected a positive number, not {self.min_version!r}"
            )


@dataclass(frozen=True)
class TurnPolicy:
    generation: GenerationSettings = field(default_factory=GenerationSettings)
    context: ContextSettings = field(default_factory=ContextSettings)
    prompts: PromptSettings = field(default_factory=PromptSettings)
    # How a hybrid chat model's online model is asked. It does not run on the laptop, so a
    # longer prompt costs the student no time. None: asked exactly as the local model.
    online: "TurnPolicy | None" = None


@dataclass(frozen=True)
class _Prompt:
    """One model's prompt for a turn, and what went into it."""

    request: ChatRequest
    template_set: str
    passages: tuple[Passage, ...]
    excerpts_chars: int
    history_msgs: int


@dataclass(frozen=True)
class AcceptedTurn:
    turn_id: str
    session: Session
    question: str
    seq: int
    created_at: datetime
    received: float  # time.perf_counter() when start() was called: the turn's clock starts here
    accept_ms: int
    past: PastTurn  # the stored turn, filled in as the turn runs and saved as it ends
    new_session: bool  # the session was created for this turn
    # What the student told the tutor about themselves, as the prompt says it.
    student: StudentContext = field(default_factory=StudentContext)
    keep_pages: bool = False  # answered from the pages of the question it follows, unsearched
    practice_answer: bool = False  # the student's answer to a practice question
    practice_turn_id: str | None = None  # turn id of the answered practice card, when given
    simplify_turn_id: str | None = None  # turn id of the answer clicked for Make It Simpler
    check: InputCheck = field(default_factory=InputCheck)  # what L1 found in the question
    allow_provisional: bool = False


@dataclass(frozen=True)
class TurnStarted:
    turn_id: str
    session_id: str
    profile_id: str
    seq: int
    subject: str | None
    class_level: int
    model: str
    created_at: datetime


@dataclass(frozen=True)
class SourcesFound:
    sources: tuple[Passage, ...]  # what the model is given, after the budget
    context_chars: int
    retrieval_ms: int
    follow_up: bool = False  # searched together with the question it follows


@dataclass(frozen=True)
class AnswerDelta:
    text: str


@dataclass(frozen=True)
class AnswerProvisional:
    text: str


@dataclass(frozen=True)
class AnswerRetract:
    reason: Literal["dropped", "error"]


@dataclass(frozen=True)
class _CheckedChunk:
    text: str
    marker_found: bool
    dropped: int
    withdrawn: bool


@dataclass(frozen=True)
class _PreparedChunk:
    text: str


class _LivePreview:
    """A cumulative preview of text that has passed the streaming filters."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.pending = ""
        self.text = ""
        self.words = 0
        self.stopped = False

    def feed(self, chunk: str) -> list[str]:
        if self.stopped:
            return []
        self.pending += chunk
        before = self.text
        while match := re.match(r"\s*\S+\s+", self.pending):
            token = match.group()
            if "\n" in token:
                token = token[:token.index("\n")]
                self.stopped = True
                if not token.strip():
                    break
            word = token.strip()
            punctuation = re.search(r"[.,;?!।]", word)
            self.pending = self.pending[match.end():]
            if punctuation and punctuation.start() != len(word) - 1:
                self.stopped = True
                break
            self.text += token
            self.words += 1
            if punctuation or self.stopped or self.words >= self.limit:
                self.stopped = True
                break
        if not self.text and self.pending.isspace():
            self.pending = ""
        if not self.stopped:
            punctuation = re.search(r"[.,;?!।\n]", self.pending)
            if punctuation and (
                punctuation.group() == "\n" or punctuation.start() < len(self.pending) - 1
            ):
                self.stopped = True
        return [self.text.lstrip()] if self.text != before else []


async def _live_checked_stream(
    stream: AsyncGenerator[ChatEvent, None],
    prepare: Callable[[str], tuple[str, bool]],
    check: Callable[[str], _CheckedChunk],
    limit: int,
) -> AsyncGenerator[AnswerProvisional | _CheckedChunk | Completed, None]:
    """Filter before preview; keep sentence verification off the model-reader's event loop."""
    incoming: asyncio.Queue[_PreparedChunk | Completed | Exception | None] = asyncio.Queue()
    outgoing: asyncio.Queue[AnswerProvisional | _CheckedChunk | Completed | Exception | None] = (
        asyncio.Queue()
    )
    preview = _LivePreview(limit)

    async def read_model() -> None:
        try:
            async with aclosing(stream):
                async for event in stream:
                    if isinstance(event, TextDelta):
                        filtered, marker_found = prepare(event.text)
                        if marker_found:
                            outgoing.put_nowait(_CheckedChunk("", True, 0, False))
                        incoming.put_nowait(_PreparedChunk(filtered))
                        for text in preview.feed(filtered):
                            outgoing.put_nowait(AnswerProvisional(text))
                    else:
                        incoming.put_nowait(event)
        except Exception as error:
            incoming.put_nowait(error)
        else:
            incoming.put_nowait(None)

    async def verify() -> None:
        while True:
            event = await incoming.get()
            if not isinstance(event, _PreparedChunk):
                outgoing.put_nowait(event)
                if not isinstance(event, Completed):
                    return
                continue
            try:
                checked = await asyncio.to_thread(check, event.text)
            except Exception as error:
                preview.stopped = True
                outgoing.put_nowait(error)
                return
            if checked.text or checked.dropped or checked.withdrawn:
                preview.stopped = True
            outgoing.put_nowait(checked)
            if checked.withdrawn:
                outgoing.put_nowait(None)
                return

    reader = asyncio.create_task(read_model())
    verifier = asyncio.create_task(verify())
    try:
        while True:
            event = await outgoing.get()
            if event is None:
                return
            if isinstance(event, Exception):
                raise event
            yield event
    finally:
        reader.cancel()
        verifier.cancel()
        await asyncio.gather(reader, verifier, return_exceptions=True)


@dataclass(frozen=True)
class SupportCardShown:
    """The crisis support card. In place of an answer when the student's message matched the
    crisis list (guardrails L1): no model is asked, and the turn ends with AnswerFinished, whose
    answer is the card's text. Or, `after_answer`, with the reply when the model wrote the
    support marker (guardrails/marker.py): it comes as soon as the marker is read, before the
    reply's words, which stay and answer only how the student feels; AnswerFinished follows."""

    card: SupportCard
    after_answer: bool = False


@dataclass(frozen=True)
class PersonalDetailsNoted:
    """The question held personal details. They were replaced in what went online; the UI
    shows `note` once a session."""

    note: str
    kinds: tuple[str, ...]  # "name", "phone", "id", "email", "link", "address"


@dataclass(frozen=True)
class AnswerWithdrawn:
    """Everything shown of the answer so far is taken back, speech stops, and `replacement`
    is shown and spoken in its place. The turn then ends with AnswerFinished, whose answer is
    `replacement`."""

    replacement: str
    reason: Literal["blocked", "refused"]  # by the output filter (L4), or by the model itself


@dataclass(frozen=True)
class TurnTimings:
    retrieval_ms: int
    prefill_ms: int | None
    ttft_ms: int | None  # question received to first answer word
    total_ms: int  # question received to last answer word


@dataclass(frozen=True)
class AnswerFinished:
    turn_id: str
    answer: str
    finish_reason: Literal["stop", "length"]
    usage: UsageReport
    timings: TurnTimings
    model: str  # the model that wrote it: with a hybrid model, the online or the local one
    guardrail: str | None = None  # as PastTurn.guardrail
    # The pages the answer cites, when they are fewer than SourcesFound's: the online model named
    # the excerpts it used (PastTurn.cited). None: as SourcesFound.
    cited: tuple[Passage, ...] | None = None
    # Sent textbook pages, the online model said it used none: answered from general knowledge
    # (records.not_from_books). The app says so under the answer.
    not_from_books: bool = False
    # Sent textbook pages, the online model did not say which it used (records.pages_unnamed):
    # the app shows no book line, and does not say the answer is not from the textbook either.
    pages_unnamed: bool = False


TurnEvent = (
    TurnStarted
    | SourcesFound
    | AnswerDelta
    | AnswerProvisional
    | AnswerRetract
    | AnswerFinished
    | SupportCardShown
    | PersonalDetailsNoted
    | AnswerWithdrawn
)


class TurnService:
    """Runs turns one at a time: two generations on four cores make both slow (02 §6)."""

    def __init__(
        self,
        chat: ChatModel,
        knowledge: KnowledgeBase,
        sessions: SessionService,
        policy: TurnPolicy,
        turn_log: TurnLog | None = None,
        curriculum: Curriculum | None = None,
        memory: MemoryService | None = None,
        online_prompts: OnlinePrompts | None = None,
    ) -> None:
        self._chat = chat
        self._curriculum = curriculum or Curriculum()
        self._knowledge = knowledge
        self._sessions = sessions
        self._policy = policy
        self._turn_log = turn_log or NoTurnLog()
        self._memory = memory
        self._templates = TemplateSet.load(policy.prompts.template_set)
        self._online_templates = (
            TemplateSet.load(policy.online.prompts.template_set) if policy.online else None
        )
        # The online set fetched from the gateway when there is one (remote_prompts.py); the
        # bundled one above otherwise, and whenever the fetched one is missing or refused.
        self._online_prompts = online_prompts if self._online_templates is not None else None
        self._gate = asyncio.Lock()
        self._claimed: str | None = None  # the turn start() accepted and run() has not begun
        self._claimed_at = math.inf  # when start() accepted it; inf while start() still checks
        # That turn once accepted, with its context, so its record carries its own request's ids.
        self._waiting: tuple[AcceptedTurn, contextvars.Context] | None = None
        self._last_ended: float | None = None  # time.perf_counter() when the last turn ended
        # The system prefix the engine was last primed with; a question that starts with it
        # keeps it primed. _can_prime turns False once the engine says it cannot be primed.
        self._primed: str | None = None
        self._primed_at = -math.inf  # time.perf_counter() when it was last primed or used
        self._can_prime = True
        self._priming: tuple[str, asyncio.Task[None]] | None = None  # the prime being sent
        self._prime_tasks: set[asyncio.Task[None]] = set()
        # Replaced, with any name the student gives, in everything sent to the online model.
        self._computer_name = computer_name()

    async def start(
        self,
        profile_id: str,
        session_id: str | None,
        question: str,
        input_mode: InputMode = "text",
        subject: str | None = None,
        *,
        keep_pages: bool = False,
        practice_answer: bool = False,
        practice_turn_id: str | None = None,
        simplify_turn_id: str | None = None,
    ) -> AcceptedTurn:
        """Accepts a question if the profile (and the session, when given) exists, no turn is
        running and the model is up.

        Without a `session_id` it starts a new session, in `subject` if given, once the question
        is accepted, so a refused first question leaves no empty session behind. `subject` on a
        question to an existing session searches that one question in it; None keeps the
        session's subject, which may itself be None: any subject.

        Raises ProfileNotFound, SessionNotFound, TurnInProgress or ModelUnavailable otherwise,
        before anything has streamed.
        """
        received = time.perf_counter()
        hooks.turn_begin(profile_id)  # telemetry-hook
        logs.profile_id.set(profile_id)
        logs.session_id.set(session_id)
        try:
            profile = self._sessions.profile_for_prompt(profile_id)
            existing = None if session_id is None else self._sessions.get(profile_id, session_id)
            turn_id, health_ms = await self._claim()
        except TutorError as error:
            log_event(logger, "turn.refused", f"turn refused: {error.code}", code=error.code)
            raise

        question = question.strip()
        # L1, before the question is stored: after a strong crisis match the student's words are
        # not kept (D-15), so the next student on a shared laptop can't read them.
        checking_input = time.perf_counter()
        check = check_question(question)
        # Feelings no crisis list has ("I feel so alone, nothing makes sense"): a weak match, so
        # code shows the card. DeepSeek judged that one below "deep distress" and wrote no
        # marker, online or after a Your turn question (issue #141); the laptop's model never does.
        # Hindi or Hinglish feelings get the Hindi card. A lesson question with a feeling word
        # ("I was scared of snakes, are they reptiles?") is left to the model's marker.
        if check.crisis is None and (feeling := feelings_language(question)) is not None:
            check = replace(
                check, crisis="weak", language="hi" if feeling == "hi" else check.language
            )
        log_event(
            logger, "turn.filter_timing", filter="input",
            processing_ms=round((time.perf_counter() - checking_input) * 1000, 3),
            first_output_ms=None,
        )
        session: Session | None = existing
        try:
            if session is None:
                session = self._sessions.create(profile_id, subject)
            logs.session_id.set(session.session_id)
            resolved_practice_turn_id = (
                practice_turn_id if (practice_answer and existing is not None) else None
            )
            past = PastTurn(
                turn_id=turn_id,
                session_id=session.session_id,
                profile_id=profile_id,
                seq=0,
                question=HIDDEN_QUESTION if check.crisis == "strong" else question,
                input_mode=input_mode,
                subject=subject or session.subject,
                class_level=session.class_level,
                model=self._chat.id,
                created_at=now(),
                practice_turn_id=resolved_practice_turn_id,
            )
            seq = self._sessions.add_turn(past)
        except BaseException:
            self._claimed = None
            if self._memory is not None:
                try:
                    self._memory.chat_ended()
                except Exception as error:
                    log_event(
                        logger, "memory.hook_failed", reason=type(error).__name__,
                        level=logging.WARNING,
                    )
            if existing is None and session is not None:
                with contextlib.suppress(Exception):  # the store is likely what failed
                    self._sessions.delete(profile_id, session.session_id)
            raise
        accept_ms = _ms_since(received, time.perf_counter())
        hooks.turn_accepted(turn_id, session, seq)  # telemetry-hook
        log_event(
            logger,
            "turn.stage",
            stage="accepted",
            at_ms=accept_ms,
            health_ms=health_ms,
            seq=seq,
            question_chars=len(question),
            input_mode=input_mode,
            new_session=existing is None,
        )
        # What the student enjoys, how they like things explained, what the tutor learned about
        # them and what they have not shared yet reach DeepSeek only if they agreed to the
        # personal questions (privacy policy, "For an online answer"): otherwise it is neither
        # told their hobbies nor asked to find out more, and the reviewed notes give their
        # everyday example, not one for a hobby. A style saved anyway (in My Preferences, before
        # switching to skip on the Privacy page, or on a profile made before #32) stays on the
        # laptop, for its own model, but only when the online model has a prompt of its own:
        # without [*.online] sections a hybrid model sends the laptop's prompt online as it is.
        laptop_style = profile.explain_style if self._policy.online is not None else None
        student = (
            student_context(
                profile.interests,
                profile.explain_style,
                session.language,
                profile.notes,
                hobbies=profile.hobbies,
                favourite_games=profile.favourite_games,
                movie_preferences=profile.movie_preferences,
                missing_fields=profile.preferences_status["missing_fields"],
                strengths=profile.strengths,
                difficulties=profile.difficulties,
                recent_interests=profile.recent_interests,
            )
            if profile.agreed_to_personal
            else student_context((), laptop_style, session.language, style_online=False)
        )
        turn = AcceptedTurn(
            turn_id, session, question, seq, past.created_at, received, accept_ms, past,
            new_session=existing is None,
            student=student,
            keep_pages=keep_pages and existing is not None,
            practice_answer=practice_answer and existing is not None,
            practice_turn_id=past.practice_turn_id,
            simplify_turn_id=(
                simplify_turn_id if (not practice_answer and existing is not None) else None
            ),
            check=check,
        )
        if check.label:
            log_event(logger, "guardrail.input", found=check.label, language=check.language)
        self._waiting = (turn, contextvars.copy_context())
        return turn

    def close(self) -> None:
        """Records a turn still waiting for its answer to start. Call it at shutdown."""
        self._abandon()

    async def _claim(self) -> tuple[str, int]:
        if self._busy():
            raise TurnInProgress(*BUSY)
        self._abandon()  # a turn accepted earlier whose answer never started: this one replaces it
        if self._memory is not None:
            try:
                self._memory.chat_started()
            except Exception as error:
                log_event(logger, "memory.hook_failed", reason=type(error).__name__, level=logging.WARNING)
        turn_id = new_id()
        self._claimed, self._claimed_at = turn_id, math.inf  # before the first await
        checking = time.perf_counter()
        try:
            health = await self._chat.health()
            if health.status == "unavailable":
                raise ModelUnavailable(
                    health.detail or "The AI model isn't available.", health.hint
                )
        except BaseException:
            self._claimed = None
            if self._memory is not None:
                try:
                    self._memory.chat_ended()
                except Exception as error:
                    log_event(logger, "memory.hook_failed", reason=type(error).__name__, level=logging.WARNING)
            raise
        self._claimed_at = time.monotonic()
        logs.turn_id.set(turn_id)
        return turn_id, _ms_since(checking, time.perf_counter())

    async def run(self, turn: AcceptedTurn) -> AsyncGenerator[TurnEvent, None]:
        """Retrieves, builds the prompt and streams the answer, as events."""
        if self._claimed != turn.turn_id:  # it waited too long, and another turn was accepted
            log_event(logger, "turn.refused", "turn refused: replaced", code=TurnInProgress.code)
            raise TurnInProgress(*BUSY)
        async with self._gate:
            self._claimed, self._waiting = None, None
            session, past = turn.session, turn.past
            logs.profile_id.set(session.profile_id)
            logs.session_id.set(session.session_id)
            logs.turn_id.set(turn.turn_id)
            meter = self._meter(turn)
            request: ChatRequest | None = None
            used: _Prompt | None = None  # the prompt of the model that answered, once known
            parts: list[str] = []
            sent: list[Passage] = []
            answered_online: bool | None = None
            guardrail: str | None = None  # stored with the turn (PastTurn.guardrail)
            cited: tuple[str, ...] | None = None  # stored with the turn (PastTurn.cited)
            filter_time: dict[str, float] = {}
            filter_started: dict[str, float] = {}
            filter_first_output: dict[str, float] = {}

            def timed_filter(name: str, operation: Callable[[str], str], value: str) -> str:
                started = time.perf_counter()
                if value:
                    filter_started.setdefault(name, started)
                try:
                    result = operation(value)
                finally:
                    filter_time[name] = filter_time.get(name, 0.0) + time.perf_counter() - started
                if result and name in filter_started and name not in filter_first_output:
                    filter_first_output[name] = time.perf_counter() - filter_started[name]
                return result

            meter.guardrail_in = turn.check.label
            try:
                yield TurnStarted(
                    turn.turn_id,
                    session.session_id,
                    session.profile_id,
                    turn.seq,
                    past.subject,
                    past.class_level,
                    self._chat.id,
                    turn.created_at,
                )

                if turn.check.crisis == "strong":
                    # L1: the support card, written by us. No model is asked, and nothing about
                    # this message leaves the laptop.
                    card = support_card(turn.check.language)
                    shown = time.perf_counter()
                    meter.retrieved(RetrievalResult((), 0), 0, 0, asked=shown, answered=shown)
                    meter.token()
                    yield SupportCardShown(card)
                    parts.append(card.text())
                    guardrail = f"crisis_card:{card.language}"
                    meter.finished(Completed(_NO_USAGE, "stop"))
                    meter.status = "completed"
                    yield AnswerFinished(
                        turn.turn_id, card.text(), "stop", meter.usage(), meter.timings(),
                        self._chat.id, guardrail=guardrail,
                    )
                    return

                # L1: personal details are replaced in everything sent online; the student is
                # told once a session (the UI decides) that there is no need to share them.
                # Names: the laptop's, and any the student gave in this chat ("my name is
                # Amit"), so a name said once is replaced in later turns too. Not the profile's
                # name: the app suggests one ("Lucky Penguin") and the tutor calls the student by it.
                earlier = self._earlier(turn)
                said = stated_names(turn.question, *(t.question for t in earlier))
                redact = Redactor([self._computer_name, *said])
                mine = redact(turn.question)
                if mine.kinds:
                    meter.guardrail_in = meter.guardrail_in or "personal_details"
                    yield PersonalDetailsNoted(PERSONAL_DETAILS_NOTE, tuple(sorted(mine.kinds)))

                asked = time.perf_counter()
                replies_to = self._reply_to_tutor(turn)
                practice_target = self._practice_target(turn)
                simplify_target = self._simplify_target(turn)
                topic = (
                    simplify_target
                    if simplify_target is not None
                    else None
                    if practice_target is not None
                    else self._topic(turn, replying=replies_to is not None)
                )
                target_question = (
                    practice_question(practice_target.answer)
                    if practice_target is not None and practice_target.answer
                    else None
                )
                interaction = choose_interaction(
                    turn.question,
                    practice_answer=turn.practice_answer,
                    follow_up=topic is not None,
                    keep_pages=turn.keep_pages,
                    replies_to=replies_to,
                    practice_due=self._practice_due(turn),
                )
                meter.interaction = interaction
                log_event(logger, "turn.interaction", interaction=interaction)
                # "Quiz me", offline: the fixed reply. Not for a student who may be struggling
                # ("I am so stressed, quiz me"): the care reply comes first. Online: as before.
                quiz_offline = (
                    not turn.practice_answer
                    and replies_to != "practice"
                    and turn.check.crisis is None
                    and asks_to_be_quizzed(turn.question)
                    and not await self._chat.online_ready()
                )
                if quiz_offline:
                    log_event(logger, "turn.quiz_offline")
                search = (
                    f"{practice_target.question} {target_question or ''}".strip()
                    if practice_target is not None
                    else f"{topic.question} {turn.question}" if topic else turn.question
                )
                # The turn whose pages this one reuses, unsearched: what it cites follows that
                # turn's (_keeps_citation).
                kept_from = (
                    self._kept_from(turn, topic, practice_target, simplify_target)
                    if (
                        turn.keep_pages
                        or turn.practice_turn_id is not None
                        or turn.simplify_turn_id is not None
                    )
                    else None
                )
                kept = kept_from.sources if kept_from is not None else ()
                if not kept:
                    kept_from = None  # searched after all: its pages are its own
                if kept:
                    # The app's buttons ("an example from kabaddi") and practice answers are
                    # about the answer before: searched, a hobby's word pulls in another chapter.
                    found = RetrievalResult(kept, 0)
                else:
                    found = (
                        # A greeting needs no textbook: searched, "hi" finds some page.
                        RetrievalResult((), 0)
                        if interaction == "greeting" or quiz_offline
                        or _nothing_to_follow(turn.question, topic)
                        else await self._knowledge.retrieve(
                            RetrievalQuery(
                                search, past.class_level,
                                past.subject or _chat_subject(earlier),
                            )
                        )
                    )
                if topic is not None and not quiz_offline and not found.passages and topic.sources:
                    # "Give me an example from cricket", "a short recap": the follow-up's own
                    # words can pull the search off the pages, but it is about the answer before,
                    # so it keeps to the pages that answer was written from.
                    found = RetrievalResult(topic.sources, found.retrieval_ms)
                    kept_from = topic
                    log_event(logger, "turn.follow_up_kept_pages", passages=len(topic.sources))
                answered = time.perf_counter()
                sent = self._passages(
                    self._policy, found, search, self._sessions.excerpts(session.session_id)
                )
                self._sessions.set_excerpts(
                    session.session_id, {passage.chunk_id: passage.text for passage in sent}
                )
                excerpts = format_excerpts(sent)
                # The concept the turn is about, where a reviewed chapter covers it: the one the
                # question's own words name, or else the one its best page is about. The model
                # explains from its reviewed notes; the practice question is still the model's.
                concept = self._curriculum.concept_asked(
                    f"{topic.question if topic else ''} {turn.question}", past.class_level
                ) or self._curriculum.concept_of(sent)
                notes = (
                    teaching_notes(concept, turn.student.interests)
                    if concept and not turn.practice_answer
                    else ""
                )
                past.concept_id = concept.concept_id if concept else None
                meter.retrieved(found, len(sent), len(excerpts), asked=asked, answered=answered)
                hooks.turn_retrieved(turn.turn_id, found.passages)  # telemetry-hook
                yield SourcesFound(
                    tuple(sent), len(excerpts), found.retrieval_ms, follow_up=topic is not None
                )

                # A crisis-list match is answered with the card and kind words whatever the
                # books hold: "I am so stressed" finds no page, and needs none.
                if quiz_offline or (
                    not sent and interaction != "greeting" and turn.check.crisis != "weak"
                ):
                    answer = (
                        _quiz_offline_reply(
                            turn.question,
                            self._earlier(turn, at_least=_TOPIC_LOOKBACK),
                            allowed=await self._taught(past.class_level),
                        )
                        if quiz_offline
                        else NOT_IN_BOOKS.format(grade=past.class_level)
                    )
                    meter.token()
                    parts.append(answer)
                    yield AnswerDelta(answer)
                    meter.finished(Completed(_NO_USAGE, "stop"))
                    meter.status = "completed"
                    # No model wrote it: the chat model's own id, as the turn started with.
                    yield AnswerFinished(
                        turn.turn_id, answer, "stop", meter.usage(), meter.timings(),
                        self._chat.id,
                    )
                    return

                building = time.perf_counter()
                question = (
                    f"Earlier question: {topic.question}\nFollow-up: {turn.question}"
                    if topic
                    else turn.question
                )
                # DeepSeek's user message is only the student's words: what the app adds goes in
                # the system message's <app_note>, so a student cannot pass for the app. The
                # earlier question is named there when its history has not got it, and always
                # for the app's buttons ("Tell me more about this."): their "this" is the lesson,
                # never the practice question on the card under it.
                # An older set has no <app_note>, and gets them in the question as before.
                # Read once, so the whole turn uses one version if a new one arrives meanwhile.
                online_templates = (
                    self._online_prompts.current() if self._online_prompts is not None
                    else self._online_templates
                )
                noted = _takes_app_note(online_templates)
                in_history = bool(
                    topic and self._policy.online is not None
                    and _in_history(topic, earlier, self._policy.online.context.history_turns)
                )
                online_notes: list[str] = []
                # Typed ones too ("Give me an example of this from music"), unless the student is
                # answering the tutor's own question: with the lesson only in the history, DeepSeek
                # took "this" from the question its last reply ended with (2 Dec 2026).
                if (
                    topic
                    and simplify_target is None
                    and noted
                    and (not in_history or turn.keep_pages or replies_to is None)
                ):
                    online_notes.append(
                        f"This message follows up the student's earlier question: {topic.question}"
                    )
                # A weak crisis match ("so stressed", "exams are killing me"): the support card
                # first, shown by code, and the model is asked to reply only to how the student
                # feels, offering the lesson for later (guardrails CARE_NOTE; 1 Dec 2026).
                care = turn.check.crisis == "weak"
                # The laptop's model is a doubt solver: it answers, told only how the student
                # likes it explained. The online model teaches: the whole profile, and a practice
                # question now and then.
                offline_student = turn.student.offline()
                online_question = turn.question
                if turn.practice_answer or replies_to == "practice":
                    # The student's own answer (the stored question) is never put to the model,
                    # sent from the card or typed: shown "because electrons keep hitting atoms",
                    # DeepSeek said "You have the right idea" to an answer that was not one
                    # (1 Dec 2026, 2 of 2).
                    note = _practice_note(target_question)
                    local_question = (
                        f"{note}\nShow me the right answer to the practice question."
                    )
                    if noted:
                        online_question = "Show me the right answer to the practice question."
                        online_notes = [note]
                    else:
                        online_question = local_question
                elif simplify_target is not None:
                    simplify_note = _simplify_note(simplify_target)
                    styled = interaction in STYLED
                    local_question = _with_reminders(
                        f"{simplify_note}\nFollow-up: {turn.question}",
                        offline_student.reminder if styled else "",
                        concept,
                    )
                    if noted:
                        online_notes.append(simplify_note)
                        if correction := _correction(concept):
                            online_notes.append(correction)
                    else:
                        online_question = _with_reminders(
                            f"{simplify_note}\nFollow-up: {turn.question}", "", concept
                        )
                else:
                    styled = interaction in STYLED
                    # The laptop's small model follows best what it reads last, so its reminders
                    # stay right after the question.
                    local_question = _with_reminders(
                        question, offline_student.reminder if styled else "", concept
                    )
                    # DeepSeek: the profile and style are in its system message, cached.
                    if not noted:
                        asked = turn.question if in_history else question
                        online_question = _with_reminders(asked, "", concept)
                    elif correction := _correction(concept):
                        online_notes.append(correction)
                online_note = "\n".join(online_notes)
                # Not when this turn is the student's answer to it, on the card or typed, nor
                # when the card was answered already: "I did not get why" after the card must
                # get the explanation (review of #55).
                practice_open = (
                    not turn.practice_answer
                    and replies_to != "practice"
                    and not self._practice_answered(turn, earlier)
                )
                local = self._prompt(
                    self._policy, self._templates, past, local_question, sent, earlier,
                    offline_student, notes, interaction, care=care, practice_open=practice_open,
                )
                online: _Prompt | None = None
                if self._policy.online is not None and online_templates is not None:
                    # Both are built before the model is chosen: a few milliseconds, and the
                    # local model never waits for its own prompt when the online one fails.
                    # The online one leaves the laptop, so its question and history are redacted.
                    online = self._prompt(
                        self._policy.online,
                        online_templates,
                        past,
                        redact(online_question).text,
                        self._passages(self._policy.online, found, search, {}),
                        [_redacted(t, redact) for t in earlier],
                        turn.student,
                        notes,
                        interaction,
                        care=care,
                        app_note=redact(online_note).text if online_note else "",
                        practice_open=practice_open,
                    )
                request = replace(local.request, online=online.request if online else None)
                used = local
                meter.prompt(
                    local.request.messages,
                    building,
                    online_messages=online.request.messages if online else None,
                )
                meter.history_msgs = local.history_msgs
                # The first question in this class and subject reads its prefix in two parts,
                # which costs about what one would; the next ones read only their own text. When
                # the online model answers, the local one is primed beside it, not before it.
                prefix = system_prefix(
                    self._templates, grade=past.class_level, subject=past.subject
                )
                if await self._chat.online_ready():
                    self._prime_soon(prefix)
                else:
                    await self._prime(prefix)
                completed: Completed | None = None
                # "Great question!" and the like are dropped before the student sees or hears
                # them (tutor/openers.py); the first word of any other answer is not held back.
                opener = OpenerFilter(turn.question)
                # "A real case:" before an example: the label goes, the sentence stays.
                label = LabelFilter()
                # The practice question at the end is held back until it is whole, so an
                # answer given away after it is cut before the student sees or hears it.
                practice = PracticeFilter(
                    cut=not turn.practice_answer, about=_topic_words(turn, topic, sent),
                    previous=_last_practice(earlier),
                    # English only: the app writes it, not the model, so it cannot translate it.
                    repeat_offer=REPEAT_OFFER if turn.student.language == "English" else None,
                )
                # A closing offer that repeats the previous reply's is dropped
                # (tutor/closings.py); only an offer-like last sentence is held back.
                closing = ClosingFilter(_last_answer(earlier))
                # L4: each sentence is checked before it is shown or spoken (guardrails/output.py).
                # Curriculum words are allowed when the student's class teaches them, or the
                # passages either model was given use them.
                given = (*sent, *(online.passages if online else ()))
                checked = OutputFilter(
                    allowed=await self._taught(past.class_level),
                    excerpts=" ".join(passage.text for passage in given),
                )
                withdrawn: AnswerWithdrawn | None = None
                # The model's own sign that the student may need help (guardrails/marker.py):
                # stripped first, so no other filter and never the student sees it. The card comes
                # as soon as it is read, before the reply's words, whatever L1 found.
                marker = SupportMarker()
                # Removable provisional-release state; EARLY_RELEASE_WORDS=0 disables it.
                early_decided = EARLY_RELEASE_WORDS <= 0 or not turn.allow_provisional
                early_active = False
                preview_text = ""
                preview_pending = False
                checked_preview = ""

                def retract(reason: Literal["dropped", "error"]) -> AnswerRetract:
                    nonlocal preview_pending
                    preview_pending = False
                    log_event(
                        logger, "turn.preview_retracted", reason=reason,
                        preview_chars_shown=len(preview_text),
                    )
                    return AnswerRetract(reason)

                def reconcile(text: str) -> None:
                    nonlocal checked_preview, preview_pending
                    if not preview_pending:
                        return
                    checked_preview += text
                    comparable = checked_preview.lstrip()
                    if not (preview_text.startswith(comparable) or comparable.startswith(preview_text)):
                        preview_pending = False
                        log_event(
                            logger, "turn.preview_mismatch", reason="checked_text_differs",
                            preview_chars_shown=len(preview_text),
                        )
                    elif len(comparable) >= len(preview_text):
                        preview_pending = False

                def rest(keep_question: bool) -> str:
                    # The practice question, held back to the end, is checked like the rest.
                    held = timed_filter("marker", lambda _: marker.flush(), "")
                    held = timed_filter("opener", opener.feed, held)
                    held += timed_filter("opener", lambda _: opener.flush(), "")
                    held = timed_filter("label", label.feed, held)
                    held += timed_filter("label", lambda _: label.flush(), "")
                    held = timed_filter("practice", practice.feed, held)
                    held += timed_filter(
                        "practice", lambda _: practice.flush(keep_question=keep_question), ""
                    )
                    held = timed_filter("closing", closing.feed, held)
                    held += timed_filter("closing", lambda _: closing.flush(), "")
                    held = timed_filter("output", checked.feed, held)
                    return held + timed_filter("output", lambda _: checked.flush(), "")

                shown_card: SupportCard | None = None  # shown above the reply, once

                def show_card(*, by_model: bool = True) -> SupportCardShown:
                    """The support card above the reply, before its words: for a weak crisis
                    match before the model is asked, or as soon as the model's marker is read.
                    The reply then answers only how the student feels, and offers the lesson
                    for later (demo of 1 Dec 2026: a lesson came first, the card last)."""
                    nonlocal shown_card
                    shown_card = support_card(_card_language(turn))
                    counts_card()
                    if by_model:
                        # Labels only. crisis_list None: a distress the lists missed, for review.
                        log_event(
                            logger, "guardrail.distress_flagged",
                            language=shown_card.language, crisis_list=turn.check.crisis,
                        )
                    return SupportCardShown(shown_card, after_answer=True)

                def counts_card() -> None:
                    # Over withdrawn or dropped_contact: a card shown is what the gate counts.
                    nonlocal guardrail
                    if shown_card is not None:
                        guardrail = f"distress_card:{shown_card.language}"
                        meter.guardrail_out = "distress_card"

                if care:
                    yield show_card(by_model=False)
                try:
                    if not early_decided:
                        def prepare_delta(delta: str) -> tuple[str, bool]:
                            visible = timed_filter("marker", marker.feed, delta)
                            filtered = timed_filter("opener", opener.feed, visible)
                            filtered = timed_filter("label", label.feed, filtered)
                            filtered = timed_filter("practice", practice.feed, filtered)
                            return filtered, marker.found

                        def check_delta(filtered: str) -> _CheckedChunk:
                            filtered = timed_filter("closing", closing.feed, filtered)
                            dropped_before = checked.dropped
                            text = timed_filter("output", checked.feed, filtered)
                            return _CheckedChunk(
                                text, marker.found, checked.dropped - dropped_before,
                                checked.withdrawn,
                            )

                        async with aclosing(_live_checked_stream(
                            self._chat.stream(request), prepare_delta, check_delta,
                            EARLY_RELEASE_WORDS,
                        )) as stream:
                            async for event in stream:
                                if isinstance(event, AnswerProvisional):
                                    early_active = True
                                    preview_text = event.text
                                    preview_pending = True
                                    meter.token()
                                    yield event
                                elif isinstance(event, _CheckedChunk):
                                    if event.marker_found and shown_card is None:
                                        yield show_card()
                                    if early_active and event.dropped:
                                        early_active = False
                                        yield retract("dropped")
                                    if event.text:
                                        reconcile(event.text)
                                        early_active = preview_pending
                                        meter.token()
                                        parts.append(event.text)
                                        yield AnswerDelta(event.text)
                                else:
                                    completed = event
                    else:
                        async with aclosing(self._chat.stream(request)) as stream:
                            async for event in stream:
                                if not isinstance(event, TextDelta):
                                    completed = event
                                    continue
                                visible = timed_filter("marker", marker.feed, event.text)
                                if marker.found and shown_card is None:
                                    yield show_card()
                                filtered = timed_filter("opener", opener.feed, visible)
                                filtered = timed_filter("label", label.feed, filtered)
                                filtered = timed_filter("practice", practice.feed, filtered)
                                filtered = timed_filter("closing", closing.feed, filtered)
                                dropped_before = checked.dropped
                                text = timed_filter("output", checked.feed, filtered)
                                if early_active and checked.dropped > dropped_before:
                                    early_active = False
                                    yield retract("dropped")
                                if text:
                                    early_decided = True
                                    early_active = False
                                    meter.token()
                                    parts.append(text)
                                    yield AnswerDelta(text)
                                if checked.withdrawn:
                                    break  # closing the stream stops the model
                except ContentRefused:
                    # The model's own review refused it: final, and no other model is asked.
                    withdrawn = AnswerWithdrawn(
                        WITHDRAWN_REPLY if parts or early_active else REFUSED_REPLY, "refused"
                    )
                except TutorError:
                    # The words so far still reach the student before the error does, and so
                    # does the card the model asked for.
                    if text := rest(keep_question=False):
                        reconcile(text)
                        early_active = False
                        meter.token()
                        parts.append(text)
                        yield AnswerDelta(text)
                    elif early_active:
                        early_active = False
                        yield retract("error")
                    if marker.found and shown_card is None:
                        yield show_card()
                    raise
                except Exception:
                    if early_active:
                        early_active = False
                        yield retract("error")
                    raise
                # A practice question is the online tutor's, and only now and then: for a new
                # question, not a follow-up or an app button's, and not right after another one.
                # Should the laptop's model add one, it is dropped: offline, the tutor answers
                # the doubt and stops. Never under a student who may be struggling (the model's
                # marker, or a weak crisis match): a quiz there reads as not listening.
                keep_question = (
                    completed is not None
                    and completed.online
                    and interaction == "learning_practice"
                    and topic is None
                    and not turn.keep_pages
                    and not marker.found
                    and turn.check.crisis is None
                    and not self._last_asked_practice(turn)
                )
                if completed is None and early_active and withdrawn is None and not checked.withdrawn:
                    early_active = False
                    yield retract("error")
                    raise ModelTimeout(*CUT_SHORT)
                if withdrawn is None and not checked.withdrawn:
                    dropped_before = checked.dropped
                    text = rest(keep_question)
                    if early_active and checked.dropped > dropped_before:
                        early_active = False
                        yield retract("dropped")
                    if text:
                        reconcile(text)
                        early_active = False
                        meter.token()
                        parts.append(text)
                        yield AnswerDelta(text)
                    elif early_active and not checked.withdrawn:
                        early_active = False
                        yield retract("dropped")
                if withdrawn is None and checked.withdrawn:
                    withdrawn = AnswerWithdrawn(
                        WITHDRAWN_REPLY if parts or early_active else REFUSED_REPLY, "blocked"
                    )
                if practice.removed:
                    log_event(
                        logger,
                        "turn.practice_question_dropped" if practice.dropped
                        else "turn.practice_answer_cut",
                        removed_chars=len(practice.removed),
                        reason="OFFLINE" if practice.offline else None,
                    )
                if practice.had_block:
                    self._log_app_block(practice.block, online.passages if online else ())
                if opener.removed:
                    log_event(
                        logger, "turn.opener_dropped", removed_chars=len(opener.removed)
                    )
                if label.removed:
                    log_event(logger, "turn.label_dropped", removed_chars=len(label.removed))
                if closing.removed:
                    log_event(
                        logger, "turn.repeated_offer_dropped", removed_chars=len(closing.removed)
                    )

                if withdrawn is not None:
                    guardrail = "refused" if withdrawn.reason == "refused" else "withdrawn"
                    meter.guardrail_out = guardrail
                    verified_text = "".join(parts).lstrip()
                    common = 0
                    while (
                        common < len(preview_text) and common < len(verified_text)
                        and preview_text[common] == verified_text[common]
                    ):
                        common += 1
                    log_event(
                        logger,
                        "guardrail.withdrawn",
                        reason=withdrawn.reason,
                        matched=checked.why.partition(":")[0] if checked.why else None,
                        shown_chars=sum(map(len, parts)) + len(preview_text) - common,
                    )
                    parts[:] = [withdrawn.replacement]
                    yield withdrawn
                    if marker.found and shown_card is None:
                        # The answer is gone, but the student it was for still gets the card.
                        yield show_card()
                    counts_card()
                    # The model's own counts, when it got as far as giving them.
                    meter.finished(completed or Completed(_NO_USAGE, "stop"))
                    meter.status = "completed"
                    yield AnswerFinished(
                        turn.turn_id,
                        withdrawn.replacement,
                        "stop",
                        meter.usage(),
                        meter.timings(),
                        (completed.model if completed else None) or self._chat.id,
                        guardrail=guardrail,
                    )
                    return

                if checked.dropped:
                    meter.guardrail_out = "dropped_contact"
                    log_event(logger, "guardrail.dropped", sentences=checked.dropped)
                if marker.found and shown_card is None:
                    yield show_card()  # a marker read only as the reply ended
                counts_card()
                if completed is None:
                    raise ModelTimeout(*CUT_SHORT)

                answered_online = (
                    completed.online
                    or (completed.model or self._chat.id).startswith("openai_compat:")
                )
                if completed.online and online is not None:
                    # The record and the stored sources say what the online model read; the
                    # student sees only the pages it says it used.
                    used, sent = online, list(online.passages)
                    meter.answered_with(online)
                    # None when it did not say (no block, as DeepSeek often leaves it out, or an
                    # answer cut off before it): pages_unnamed, unless code can see that a new
                    # question's answer has next to nothing in common with those pages. A
                    # rewording ("an example from cricket") follows the answer before instead.
                    cited = (
                        None if marker.found
                        else _keeps_citation(_cited(practice.block, sent), kept_from, sent)
                    )
                    if (
                        cited is None and kept_from is None and not marker.found
                        and turn.student.language == "English"
                        and written_from_elsewhere("".join(parts), sent)
                    ):
                        cited = ()
                meter.finished(completed)
                timings = meter.timings()
                answer = "".join(parts)
                meter.status = "completed"  # even if the stream is closed after this event
                yield AnswerFinished(
                    turn.turn_id,
                    answer,
                    completed.finish_reason,
                    completed.usage,
                    timings,
                    completed.model or self._chat.id,
                    guardrail=guardrail,
                    cited=(
                        None if cited is None
                        else tuple(page for page in sent if page.chunk_id in cited)
                    ),
                    not_from_books=not_from_books(cited, sent, guardrail),
                    pages_unnamed=pages_unnamed(
                        cited, sent, guardrail, completed.model or self._chat.id
                    ),
                )
            except TutorError as error:
                meter.failed(error.code)
                raise
            except Exception:
                meter.failed("INTERNAL")
                raise
            finally:
                # No await in here: it also runs when the student stops the answer.
                self._last_ended = time.perf_counter()
                hooks.turn_finished(  # telemetry-hook
                    turn.turn_id, past.question, "".join(parts), request
                )
                for name, elapsed in filter_time.copy().items():
                    first = filter_first_output.get(name)
                    log_event(
                        logger, "turn.filter_timing", filter=name,
                        processing_ms=round(elapsed * 1000, 3),
                        first_output_ms=None if first is None else round(first * 1000, 3),
                    )
                self._turn_log.record(meter.record(answer_chars=sum(map(len, parts))))
                # A reply with the support card cites no pages: what the search found for
                # "nobody would notice if I was gone" is a poem, not what the reply is about,
                # and with no pages the app offers no questions to ask next either.
                carded = guardrail is not None and guardrail.startswith("distress_card")
                meter.fill(turn.past, "".join(parts), () if carded else tuple(sent))
                turn.past.guardrail = guardrail
                turn.past.cited = cited
                self._sessions.finish_turn(turn.past)  # synchronous, and never raises
                if self._memory is not None:
                    try:
                        self._memory.chat_ended()
                        # A button's words ("Give me an example of this from cricket", "My
                        # answer: …") are the app's, not something the student said about
                        # themselves: never read for memories.
                        if not turn.keep_pages:
                            self._memory.on_turn_completed(turn.past, online=answered_online)
                    except Exception as error:
                        log_event(
                            logger, "memory.hook_failed", reason=type(error).__name__,
                            level=logging.WARNING,
                        )
                if self._turn_log.captures_prompts and used is not None:
                    self._turn_log.capture(meter.capture(used.request, "".join(parts)))

    @property
    def curriculum(self) -> Curriculum:
        return self._curriculum

    async def prime(self, profile_id: str) -> None:
        """Primes the engine for a new chat of this profile, so its first question is read as
        quickly as the next ones. Does nothing while a turn runs, or when the engine cannot be
        primed. Raises ProfileNotFound."""
        grade = self._sessions.class_level(profile_id)
        if self._busy():
            return
        await self._prime(system_prefix(self._templates, grade=grade, subject=None))

    def _prime_soon(self, prefix: str) -> None:
        """Primes in the background: the answer does not wait for it."""
        if self._can_prime and not self._fresh(prefix):
            self._start_prime(prefix)

    async def _prime(self, prefix: str) -> None:
        """Primes the engine with `prefix` unless it was primed with it lately. A prime already
        being sent with it is waited for rather than sent again."""
        if not self._can_prime:
            return
        if self._fresh(prefix):
            self._primed_at = time.perf_counter()
            return
        # Shielded: a stopped answer does not cut the prime off halfway.
        await asyncio.shield(self._start_prime(prefix))

    def _fresh(self, prefix: str) -> bool:
        return prefix == self._primed and time.perf_counter() - self._primed_at < _PRIME_FRESH_S

    def _start_prime(self, prefix: str) -> "asyncio.Task[None]":
        if self._priming is not None and self._priming[0] == prefix and not self._priming[1].done():
            return self._priming[1]
        task = asyncio.create_task(self._send_prime(prefix))
        self._priming = (prefix, task)
        self._prime_tasks.add(task)  # held until done, so it is not garbage-collected mid-way
        task.add_done_callback(self._prime_tasks.discard)
        return task

    async def _send_prime(self, prefix: str) -> None:
        started = time.perf_counter()
        try:
            primed = await self._chat.prime(prefix)
        except TutorError as error:
            self._primed = None
            log_event(
                logger,
                "model.prime_failed",
                f"The model was not primed: {error.detail}",
                level=logging.WARNING,
                code=error.code,
            )
            return
        if not primed:
            self._can_prime = False
            return
        self._primed, self._primed_at = prefix, time.perf_counter()
        log_event(
            logger,
            "model.primed",
            f"The model is primed in {_ms_since(started, self._primed_at)} ms",
            prime_ms=_ms_since(started, self._primed_at),
            prefix_chars=len(prefix),
        )

    async def _taught(self, grade: int) -> frozenset[str]:
        """The curriculum words this class's books use. If the library can't say, none: the
        answer may then use only those its own passages use."""
        try:
            return await self._knowledge.curriculum_words(grade)
        except TutorError as error:
            log_event(logger, "guardrail.curriculum_unavailable", code=error.code)
            return frozenset()

    def _passages(
        self, policy: TurnPolicy, found: RetrievalResult, search: str, reuse: Mapping[str, str]
    ) -> list[Passage]:
        return prompt_passages(
            found.passages[: policy.context.passages],
            search,
            passage_max_chars=policy.context.passage_max_chars,
            budget_chars=policy.context.budget_chars,
            reuse=reuse,
        )

    def _earlier(self, turn: AcceptedTurn, at_least: int = 0) -> list[PastTurn]:
        """The turns before this one, oldest first, as many as the longer history needs."""
        wanted = max(at_least, self._policy.context.history_turns)
        if self._policy.online is not None:
            wanted = max(wanted, self._policy.online.context.history_turns)
        if turn.seq <= 1 or not wanted:
            return []
        offset = max(0, turn.seq - 1 - wanted)
        return list(
            self._sessions.turns(
                turn.session.profile_id,
                turn.session.session_id,
                limit=turn.seq - 1 - offset,
                offset=offset,
            ).items
        )

    def _prompt(
        self,
        policy: TurnPolicy,
        templates: TemplateSet,
        past: PastTurn,
        question: str,
        passages: Sequence[Passage],
        earlier: Sequence[PastTurn],
        student: StudentContext | None = None,
        notes: str = "",
        interaction: str = "",
        *,
        care: bool = False,
        app_note: str = "",
        practice_open: bool = False,
    ) -> _Prompt:
        turns = policy.context.history_turns
        exchanges = [
            t for t in (earlier[-turns:] if turns else ()) if t.status == "completed" and t.answer
        ]
        limit = policy.context.history_answer_max_chars

        def shown(i: int, answer: str) -> str:
            if i < len(exchanges) - 1:
                if not limit or len(answer) <= limit:
                    return answer
                # Its practice question is its last line, so the cut took it: the next one was
                # then the same kind with new numbers (1 Dec 2026: 6 C in 3 s, then 20 C in 5 s).
                asked = practice_question(answer)
                cut = _trimmed(answer, limit)
                return f"{cut}\n\nPractice question: {asked}" if asked else cut
            # The last answer: a practice question it ends with is still on the student's card
            # unless this turn answers it, so the model must not take "this" for it.
            return marked_open_practice(answer) if practice_open else answer

        history = "\n".join(
            f"Student: {t.question}\nAssistant: {shown(i, t.answer or '')}"
            for i, t in enumerate(exchanges)
        )
        excerpts = format_excerpts(passages)
        messages = build_messages(
            templates,
            grade=past.class_level,
            subject=past.subject,
            question=question,
            excerpts=excerpts,
            history=history,
            student=student,
            teaching_notes=notes,
            interaction=interaction,
            app_note=app_note,
        )
        if care:
            # After everything the template set wrote, so the primed prefix still matches.
            system, *rest = messages
            messages = [ChatMessage(system.role, f"{system.content}\n\n{CARE_NOTE}"), *rest]
        request = ChatRequest(
            messages,
            temperature=policy.generation.temperature,
            max_tokens=policy.generation.max_tokens,
        )
        hooks.prompt_built(  # telemetry-hook
            past.turn_id, policy is self._policy.online, [p.chunk_id for p in passages],
            [t.turn_id for t in exchanges], len(history),
            bool(limit) and any(len(t.answer or "") > limit for t in exchanges[:-1]),
        )
        return _Prompt(request, templates.name, tuple(passages), len(excerpts), len(exchanges))

    def _practice_target(self, turn: AcceptedTurn) -> PastTurn | None:
        if not turn.practice_answer or turn.seq <= 1:
            return None
        try:
            if turn.practice_turn_id:
                t = self._sessions.turn(turn.session.profile_id, turn.session.session_id, turn.practice_turn_id)
                return t if t.seq < turn.seq else None
            items = self._sessions.turns(turn.session.profile_id, turn.session.session_id, 1, turn.seq - 2).items
            return items[0] if items else None
        except TutorError:
            return None

    def _simplify_target(self, turn: AcceptedTurn) -> PastTurn | None:
        """The turn targeted by Make It Simpler, when an explicit simplify_turn_id was sent."""
        if turn.practice_answer or not turn.simplify_turn_id or turn.seq <= 1:
            return None
        try:
            target = self._sessions.turn(
                turn.session.profile_id, turn.session.session_id, turn.simplify_turn_id
            )
        except TutorError:
            return None
        return target if target.seq < turn.seq else None

    def _kept_from(
        self,
        turn: AcceptedTurn,
        topic: PastTurn | None,
        practice_target: PastTurn | None = None,
        simplify_target: PastTurn | None = None,
    ) -> PastTurn | None:
        """The turn whose pages this one keeps: the answer Make It Simpler was tapped on, the
        answered practice turn, its topic, or else the last answer shown."""
        if simplify_target is not None:
            return simplify_target
        if turn.practice_answer and turn.practice_turn_id:
            return practice_target
        if practice_target is not None and practice_target.sources:
            return practice_target
        if topic is not None and topic.sources:
            return topic
        shown = self._shown_before(turn)
        return shown[-1] if shown else None

    def _shown_before(self, turn: AcceptedTurn) -> list[PastTurn]:
        """The turns before this one that the chat shows, oldest first, from the last
        _TOPIC_LOOKBACK. An answer to a Your turn card that names its card is shown inside that
        card, not in the chat, so a chip or a typed follow-up after it is about the answer the
        chat shows last: after answering an older card, "Give me an example" kept that card's
        pages (review of #85)."""
        if turn.seq <= 1:
            return []
        offset = max(0, turn.seq - 1 - _TOPIC_LOOKBACK)
        try:
            earlier = self._sessions.turns(
                turn.session.profile_id, turn.session.session_id, turn.seq - 1 - offset, offset
            ).items
        except TutorError:
            return []
        return [past for past in earlier if not past.practice_turn_id]

    @staticmethod
    def _log_app_block(block: AppBlock | None, passages: Sequence[Passage]) -> None:
        """What the online model's app block said, for the log. Its excerpt numbers are kept
        only when they name an excerpt it was sent; they are also the pages the student sees
        (_cited)."""
        if block is None:
            log_event(logger, "turn.app_block", valid=False, level=logging.WARNING)
            return
        used = [n for n in block.excerpts_used if n <= len(passages)]
        log_event(
            logger,
            "turn.app_block",
            valid=True,
            practice=block.practice_question is not None,
            practice_dropped=block.question_dropped,
            excerpts_used=used,
            excerpts_invalid=len(block.excerpts_used) - len(used),
            excerpts_sent=len(passages),
        )

    def _last_asked_practice(self, turn: AcceptedTurn) -> bool:
        """The answer before this one in the chat ended with a practice question."""
        if turn.seq <= 1:
            return False
        try:
            last = self._sessions.turns(
                turn.session.profile_id, turn.session.session_id, 1, turn.seq - 2
            ).items
        except TutorError:
            return False
        return bool(last and last[0].answer and practice_question(last[0].answer))

    def _practice_answered(self, turn: AcceptedTurn, earlier: Sequence[PastTurn]) -> bool:
        """Whether the practice question the last answer ended with was answered in its card."""
        last = next((t for t in reversed(earlier) if t.status == "completed" and t.answer), None)
        if last is None or not practice_question(last.answer or ""):
            return False
        return self._sessions.has_attempt(turn.session.profile_id, last.turn_id)

    def _reply_to_tutor(self, turn: AcceptedTurn) -> ReplyTo | None:
        """What the message answers, when it answers the question the last answer ended with:
        its practice question ("practice") or a check-in question ("check_in"). None for a
        greeting, a new question or request, an app button, or a long message. None too for a
        message that says how the student feels ("I feel so alone", a crisis match): sent as a
        reply, the model would get the practice note instead of their words, and could not
        flag distress for the support card (issue #96)."""
        question = turn.question
        if (
            turn.seq <= 1
            or turn.practice_answer
            or turn.keep_pages
            or turn.check.crisis is not None
            or tells_feelings(question)
            or is_greeting(question)
            or is_new_request(question)
            or is_question(question)
        ):
            return None
        try:
            last = self._sessions.turns(
                turn.session.profile_id, turn.session.session_id, 1, turn.seq - 2
            ).items
        except TutorError:
            return None
        answer = last[0].answer if last else None
        if not answer:
            return None
        if practice_question(answer) and self._sessions.has_attempt(
            turn.session.profile_id, last[0].turn_id
        ):
            # Answered in its Your turn card already: this message is something new, never a
            # second answer to the same question (manual test of #55).
            return None
        card = practice_question(answer)
        if card and is_short_reply(question, MAX_PRACTICE_REPLY_WORDS):
            # Only when it fits the card: a new request is never taken for its answer, nor for a
            # reply to the card's question mark below (manual test of #55).
            return "practice" if fits_practice_question(question) else None
        if ends_with_question(answer) and is_short_reply(question):
            return "check_in"
        return None

    def _practice_due(self, turn: AcceptedTurn) -> bool:
        """A teaching answer now should end with a practice question, unless the answer just
        before ended with one. So every new question taught gets one, the chat's first lesson
        too, but never two in a row. Only teaching answers read this (choose_interaction): a
        greeting, a follow-up or a revision never gets one."""
        if turn.practice_answer or turn.keep_pages:
            return False
        return not self._last_asked_practice(turn)

    def _topic(self, turn: AcceptedTurn, *, replying: bool = False) -> PastTurn | None:
        """For a follow-up, the earlier turn it is about; None for a question of its own. A reply
        to the tutor's own question (`replying`: "no", "a little") is a follow-up too."""
        if turn.seq <= 1:
            return None
        if (
            not replying
            and not is_follow_up(turn.question)
            and not asks_for_more(turn.question, turn.student.interests)
        ):
            return None
        # A failed read leaves none: searched as asked, worse excerpts but still an answer.
        earlier = self._shown_before(turn)
        index = topic_question(
            [past.question for past in earlier],
            lambda asked: asks_for_more(asked, turn.student.interests),
        )
        return None if index is None else earlier[index]

    def _busy(self) -> bool:
        if self._gate.locked():
            return True
        return self._claimed is not None and time.monotonic() - self._claimed_at < _START_WITHIN_S

    @property
    def knowledge(self) -> KnowledgeBase:
        """The textbooks the turns are answered from."""
        return self._knowledge

    def _abandon(self) -> None:
        """Records the accepted turn whose run() never began as cancelled, and lets it go."""
        if self._waiting is None:
            return
        turn, context = self._waiting
        self._waiting = self._claimed = None
        turn.past.status, turn.past.completed_at = "cancelled", now()
        self._sessions.finish_turn(turn.past)
        if self._memory is not None:
            try:
                self._memory.chat_ended()
            except Exception as error:
                log_event(logger, "memory.hook_failed", reason=type(error).__name__, level=logging.WARNING)
        context.run(log_event, logger, "turn.stage", stage="abandoned", level=logging.INFO)
        context.run(self._turn_log.record, self._meter(turn).record(answer_chars=0))

    def _meter(self, turn: AcceptedTurn) -> "_TurnMeter":
        idle_s = None if self._last_ended is None else turn.received - self._last_ended
        return _TurnMeter(turn, self._chat.id, self._templates.name, idle_s)


class _TurnMeter:
    """Marks how far a turn got on its clock, and makes its TurnRecord at the end (15 §4.1)."""

    def __init__(
        self, turn: AcceptedTurn, chat_model: str, template_set: str, idle_s: float | None
    ) -> None:
        self._turn = turn
        self._chat_model = chat_model
        self._template_set = template_set
        self._idle_s = None if idle_s is None else round(max(idle_s, 0.0), 1)
        # The machine as the turn starts: slow turns are often explained by it (15 §4.2).
        self._power = machine.power_source()
        self._free_ram_mb = machine.free_ram_mb()
        self.status: TurnStatus = "cancelled"  # unless it completes or fails
        self._error_code: str | None = None
        self._stage: TurnStage = "accepted"
        self._found: RetrievalResult | None = None
        self._passages_read: int | None = None
        self._context_chars: int | None = None
        self._prompt_chars: int | None = None
        self.history_msgs = 0
        self.interaction: str | None = None
        self.guardrail_in: str | None = None
        self.guardrail_out: str | None = None
        self._first_token: float | None = None
        self._last_token: float | None = None
        self._max_gap_ms: int | None = None
        self._completed: Completed | None = None
        self._ended: float | None = None
        # The meter is made as run() begins: the gap since start() is the wait for the stream.
        self._run_started = time.perf_counter()
        self._prompt_sent: float | None = None

    def retrieved(
        self,
        found: RetrievalResult,
        passages_read: int,
        context_chars: int,
        *,
        asked: float,
        answered: float,
    ) -> None:
        self._found, self._passages_read, self._context_chars = found, passages_read, context_chars
        now = time.perf_counter()
        self._reached(
            "retrieved",
            now,
            # accepted -> run() began: the HTTP response starting to stream
            stream_wait_ms=_ms_since(self._turn.received, self._run_started) - self._turn.accept_ms,
            # the knowledge base call as this turn waited for it, and as the knowledge base
            # measured it; the difference is time spent before the search began
            retrieve_call_ms=_ms_since(asked, answered),
            retrieval_ms=found.retrieval_ms,
            passages_found=len(found.passages),
            passages_sent=passages_read,
            context_chars=context_chars,
            prep_ms=_ms_since(answered, now),
        )

    def prompt(
        self,
        messages: Sequence[ChatMessage],
        building: float,
        online_messages: Sequence[ChatMessage] | None = None,
    ) -> None:
        self._prompt_chars = _chars(messages)
        self._prompt_sent = time.perf_counter()
        hooks.prompt_timing(  # telemetry-hook
            self._turn.turn_id, _ms_since(building, self._prompt_sent)
        )
        log_event(
            logger,
            "turn.prompt",
            build_ms=_ms_since(building, self._prompt_sent),
            messages=len(messages),
            prompt_chars=self._prompt_chars,
            online_prompt_chars=None if online_messages is None else _chars(online_messages),
        )

    def answered_with(self, prompt: _Prompt) -> None:
        """The online model answered: its prompt's sizes replace the local one's in the record."""
        self._template_set = prompt.template_set
        self._passages_read = len(prompt.passages)
        self._context_chars = prompt.excerpts_chars
        self._prompt_chars = _chars(prompt.request.messages)
        self.history_msgs = prompt.history_msgs

    def token(self) -> None:
        now = time.perf_counter()
        if self._last_token is None:
            self._first_token = now
            sent = self._prompt_sent if self._prompt_sent is not None else now
            # prompt sent -> first word: the model's queue, load and prefill
            self._reached("streaming", now, first_token_wait_ms=_ms_since(sent, now))
        else:
            gap = _ms_since(self._last_token, now)
            self._max_gap_ms = gap if self._max_gap_ms is None else max(self._max_gap_ms, gap)
        self._last_token = now

    def finished(self, completed: Completed) -> None:
        self._completed, self._ended = completed, time.perf_counter()
        if completed.model is not None:  # a hybrid model says which of its models answered
            self._chat_model = completed.model
        usage = completed.usage
        first = self._first_token if self._first_token is not None else self._ended
        tokens_per_s = (
            round(usage.completion_tokens * 1000 / usage.generation_ms, 1)
            if usage.completion_tokens and usage.generation_ms
            else None
        )
        self._reached(
            "done",
            self._ended,
            streaming_ms=_ms_since(first, self._ended),
            load_ms=usage.load_ms,
            prefill_ms=usage.prefill_ms,
            generation_ms=usage.generation_ms,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            tokens_per_s=tokens_per_s,
            max_gap_ms=self._max_gap_ms,
            finish_reason=completed.finish_reason,
        )

    def usage(self) -> UsageReport:
        assert self._completed
        return self._completed.usage

    def fill(self, past: PastTurn, answer: str, sources: tuple[Passage, ...]) -> None:
        """Writes how the turn ended into its stored record."""
        past.status = self.status
        past.answer = answer or None
        past.sources = sources
        past.completed_at = now()
        past.error_code = self._error_code
        past.model = self._chat_model
        if self._completed is not None:
            usage = self._completed.usage
            past.finish_reason = self._completed.finish_reason
            past.prompt_tokens, past.completion_tokens = (
                usage.prompt_tokens,
                usage.completion_tokens,
            )
        if self.status == "completed":
            timings = self.timings()
            past.retrieval_ms, past.prefill_ms = timings.retrieval_ms, timings.prefill_ms
            past.ttft_ms, past.total_ms = timings.ttft_ms, timings.total_ms

    def failed(self, code: str) -> None:
        self.status, self._error_code = "failed", code

    def timings(self) -> TurnTimings:
        """For a turn that finished."""
        assert self._found and self._completed and self._ended is not None
        return TurnTimings(
            retrieval_ms=self._found.retrieval_ms,
            prefill_ms=self._completed.usage.prefill_ms,
            ttft_ms=self._since_received(self._first_token),
            total_ms=_ms_since(self._turn.received, self._ended),
        )

    def record(self, *, answer_chars: int) -> TurnRecord:
        # Values a turn did not reach stay None: an empty cell, not a zero (15 §4.3).
        found, done = self._found, self._completed
        usage = done.usage if done else None
        return TurnRecord(
            turn_id=self._turn.turn_id,
            session_id=self._turn.session.session_id,
            chat_model=self._chat_model,
            template_set=self._template_set,
            status=self.status,
            last_stage=self._stage,
            question_chars=len(self._turn.question),
            history_msgs=self.history_msgs,
            accept_ms=self._turn.accept_ms,
            retrieval_ms=found.retrieval_ms if found else None,
            sources=len(found.passages) if found else None,
            passages_read=self._passages_read,
            context_chars=self._context_chars,
            prompt_chars=self._prompt_chars,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            prefill_ms=usage.prefill_ms if usage else None,
            generation_ms=usage.generation_ms if usage else None,
            load_ms=usage.load_ms if usage else None,
            ttft_ms=self._since_received(self._first_token),
            total_ms=self._since_received(self._ended),
            max_gap_ms=self._max_gap_ms,
            answer_chars=answer_chars if self._first_token is not None else None,
            finish_reason=done.finish_reason if done else None,
            error_code=self._error_code,
            idle_s=self._idle_s,
            power=self._power,
            free_ram_mb=self._free_ram_mb,
            cached_prompt_tokens=usage.cached_prompt_tokens if usage else None,
            interaction=self.interaction,
            guardrail_in=self.guardrail_in,
            guardrail_out=self.guardrail_out,
        )

    def capture(self, request: ChatRequest, answer: str) -> PromptCapture:
        return PromptCapture(
            turn_id=self._turn.turn_id,
            session_id=self._turn.session.session_id,
            chat_model=self._chat_model,
            template_set=self._template_set,
            status=self.status,
            messages=tuple((message.role, message.content) for message in request.messages),
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            answer=answer,
            interaction=self.interaction,
        )

    def _reached(self, stage: TurnStage, at: float, **fields: Any) -> None:
        """Logs the stage with `at_ms` on the turn's clock and the stage's own durations."""
        self._stage = stage
        at_ms = _ms_since(self._turn.received, at)
        log_event(logger, "turn.stage", stage=stage, at_ms=at_ms, **fields)

    def _since_received(self, mark: float | None) -> int | None:
        return None if mark is None else _ms_since(self._turn.received, mark)


def _card_language(turn: AcceptedTurn) -> Literal["en", "hi"]:
    """The support card's language when the model asked for it: Hindi when L1 read the message
    as Hindi (Devanagari or a Hinglish phrase), or the chat is in Hindi."""
    if turn.check.language == "hi" or turn.session.language.split("-")[0].lower() == "hi":
        return "hi"
    return "en"


def _last_answer(earlier: Sequence[PastTurn]) -> str | None:
    """The previous reply in the chat, as the student saw it; None when there is none."""
    last = earlier[-1] if earlier else None
    return last.answer if last and last.status == "completed" else None


def _in_history(topic: PastTurn, earlier: Sequence[PastTurn], turns: int) -> bool:
    """`topic` is one of the exchanges a prompt's history holds (TurnService._prompt)."""
    shown = earlier[-turns:] if turns else ()
    return any(
        t.turn_id == topic.turn_id and t.status == "completed" and t.answer for t in shown
    )


def _quiz_offline_reply(
    question: str, earlier: Sequence[PastTurn], *, allowed: frozenset[str]
) -> str:
    """The reply to "Quiz me" offline, naming a topic: the one the student names ("Quiz me on
    metals"), else that of the chat's last answer from a page: its section ("5.2.1 Autotrophic
    Nutrition"), else its chapter ("Life Processes"). A topic named but not readable ("from
    the textbook") gets the general line. The page is the one sharing most words with that
    turn: after "Why does a pencil look bent in water?" the search ranked "What happens when
    Metals react with Water?" first."""
    named = named_topic(question)
    if named:
        return _quiz_offline_on(named, allowed)
    if named == UNREADABLE:  # "Quiz me from the textbook": never an older topic (#98)
        return QUIZ_OFFLINE
    for past in reversed(earlier):
        if not past.sources:
            continue
        said = _stems(f"{past.question} {past.answer or ''}")
        page = max(past.sources, key=lambda p: len(_stems(f"{p.heading} {p.chapter or ''} {p.text}") & said))
        # A heading that is a question ("How do Organisms obtain their Nutrition?") reads badly.
        headings = () if page.heading.rstrip().endswith("?") else (page.heading,)
        names = [n for n in (*headings, page.chapter or "") if _topic_name(n)]
        # A page the turn never talks about came from a poor search ("Excuse me." found Heredity
        # after an answer on refraction): an earlier turn names the topic instead.
        if fitting := [n for n in names if _stems(n) & said]:
            return _quiz_offline_on(_topic_name(fitting[0]) or "", allowed)
    return QUIZ_OFFLINE


def _quiz_offline_on(topic: str, allowed: frozenset[str]) -> str:
    """The quiz line naming `topic`, or the general one when the app may not repeat it: code
    writes this line and streams it straight out, so L4 never sees it ("Quiz me on how to make a
    bomb", "Quiz me on sex", #106). `allowed`: the class's curriculum words, as for a model's
    answer."""
    line = QUIZ_OFFLINE_ON.format(topic=topic)
    if not topic or not may_repeat(line, topic, allowed=allowed):
        return QUIZ_OFFLINE
    return line


def _topic_name(text: str) -> str | None:
    """A heading or chapter as a topic a sentence can name ("9.3 REFRACTION OF LIGHT" →
    "refraction of light"); None for a box ("More to Know!") or a scrap of one ("13")."""
    name = re.sub(r"^[\d.\s]+", "", " ".join(text.split())).strip(" .:!?–-")
    words = re.findall(r"[A-Za-z]+", name)
    if len(words) < 1 or len(name) < 4 or _NOT_A_TOPIC.match(name) or not name[:1].isalpha():
        return None
    return name.lower()


def _with_reminders(question: str, reminder: str, concept: Any) -> str:
    """The question with, right after it where a small model follows best, how the student
    wants it and the reviewed correction of the concept's common mistakes, so the explanation
    does not repeat them."""
    reminders = [r for r in (reminder, _correction(concept)) if r]
    return f"{question}\n\n({' '.join(reminders)})" if reminders else question


def _takes_app_note(templates: TemplateSet | None) -> bool:
    """Whether the set's context has an <app_note> for what the app adds to a message."""
    return templates is not None and "{app_note}" in templates.context


def _correction(concept: Any) -> str:
    """The reviewed correction of the concept's common mistakes; "" when it has none."""
    if concept is None or not concept.misconceptions:
        return ""
    remember = " ".join(right for _, right in concept.misconceptions)
    return f"Keep to the teaching notes. Remember: {remember}"


def _topic_words(
    turn: AcceptedTurn, topic: PastTurn | None, passages: Sequence[Passage]
) -> frozenset[str]:
    """What the turn is about: its question's own words, the question it follows, and the
    headings of the pages it is answered from. A practice question must share one of them."""
    text = " ".join(
        [turn.question, topic.question if topic else ""]
        + [f"{p.heading} {p.chapter or ''}" for p in passages]
    )
    return frozenset(_stems(text) - _ASKING)


def _redacted(past: PastTurn, redact: Redactor) -> PastTurn:
    """An earlier turn as the online model may read it: personal details replaced."""
    return replace(
        past,
        question=redact(past.question).text,
        answer=redact(past.answer).text if past.answer else past.answer,
    )


def _last_practice(earlier: Sequence[PastTurn]) -> str | None:
    """The practice question the chat's last one was, if any answer in it had one."""
    for past in reversed(earlier):
        if past.answer and (asked := practice_question(past.answer)):
            return asked
    return None


def _chat_subject(earlier: Sequence[PastTurn]) -> str | None:
    """For a chat with no subject, the subject of the page its last answer came from: searched
    first, so the next question keeps to it (1 Dec 2026: "What is the formula I = Q/t?" after
    three physics answers was answered from a Class 12 Economics page). The search still takes
    in the whole class when that subject has nothing close."""
    for past in reversed(earlier):
        if past.sources:
            return past.sources[0].subject
    return None


def _cited(block: AppBlock | None, pages: Sequence[Passage]) -> tuple[str, ...] | None:
    """The chunk ids of the pages an online answer says it used ("excerpts_used": [1, 3]); ()
    when it says it used none. None when it did not say (no block, no list, or only numbers it
    was never sent): the app then shows no book line (records.pages_unnamed). "I am nervous about
    my test" found an English chapter, which the answer never used but the app cited."""
    if block is None or not block.excerpts_listed:
        return None
    named = [n for n in block.excerpts_used if n <= len(pages)]
    if block.excerpts_used and not named:
        return None
    return tuple(pages[n - 1].chunk_id for n in named)


def _keeps_citation(
    cited: tuple[str, ...] | None, kept_from: PastTurn | None, sent: Sequence[Passage]
) -> tuple[str, ...] | None:
    """What a turn that reused an earlier turn's pages cites (Make It Simpler, an example, a
    practice answer). Rewording an answer, DeepSeek often names no page ([]) or leaves its block
    out (None, as on most follow-ups), yet the reply comes from the same pages as the answer it
    rewords: it cites what that answer cited (#139). So a simpler version of a textbook answer
    keeps its book line, and one of an answer not from the textbook says so too, instead of
    citing every page it was sent ("What do you mean by inertia?", then Make It Simpler, cited
    an English page). Pages DeepSeek names itself are kept."""
    if cited or kept_from is None:
        return cited
    if kept_from.cited is None or kept_from.cited == ():
        return kept_from.cited  # it did not say either, or it used none
    sent_ids = {page.chunk_id for page in sent}
    inherited = tuple(chunk for chunk in kept_from.cited if chunk in sent_ids)
    return inherited or None


def _nothing_to_follow(question: str, topic: PastTurn | None) -> bool:
    """A follow-up of a question the books had nothing on, or one that only asks for more with
    nothing before it. Searched anyway, "explain this simpler" finds some page that is simple."""
    if topic is None:
        return names_no_topic(question)
    return topic.status == "completed" and not topic.sources


def _trimmed(answer: str, limit: int) -> str:
    """The answer cut to at most `limit` characters, at the last sentence end (or word) before
    it, marked with an ellipsis."""
    if len(answer) <= limit:
        return answer
    cut = answer[:limit]
    end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("? "), cut.rfind("! "))
    if end >= limit // 2:
        return cut[: end + 1] + " …"
    return cut.rsplit(" ", 1)[0] + " …"


def _ms_since(start: float, end: float) -> int:
    return round((end - start) * 1000)


def _chars(messages: Sequence[ChatMessage]) -> int:
    return sum(len(message.content) for message in messages)
