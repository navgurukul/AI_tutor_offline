# backend\src\ai_tutor\api\routes\v1\turns.py
"""Turns: one question and its answer, streamed as Server-Sent Events (03 §3)."""

import itertools
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import assert_never

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ai_tutor import tutor
from ai_tutor.api import errors, sse
from ai_tutor.api.deps import Sessions, Turns
from ai_tutor.api.schemas.common import HexIdPath, InputMode, Limit
from ai_tutor.api.schemas.turns import (
    AnswerCompletedEvent,
    AnswerDeltaEvent,
    RetrievalCompletedEvent,
    Source,
    Turn,
    TurnCreate,
    TurnList,
    TurnStartedEvent,
    TurnTimings,
    Usage,
)
from ai_tutor.common.errors import TutorError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sessions/{session_id}/turns", tags=["turns"])


@router.post(
    "",
    operation_id="createTurn",
    response_model=None,
    responses={
        200: {"model": Turn, "content": {"text/event-stream": {"schema": {"type": "string"}}}}
    },
)
async def create_turn(
    session_id: HexIdPath, body: TurnCreate, request: Request, turns: Turns
) -> Response:
    """Streams the answer as Server-Sent Events, or returns the finished turn as JSON when the
    request sends `Accept: application/json`."""
    # Raises before anything streams, so these failures are plain HTTP errors (03 §3).
    turn = await turns.start(session_id, body.question, body.input_mode)
    if _wants_json(request.headers.get("accept", "")):
        finished = await _run_to_end(turns, turn, body.input_mode)
        return JSONResponse(finished.model_dump(mode="json"))
    return StreamingResponse(_answer_stream(turns, turn), media_type="text/event-stream")


@router.get("", operation_id="listTurns")
async def list_turns(session_id: HexIdPath, sessions: Sessions, limit: Limit = 50) -> TurnList:
    """The session's turns, oldest first."""
    return TurnList(turns=[_turn(session_id, past) for past in sessions.turns(session_id, limit)])


@router.get("/{turn_id}", operation_id="getTurn")
async def get_turn(session_id: HexIdPath, turn_id: HexIdPath, sessions: Sessions) -> Turn:
    return _turn(session_id, sessions.turn(session_id, turn_id))


def _turn(session_id: str, past: tutor.PastTurn) -> Turn:
    usage = (
        Usage(prompt_tokens=past.prompt_tokens, completion_tokens=past.completion_tokens)
        if past.prompt_tokens is not None and past.completion_tokens is not None
        else None
    )
    timings = (
        TurnTimings(
            retrieval_ms=past.retrieval_ms,
            prefill_ms=past.prefill_ms,
            ttft_ms=past.ttft_ms,
            total_ms=past.total_ms,
        )
        if past.total_ms is not None
        else None
    )
    return Turn(
        turn_id=past.turn_id,
        session_id=session_id,
        seq=past.seq,
        question=past.question,
        input_mode=past.input_mode,
        status=past.status,
        answer=past.answer,
        sources=[_source(passage) for passage in past.sources],
        model=past.model,
        usage=usage,
        timings=timings,
        created_at=past.created_at,
        completed_at=past.completed_at,
    )


def _wants_json(accept: str) -> bool:
    # The stream is the default, so a missing or wildcard Accept gets it too.
    return "application/json" in accept and "text/event-stream" not in accept


async def _answer_stream(
    turns: tutor.TurnService, turn: tutor.AcceptedTurn
) -> AsyncIterator[bytes]:
    """The turn as SSE. It ends with exactly one answer.completed or one error event."""
    event_ids = itertools.count(1)
    try:
        # aclosing: when the student stops the answer, the turn's own cleanup runs at once,
        # which closes the model's stream and lets the next question in.
        async with aclosing(turns.run(turn)) as events:
            async for event in events:
                name, data = _on_the_wire(event)
                yield sse.event(next(event_ids), name, data)
    except TutorError as error:
        yield sse.event(next(event_ids), "error", errors.problem(error))
    except Exception:
        logger.exception("Turn %s failed", turn.turn_id)
        yield sse.event(next(event_ids), "error", errors.problem(errors.internal_error()))


async def _run_to_end(
    turns: tutor.TurnService, turn: tutor.AcceptedTurn, input_mode: InputMode
) -> Turn:
    sources: list[Source] = []
    model = ""
    finished: tutor.AnswerFinished | None = None
    async with aclosing(turns.run(turn)) as events:
        async for event in events:
            match event:
                case tutor.TurnStarted():
                    model = event.model
                case tutor.SourcesFound():
                    sources = [_source(passage) for passage in event.sources]
                case tutor.AnswerFinished():
                    finished = event
    if finished is None:
        raise errors.internal_error()
    completed = _answer_completed(finished)
    return Turn(
        turn_id=turn.turn_id,
        session_id=turn.session.session_id,
        seq=turn.seq,
        question=turn.question,
        input_mode=input_mode,
        status="completed",
        answer=finished.answer,
        sources=sources,
        model=model,
        usage=completed.usage,
        timings=completed.timings,
        created_at=turn.created_at,
        completed_at=datetime.now(UTC).replace(microsecond=0),
    )


def _on_the_wire(event: tutor.TurnEvent) -> tuple[str, BaseModel]:
    match event:
        case tutor.TurnStarted():
            return "turn.started", TurnStartedEvent(
                turn_id=event.turn_id,
                session_id=event.session_id,
                model=event.model,
                created_at=event.created_at,
            )
        case tutor.SourcesFound():
            return "retrieval.completed", RetrievalCompletedEvent(
                sources=[_source(passage) for passage in event.sources],
                context_chars=event.context_chars,
                retrieval_ms=event.retrieval_ms,
                follow_up=False,  # follow-up handling is being redesigned; the field stays
            )
        case tutor.AnswerDelta():
            return "answer.delta", AnswerDeltaEvent(text=event.text)
        case tutor.AnswerFinished():
            return "answer.completed", _answer_completed(event)
        case _:
            assert_never(event)


def _answer_completed(event: tutor.AnswerFinished) -> AnswerCompletedEvent:
    return AnswerCompletedEvent(
        turn_id=event.turn_id,
        answer=event.answer,
        finish_reason=event.finish_reason,
        usage=Usage(
            prompt_tokens=event.usage.prompt_tokens,
            completion_tokens=event.usage.completion_tokens,
        ),
        timings=TurnTimings(
            retrieval_ms=event.timings.retrieval_ms,
            prefill_ms=event.timings.prefill_ms,
            ttft_ms=event.timings.ttft_ms,
            total_ms=event.timings.total_ms,
        ),
    )


def _source(passage: tutor.Passage) -> Source:
    return Source(
        book_id=passage.book_id,
        title=passage.title,
        grade=passage.grade,
        subject=passage.subject,
        chapter=passage.chapter,
        heading=passage.heading,
        page_start=passage.page_start,
        page_end=passage.page_end,
        library=passage.library,
        distance=passage.distance,
    )
