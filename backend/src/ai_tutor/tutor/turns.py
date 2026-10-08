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
import contextvars
import logging
import math
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from ai_tutor.common import logs, machine
from ai_tutor.common.errors import ModelTimeout, ModelUnavailable, TurnInProgress, TutorError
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
from ai_tutor.tutor.passages import format_excerpts, prompt_passages
from ai_tutor.tutor.prompts import TemplateSet, build_messages
from ai_tutor.tutor.sessions import Session, SessionService

logger = logging.getLogger(__name__)

BUSY = ("The tutor is still answering the last question.", "Wait for it to finish, or press Stop.")
CUT_SHORT = ("The answer stopped before it was finished.", "Please ask again.")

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


@dataclass(frozen=True)
class TurnStarted:
    turn_id: str
    session_id: str
    model: str
    created_at: datetime


@dataclass(frozen=True)
class SourcesFound:
    sources: tuple[Passage, ...]  # what the model is given, after the budget
    context_chars: int
    retrieval_ms: int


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
    ) -> None:
        self._chat = chat
        self._knowledge = knowledge
        self._sessions = sessions
        self._policy = policy
        self._turn_log = turn_log or NoTurnLog()
        self._templates = TemplateSet.load(policy.prompts.template_set)
        self._gate = asyncio.Lock()
        self._claimed: str | None = None  # the turn start() accepted and run() has not begun
        self._claimed_at = math.inf  # when start() accepted it; inf while start() still checks
        # That turn once accepted, with its context, so its record carries its own request's ids.
        self._waiting: tuple[AcceptedTurn, contextvars.Context] | None = None
        self._last_ended: float | None = None  # time.perf_counter() when the last turn ended

    async def start(self, session_id: str, question: str) -> AcceptedTurn:
        """Accepts a question if the session exists, no turn is running and the model is up.

        Raises SessionNotFound, TurnInProgress or ModelUnavailable otherwise, before anything
        has streamed.
        """
        received = time.perf_counter()
        logs.session_id.set(session_id)
        try:
            session, turn_id = await self._claim(session_id)
        except TutorError as error:
            log_event(logger, "turn.refused", f"turn refused: {error.code}", code=error.code)
            raise

        question = question.strip()
        seq = self._sessions.record_question(session, question)
        accept_ms = _ms_since(received, time.perf_counter())
        log_event(logger, "turn.stage", level=logging.DEBUG, stage="accepted", at_ms=accept_ms)
        turn = AcceptedTurn(turn_id, session, question, seq, _now(), received, accept_ms)
        self._waiting = (turn, contextvars.copy_context())
        return turn

    def close(self) -> None:
        """Records a turn still waiting for its answer to start. Call it at shutdown."""
        self._abandon()

    async def _claim(self, session_id: str) -> tuple[Session, str]:
        session = self._sessions.get(session_id)
        if self._busy():
            raise TurnInProgress(*BUSY)
        self._abandon()  # a turn accepted earlier whose answer never started: this one replaces it
        turn_id = uuid4().hex
        self._claimed, self._claimed_at = turn_id, math.inf  # before the first await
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
        return session, turn_id

    async def run(self, turn: AcceptedTurn) -> AsyncGenerator[TurnEvent, None]:
        """Retrieves, builds the prompt and streams the answer, as events."""
        if self._claimed != turn.turn_id:  # it waited too long, and another turn was accepted
            log_event(logger, "turn.refused", "turn refused: replaced", code=TurnInProgress.code)
            raise TurnInProgress(*BUSY)
        async with self._gate:
            self._claimed, self._waiting = None, None
            session = turn.session
            logs.session_id.set(session.session_id)
            logs.turn_id.set(turn.turn_id)
            meter = self._meter(turn)
            request: ChatRequest | None = None
            parts: list[str] = []
            try:
                yield TurnStarted(turn.turn_id, session.session_id, self._chat.id, turn.created_at)

                found = await self._knowledge.retrieve(
                    RetrievalQuery(turn.question, session.grade, session.subject)
                )
                sent = prompt_passages(
                    found.passages,
                    turn.question,
                    passage_max_chars=self._policy.context.passage_max_chars,
                    budget_chars=self._policy.context.budget_chars,
                    reuse=session.excerpts,
                )
                session.excerpts = {passage.chunk_id: passage.text for passage in sent}
                excerpts = format_excerpts(sent)
                meter.retrieved(found, len(sent), len(excerpts))
                yield SourcesFound(tuple(sent), len(excerpts), found.retrieval_ms)

                messages = build_messages(
                    self._templates,
                    grade=session.grade,
                    subject=session.subject,
                    question=turn.question,
                    excerpts=excerpts,
                )
                request = ChatRequest(
                    messages,
                    temperature=self._policy.generation.temperature,
                    max_tokens=self._policy.generation.max_tokens,
                )
                meter.prompt(messages)
                completed: Completed | None = None
                async with aclosing(self._chat.stream(request)) as stream:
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
                if self._turn_log.captures_prompts and request is not None:
                    self._turn_log.capture(meter.capture(request, "".join(parts)))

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
        self._first_token: float | None = None
        self._last_token: float | None = None
        self._max_gap_ms: int | None = None
        self._completed: Completed | None = None
        self._ended: float | None = None

    def retrieved(self, found: RetrievalResult, passages_read: int, context_chars: int) -> None:
        self._found, self._passages_read, self._context_chars = found, passages_read, context_chars
        self._reached("retrieved", time.perf_counter())

    def prompt(self, messages: list[ChatMessage]) -> None:
        self._prompt_chars = sum(len(message.content) for message in messages)

    def token(self) -> None:
        now = time.perf_counter()
        if self._last_token is None:
            self._first_token = now
            self._reached("streaming", now)
        else:
            gap = _ms_since(self._last_token, now)
            self._max_gap_ms = gap if self._max_gap_ms is None else max(self._max_gap_ms, gap)
        self._last_token = now

    def finished(self, completed: Completed) -> None:
        self._completed, self._ended = completed, time.perf_counter()
        self._reached("done", self._ended)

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
            history_msgs=0,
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
        )

    def _reached(self, stage: TurnStage, at: float) -> None:
        self._stage = stage
        at_ms = _ms_since(self._turn.received, at)
        log_event(logger, "turn.stage", level=logging.DEBUG, stage=stage, at_ms=at_ms)

    def _since_received(self, mark: float | None) -> int | None:
        return None if mark is None else _ms_since(self._turn.received, mark)


def _ms_since(start: float, end: float) -> int:
    return round((end - start) * 1000)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)
