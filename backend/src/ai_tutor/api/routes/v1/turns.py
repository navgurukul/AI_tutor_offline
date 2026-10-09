# backend\src\ai_tutor\api\routes\v1\turns.py
"""Turns: one question and its answer, streamed as Server-Sent Events (03 §3)."""

import asyncio
import itertools
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ai_tutor.api import sse, stubs
from ai_tutor.api.schemas.common import HexIdPath, Limit
from ai_tutor.api.schemas.turns import AnswerDeltaEvent, Turn, TurnCreate, TurnList

router = APIRouter(prefix="/sessions/{session_id}/turns", tags=["turns"])


@router.post(
    "",
    operation_id="createTurn",
    response_model=None,
    responses={
        200: {"model": Turn, "content": {"text/event-stream": {"schema": {"type": "string"}}}}
    },
)
async def create_turn(session_id: HexIdPath, body: TurnCreate, request: Request) -> Response:
    """Streams the answer as Server-Sent Events, or returns the finished turn as JSON when the
    request sends `Accept: application/json`."""
    turn_id = stubs.new_id()
    if _wants_json(request.headers.get("accept", "")):
        turn = stubs.turn(session_id, turn_id, body.question, body.input_mode, stubs.utc_now())
        return JSONResponse(turn.model_dump(mode="json"))
    return StreamingResponse(_answer_stream(session_id, turn_id), media_type="text/event-stream")


@router.get("", operation_id="listTurns")
async def list_turns(session_id: HexIdPath, limit: Limit = 50) -> TurnList:
    return TurnList(turns=stubs.session_turns(session_id)[:limit])


@router.get("/{turn_id}", operation_id="getTurn")
async def get_turn(session_id: HexIdPath, turn_id: HexIdPath) -> Turn:
    return stubs.turn(session_id, turn_id)


def _wants_json(accept: str) -> bool:
    # The stream is the default, so a missing or wildcard Accept gets it too.
    return "application/json" in accept and "text/event-stream" not in accept


async def _answer_stream(session_id: str, turn_id: str) -> AsyncIterator[bytes]:
    event_ids = itertools.count(1)
    yield sse.event(next(event_ids), "turn.started", stubs.turn_started(session_id, turn_id))
    yield sse.event(next(event_ids), "retrieval.completed", stubs.retrieval())
    for text in stubs.answer_deltas():
        await asyncio.sleep(stubs.ANSWER_DELTA_DELAY_S)
        yield sse.event(next(event_ids), "answer.delta", AnswerDeltaEvent(text=text))
    yield sse.event(next(event_ids), "answer.completed", stubs.answer_completed(turn_id))
