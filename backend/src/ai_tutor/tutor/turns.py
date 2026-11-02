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

A turn in Hindi runs the same way, in English, with translation on either side (hindi.py).
"""

import asyncio
import contextlib
import contextvars
import logging
import math
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from ai_tutor.common import logs, machine
from ai_tutor.common.errors import (
    ModelTimeout,
    ModelUnavailable,
    TranslationUnavailable,
    TurnInProgress,
    TutorError,
)
from ai_tutor.common.ids import new_id
from ai_tutor.common.logs import log_event
from ai_tutor.common.telemetry import (
    NoTurnLog,
    PromptCapture,
    TurnLog,
    TurnRecord,
    TurnStage,
    TurnStatus,
)
from ai_tutor.llm import ChatMessage, ChatModel, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.rag import KnowledgeBase, Passage, RetrievalQuery, RetrievalResult
from ai_tutor.translation import Translator
from ai_tutor.tutor.followups import is_follow_up, names_no_topic, topic_question
from ai_tutor.tutor.hindi import (
    NOT_IN_BOOKS_HI,
    Glossary,
    HindiAnswer,
    has_devanagari,
    is_hindi,
    sounds_hindi,
)
from ai_tutor.tutor.passages import format_excerpts, prompt_passages
from ai_tutor.tutor.prompts import TemplateSet, build_messages, question_to_english_messages
from ai_tutor.tutor.records import DEFAULT_LANGUAGE, InputMode, PastTurn, Session, now
from ai_tutor.tutor.sessions import SessionService

logger = logging.getLogger(__name__)

BUSY = ("The tutor is still answering the last question.", "Wait for it to finish, or press Stop.")
CUT_SHORT = ("The answer stopped before it was finished.", "Please ask again.")
# Said instead of an answer when nothing in the books is close enough. A small model asked
# without excerpts answers from its own knowledge, and too often wrongly.
NOT_IN_BOOKS = (
    "I couldn’t find this in your Class {grade} books. "
    "Try asking it another way, or ask your teacher."
)
NO_TRANSLATION = (
    "Hindi isn't ready on this laptop yet. You can ask in English for now.",
    "Restart the AI Tutor while connected to the internet, so it can finish downloading.",
)
# A question is short, and its translation shorter than a typical answer's first sentence.
_QUESTION_TO_ENGLISH_MAX_TOKENS = 80
# How many earlier questions are looked through for the topic a follow-up is about.
_TOPIC_LOOKBACK = 6

# An accepted turn starts streaming within milliseconds. One whose client went away in between
# never starts, and must not keep the tutor busy for good.
_START_WITHIN_S = 10.0


@dataclass(frozen=True)
class GenerationSettings:
    temperature: float = 0.3
    max_tokens: int = 400  # a cap, not a target: each character costs about 15 ms to write


@dataclass(frozen=True)
class ContextSettings:
    passage_max_chars: int = 600
    budget_chars: int = 1000  # every character of excerpt delays the first word


@dataclass(frozen=True)
class PromptSettings:
    template_set: str = "poc-v1"


@dataclass(frozen=True)
class TurnPolicy:
    generation: GenerationSettings = field(default_factory=GenerationSettings)
    context: ContextSettings = field(default_factory=ContextSettings)
    prompts: PromptSettings = field(default_factory=PromptSettings)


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
    language: str = DEFAULT_LANGUAGE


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


TurnEvent = TurnStarted | SourcesFound | AnswerDelta | AnswerFinished


class TurnService:
    """Runs turns one at a time: two generations on four cores make both slow (02 §6)."""

    def __init__(
        self,
        chat: ChatModel,
        knowledge: KnowledgeBase,
        sessions: SessionService,
        policy: TurnPolicy,
        turn_log: TurnLog | None = None,
        translator: Translator | None = None,
    ) -> None:
        self._chat = chat
        self._knowledge = knowledge
        self._sessions = sessions
        self._policy = policy
        self._turn_log = turn_log or NoTurnLog()
        self._translator = translator
        self._glossary = Glossary.load()
        self._templates = TemplateSet.load(policy.prompts.template_set)
        self._gate = asyncio.Lock()
        self._claimed: str | None = None  # the turn start() accepted and run() has not begun
        self._claimed_at = math.inf  # when start() accepted it; inf while start() still checks
        # That turn once accepted, with its context, so its record carries its own request's ids.
        self._waiting: tuple[AcceptedTurn, contextvars.Context] | None = None
        self._last_ended: float | None = None  # time.perf_counter() when the last turn ended

    async def start(
        self,
        profile_id: str,
        session_id: str | None,
        question: str,
        input_mode: InputMode = "text",
        subject: str | None = None,
        language: str | None = None,
    ) -> AcceptedTurn:
        """Accepts a question if the profile (and the session, when given) exists, no turn is
        running and the model is up.

        Without a `session_id` it starts a new session, in `subject` and `language` if given,
        once the question is accepted, so a refused first question leaves no empty session
        behind. `subject` on a question to an existing session searches that one question in it;
        None keeps the session's subject, which may itself be None: any subject. `language`
        works the same way: None keeps the session's.

        Raises ProfileNotFound, SessionNotFound, TranslationUnavailable, TurnInProgress or
        ModelUnavailable otherwise, before anything has streamed.
        """
        received = time.perf_counter()
        logs.profile_id.set(profile_id)
        logs.session_id.set(session_id)
        try:
            if session_id is None:
                self._sessions.check_profile(profile_id)
                existing = None
            else:
                existing = self._sessions.get(profile_id, session_id)
            language = language or (existing.language if existing else DEFAULT_LANGUAGE)
            if is_hindi(language):
                self._check_translation()
            turn_id, health_ms = await self._claim()
        except TutorError as error:
            log_event(logger, "turn.refused", f"turn refused: {error.code}", code=error.code)
            raise

        question = question.strip()
        session: Session | None = existing
        try:
            if session is None:
                session = self._sessions.create(profile_id, subject, language)
            logs.session_id.set(session.session_id)
            past = PastTurn(
                turn_id=turn_id,
                session_id=session.session_id,
                profile_id=profile_id,
                seq=0,
                question=question,
                input_mode=input_mode,
                subject=subject or session.subject,
                class_level=session.class_level,
                model=self._chat.id,
                created_at=now(),
                language=language,
            )
            seq = self._sessions.add_turn(past)
        except BaseException:
            self._claimed = None
            if existing is None and session is not None:
                with contextlib.suppress(Exception):  # the store is likely what failed
                    self._sessions.delete(profile_id, session.session_id)
            raise
        accept_ms = _ms_since(received, time.perf_counter())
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
            language=language,
        )
        turn = AcceptedTurn(
            turn_id, session, question, seq, past.created_at, received, accept_ms, past,
            new_session=existing is None,
        )
        self._waiting = (turn, contextvars.copy_context())
        return turn

    def close(self) -> None:
        """Records a turn still waiting for its answer to start. Call it at shutdown."""
        self._abandon()

    def _check_translation(self) -> None:
        if self._translator is None:
            raise TranslationUnavailable(*NO_TRANSLATION)
        health = self._translator.health()
        if health.status == "unavailable":
            raise TranslationUnavailable(health.detail or NO_TRANSLATION[0], health.hint)

    async def _claim(self) -> tuple[str, int]:
        if self._busy():
            raise TurnInProgress(*BUSY)
        self._abandon()  # a turn accepted earlier whose answer never started: this one replaces it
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
            parts: list[str] = []
            sent: list[Passage] = []
            hindi = is_hindi(past.language)
            hindi_answer: HindiAnswer | None = None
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
                    past.language,
                )

                question = turn.question
                if hindi:
                    question = await self._question_in_english(turn, meter)
                    past.question_en = question if question != turn.question else None

                asked = time.perf_counter()
                topic = self._topic(turn, question)
                search = f"{topic.english_question} {question}" if topic else question
                found = (
                    RetrievalResult((), 0)
                    if _nothing_to_follow(question, topic)
                    else await self._knowledge.retrieve(
                        RetrievalQuery(search, past.class_level, past.subject)
                    )
                )
                answered = time.perf_counter()
                sent = prompt_passages(
                    found.passages,
                    search,
                    passage_max_chars=self._policy.context.passage_max_chars,
                    budget_chars=self._policy.context.budget_chars,
                    reuse=self._sessions.excerpts(session.session_id),
                )
                self._sessions.set_excerpts(
                    session.session_id, {passage.chunk_id: passage.text for passage in sent}
                )
                excerpts = format_excerpts(sent)
                meter.retrieved(found, len(sent), len(excerpts), asked=asked, answered=answered)
                yield SourcesFound(
                    tuple(sent), len(excerpts), found.retrieval_ms, follow_up=topic is not None
                )

                if not sent:
                    answer = NOT_IN_BOOKS.format(grade=past.class_level)
                    if hindi:
                        past.answer_en = answer
                        answer = NOT_IN_BOOKS_HI.format(grade=past.class_level)
                    meter.token()
                    parts.append(answer)
                    yield AnswerDelta(answer)
                    meter.finished(Completed(UsageReport(0, 0, None, None, None), "stop"))
                    meter.status = "completed"
                    yield AnswerFinished(
                        turn.turn_id, answer, "stop", meter.usage(), meter.timings()
                    )
                    return

                building = time.perf_counter()
                history = ""
                if turn.seq > 1:
                    previous = self._sessions.turns(
                        session.profile_id, session.session_id, limit=1, offset=turn.seq - 2
                    ).items
                    if previous and previous[0].status == "completed" and previous[0].answer:
                        history = (
                            f"Student: {previous[0].english_question}\n"
                            f"Assistant: {previous[0].english_answer}"
                        )
                messages = build_messages(
                    self._templates,
                    grade=past.class_level,
                    subject=past.subject,
                    question=(
                        f"Earlier question: {topic.english_question}\nFollow-up: {question}"
                        if topic
                        else question
                    ),
                    excerpts=excerpts,
                    history=history,
                    for_translation=hindi,
                )
                request = ChatRequest(
                    messages,
                    temperature=self._policy.generation.temperature,
                    max_tokens=self._policy.generation.max_tokens,
                )
                meter.prompt(messages, building)
                meter.history_msgs = 1 if history else 0
                completed: Completed | None = None
                written = self._chat.stream(request)
                if hindi:
                    assert self._translator is not None  # start() checked
                    hindi_answer = HindiAnswer(self._translator, self._glossary, question)
                    meter.hindi_answer = hindi_answer
                    written = hindi_answer.translate(written)
                async with aclosing(written) as stream:
                    async for event in stream:
                        if isinstance(event, TextDelta):
                            meter.token()
                            parts.append(event.text)
                            yield AnswerDelta(event.text)
                        else:
                            completed = event
                if completed is None:
                    raise ModelTimeout(*CUT_SHORT)

                meter.finished(completed)
                timings = meter.timings()
                answer = "".join(parts)
                meter.status = "completed"  # even if the stream is closed after this event
                yield AnswerFinished(
                    turn.turn_id, answer, completed.finish_reason, completed.usage, timings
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
                self._turn_log.record(meter.record(answer_chars=sum(map(len, parts))))
                meter.fill(turn.past, "".join(parts), tuple(sent))
                if hindi_answer is not None:
                    turn.past.answer_en = hindi_answer.english or None
                self._sessions.finish_turn(turn.past)  # synchronous, and never raises
                if self._turn_log.captures_prompts and request is not None:
                    self._turn_log.capture(meter.capture(request, "".join(parts)))

    async def _question_in_english(self, turn: AcceptedTurn, meter: "_TurnMeter") -> str:
        """The question as the search and the model read it. See hindi.py for who translates."""
        started = time.perf_counter()
        if has_devanagari(turn.question):
            assert self._translator is not None  # start() checked
            english = await self._translator.to_english(turn.question)
        elif sounds_hindi(turn.question):
            english = await self._ask_model_for_english(turn.question)
        else:
            return turn.question
        meter.translated(english, started)
        return english or turn.question

    async def _ask_model_for_english(self, question: str) -> str:
        request = ChatRequest(
            question_to_english_messages(self._templates, question),
            temperature=0.0,
            max_tokens=_QUESTION_TO_ENGLISH_MAX_TOKENS,
        )
        parts: list[str] = []
        async with aclosing(self._chat.stream(request)) as stream:
            async for event in stream:
                if isinstance(event, TextDelta):
                    parts.append(event.text)
        lines = "".join(parts).strip().splitlines()
        return lines[0].strip(" \"'“”") if lines else ""

    def _topic(self, turn: AcceptedTurn, question: str) -> PastTurn | None:
        """For a follow-up, the earlier turn it is about; None for a question of its own."""
        if turn.seq <= 1 or not is_follow_up(question):
            return None
        offset = max(0, turn.seq - 1 - _TOPIC_LOOKBACK)
        try:
            earlier = self._sessions.turns(
                turn.session.profile_id, turn.session.session_id, turn.seq - 1 - offset, offset
            ).items
        except TutorError:
            return None  # searched as asked: worse excerpts, but still an answer
        index = topic_question([past.english_question for past in earlier])
        return None if index is None else earlier[index]

    def _busy(self) -> bool:
        if self._gate.locked():
            return True
        return self._claimed is not None and time.monotonic() - self._claimed_at < _START_WITHIN_S

    def _abandon(self) -> None:
        """Records the accepted turn whose run() never began as cancelled, and lets it go."""
        if self._waiting is None:
            return
        turn, context = self._waiting
        self._waiting = self._claimed = None
        turn.past.status, turn.past.completed_at = "cancelled", now()
        self._sessions.finish_turn(turn.past)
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
        self._first_token: float | None = None
        self._last_token: float | None = None
        self._max_gap_ms: int | None = None
        self._completed: Completed | None = None
        self._ended: float | None = None
        # The meter is made as run() begins: the gap since start() is the wait for the stream.
        self._run_started = time.perf_counter()
        self._prompt_sent: float | None = None
        self._question_translate_ms: int | None = None
        self.hindi_answer: HindiAnswer | None = None

    def translated(self, english: str, started: float) -> None:
        now = time.perf_counter()
        self._question_translate_ms = _ms_since(started, now)
        self._reached(
            "translated",
            now,
            translate_ms=self._question_translate_ms,
            english_chars=len(english),
        )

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

    def prompt(self, messages: list[ChatMessage], building: float) -> None:
        self._prompt_chars = sum(len(message.content) for message in messages)
        self._prompt_sent = time.perf_counter()
        log_event(
            logger,
            "turn.prompt",
            build_ms=_ms_since(building, self._prompt_sent),
            messages=len(messages),
            prompt_chars=self._prompt_chars,
        )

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
            language=self._turn.past.language,
            question_translate_ms=self._question_translate_ms,
            answer_translate_ms=self.hindi_answer.translate_ms if self.hindi_answer else None,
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
            answer=self.hindi_answer.english if self.hindi_answer else answer,
            translated_answer=answer if self.hindi_answer else None,
        )

    def _reached(self, stage: TurnStage, at: float, **fields: Any) -> None:
        """Logs the stage with `at_ms` on the turn's clock and the stage's own durations."""
        self._stage = stage
        at_ms = _ms_since(self._turn.received, at)
        log_event(logger, "turn.stage", stage=stage, at_ms=at_ms, **fields)

    def _since_received(self, mark: float | None) -> int | None:
        return None if mark is None else _ms_since(self._turn.received, mark)


def _nothing_to_follow(question: str, topic: PastTurn | None) -> bool:
    """A follow-up of a question the books had nothing on, or one that only asks for more with
    nothing before it. Searched anyway, "explain this simpler" finds some page that is simple."""
    if topic is None:
        return names_no_topic(question)
    return topic.status == "completed" and not topic.sources


def _ms_since(start: float, end: float) -> int:
    return round((end - start) * 1000)
