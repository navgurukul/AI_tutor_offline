"""TurnService: one question, answered from the textbook (02 §5).

A turn runs in two steps so the API can keep the contract's promise (03 §3): `start` checks
everything that must hold before an answer streams and raises a plain error otherwise, then
`run` streams the turn's events. `start` also claims the tutor for its turn, so a second
question sent meanwhile is refused there, as a plain error, and never in the middle of a stream.
Closing `run` early, as when the student presses Stop, closes the model's stream, which stops
the generation and frees the CPU.
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from ai_tutor.common.errors import ModelTimeout, ModelUnavailable, TurnInProgress
from ai_tutor.llm import ChatModel, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.rag import KnowledgeBase, Passage, RetrievalQuery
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
    ttft_ms: int | None  # turn accepted to first answer word
    total_ms: int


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
    ) -> None:
        self._chat = chat
        self._knowledge = knowledge
        self._sessions = sessions
        self._policy = policy
        self._templates = TemplateSet.load(policy.prompts.template_set)
        self._gate = asyncio.Lock()
        self._claimed: str | None = None  # the turn start() accepted and run() has not begun
        self._claimed_at = math.inf  # when start() accepted it; inf while start() still checks

    async def start(self, session_id: str, question: str) -> AcceptedTurn:
        """Accepts a question if the session exists, no turn is running and the model is up.

        Raises SessionNotFound, TurnInProgress or ModelUnavailable otherwise, before anything
        has streamed.
        """
        session = self._sessions.get(session_id)
        if self._busy():
            raise TurnInProgress(*BUSY)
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

        question = question.strip()
        seq = self._sessions.record_question(session, question)
        return AcceptedTurn(turn_id, session, question, seq, _now())

    async def run(self, turn: AcceptedTurn) -> AsyncGenerator[TurnEvent, None]:
        """Retrieves, builds the prompt and streams the answer, as events."""
        if self._claimed != turn.turn_id:  # it waited too long, and another turn was accepted
            raise TurnInProgress(*BUSY)
        async with self._gate:
            self._claimed = None
            started = time.perf_counter()
            session = turn.session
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
            parts: list[str] = []
            first_word: float | None = None
            completed: Completed | None = None
            async with aclosing(self._chat.stream(request)) as stream:
                async for event in stream:
                    if isinstance(event, TextDelta):
                        first_word = first_word or time.perf_counter()
                        parts.append(event.text)
                        yield AnswerDelta(event.text)
                    else:
                        completed = event
            if completed is None:
                raise ModelTimeout(*CUT_SHORT)

            timings = TurnTimings(
                retrieval_ms=found.retrieval_ms,
                prefill_ms=completed.usage.prefill_ms,
                ttft_ms=_ms_since(started, first_word),
                total_ms=_ms_since(started, time.perf_counter()) or 0,
            )
            # Timings and sizes only: what a student asked never goes into a log (09 §4).
            logger.info(
                "turn %s: ttft %s ms, total %s ms, prompt %s tokens, answer %s chars",
                turn.turn_id,
                timings.ttft_ms,
                timings.total_ms,
                completed.usage.prompt_tokens,
                sum(map(len, parts)),
            )
            yield AnswerFinished(
                turn.turn_id, "".join(parts), completed.finish_reason, completed.usage, timings
            )

    def _busy(self) -> bool:
        if self._gate.locked():
            return True
        return self._claimed is not None and time.monotonic() - self._claimed_at < _START_WITHIN_S


def _ms_since(start: float, end: float | None) -> int | None:
    return None if end is None else round((end - start) * 1000)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)
