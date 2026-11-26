"""Turns: one question and its answer, streamed as Server-Sent Events (03 §3).

A question without a session starts a new chat: its session is created only once the question
is accepted, so a refused first question leaves no empty chat behind.
"""

import itertools
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Literal, assert_never

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ai_tutor import tutor
from ai_tutor.api import errors, sse
from ai_tutor.api.deps import Sessions, Turns
from ai_tutor.api.schemas.common import HexIdPath, Limit, Offset
from ai_tutor.api.schemas.turns import (
    AnswerCompletedEvent,
    AnswerDeltaEvent,
    AnswerWithdrawnEvent,
    Helpline,
    PersonalDetailsEvent,
    RetrievalCompletedEvent,
    Source,
    SupportCard,
    SupportCardEvent,
    Turn,
    TurnCreate,
    TurnList,
    TurnStartedEvent,
    TurnTimings,
    Usage,
)
from ai_tutor.common.errors import TutorError
from ai_tutor.guardrails import SupportCard as Card
from ai_tutor.guardrails import support_card

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/profiles/{profile_id}", tags=["turns"])

_ANSWER_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {
        "model": Turn,
        "description": "The answer as Server-Sent Events (turn.started, retrieval.completed, "
        "answer.delta..., then answer.completed or error), or the finished turn as JSON when "
        "the request sends `Accept: application/json`. The guardrails add support.card (in "
        "place of retrieval and the answer), personal_details.noted and answer.withdrawn.",
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    },
    404: {"description": "PROFILE_NOT_FOUND or SESSION_NOT_FOUND"},
    409: {"description": "TURN_IN_PROGRESS"},
    503: {"description": "LLM_UNAVAILABLE"},
    504: {"description": "LLM_TIMEOUT"},
}


@router.post(
    "/prime",
    status_code=204,
    operation_id="primeTutor",
    responses={404: {"description": "PROFILE_NOT_FOUND"}},
)
async def prime(profile_id: HexIdPath, turns: Turns) -> None:
    """Gets the model ready for this student's next new chat, so its first answer starts as
    soon as the next ones do. The app sends it when a student opens the tutor; it returns once
    the model is ready, and does nothing while an answer is being written."""
    await turns.prime(profile_id)


@router.post(
    "/turns", operation_id="askInNewSession", response_model=None, responses=_ANSWER_RESPONSES
)
async def ask_in_new_session(
    profile_id: HexIdPath, body: TurnCreate, request: Request, turns: Turns
) -> Response:
    """Asks the first question of a new chat. `turn.started` carries its new `session_id`."""
    return await _ask(turns, request, profile_id, None, body)


@router.post(
    "/sessions/{session_id}/turns",
    operation_id="askInSession",
    response_model=None,
    responses=_ANSWER_RESPONSES,
)
async def ask_in_session(
    profile_id: HexIdPath, session_id: HexIdPath, body: TurnCreate, request: Request, turns: Turns
) -> Response:
    return await _ask(turns, request, profile_id, session_id, body)


@router.get("/turns", operation_id="listProfileTurns")
async def list_profile_turns(
    profile_id: HexIdPath, sessions: Sessions, limit: Limit = 50, offset: Offset = 0
) -> TurnList:
    """Every question the profile asked, across its chats, newest first."""
    sessions.check_profile(profile_id)
    page = sessions.profile_turns(profile_id, limit, offset)
    return TurnList(turns=[_turn(past) for past in page.items], has_more=page.has_more)


@router.get("/sessions/{session_id}/turns", operation_id="listTurns")
async def list_turns(
    profile_id: HexIdPath,
    session_id: HexIdPath,
    sessions: Sessions,
    limit: Limit = 50,
    offset: Offset = 0,
) -> TurnList:
    """The chat's turns, oldest first."""
    page = sessions.turns(profile_id, session_id, limit, offset)
    return TurnList(turns=[_turn(past) for past in page.items], has_more=page.has_more)


@router.get("/sessions/{session_id}/turns/{turn_id}", operation_id="getTurn")
async def get_turn(
    profile_id: HexIdPath, session_id: HexIdPath, turn_id: HexIdPath, sessions: Sessions
) -> Turn:
    return _turn(sessions.turn(profile_id, session_id, turn_id))


async def _ask(
    turns: tutor.TurnService,
    request: Request,
    profile_id: str,
    session_id: str | None,
    body: TurnCreate,
) -> Response:
    # Raises before anything streams, so these failures are plain HTTP errors (03 §3).
    turn = await turns.start(profile_id, session_id, body.question, body.input_mode, body.subject)
    if _wants_json(request.headers.get("accept", "")):
        return JSONResponse((await _run_to_end(turns, turn)).model_dump(mode="json"))
    return StreamingResponse(_answer_stream(turns, turn), media_type="text/event-stream")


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
                name, data = _on_the_wire(event, turn)
                yield sse.event(next(event_ids), name, data)
    except TutorError as error:
        yield sse.event(next(event_ids), "error", errors.problem(error))
    except Exception:
        logger.exception("Turn %s failed", turn.turn_id)
        yield sse.event(next(event_ids), "error", errors.problem(errors.internal_error()))


async def _run_to_end(turns: tutor.TurnService, turn: tutor.AcceptedTurn) -> Turn:
    """Runs the turn and returns it as stored. Errors raise, as plain HTTP errors."""
    async with aclosing(turns.run(turn)) as events:
        async for _ in events:
            pass
    return _turn(turn.past)  # run() filled it in as the turn ended


def _on_the_wire(event: tutor.TurnEvent, turn: tutor.AcceptedTurn) -> tuple[str, BaseModel]:
    match event:
        case tutor.TurnStarted():
            return "turn.started", TurnStartedEvent(
                turn_id=event.turn_id,
                session_id=event.session_id,
                profile_id=event.profile_id,
                seq=event.seq,
                subject=event.subject,
                class_level=event.class_level,
                new_session=turn.new_session,
                model=event.model,
                created_at=event.created_at,
            )
        case tutor.SourcesFound():
            return "retrieval.completed", RetrievalCompletedEvent(
                sources=[_source(passage) for passage in event.sources],
                context_chars=event.context_chars,
                retrieval_ms=event.retrieval_ms,
                follow_up=event.follow_up,
            )
        case tutor.AnswerDelta():
            return "answer.delta", AnswerDeltaEvent(text=event.text)
        case tutor.SupportCardShown():
            return "support.card", SupportCardEvent(card=_card(event.card))
        case tutor.PersonalDetailsNoted():
            return "personal_details.noted", PersonalDetailsEvent(
                note=event.note,
                kinds=list(event.kinds),  # type: ignore[arg-type]  # from guardrails/redact.py
            )
        case tutor.AnswerWithdrawn():
            return "answer.withdrawn", AnswerWithdrawnEvent(
                replacement=event.replacement, reason=event.reason
            )
        case tutor.AnswerFinished():
            return "answer.completed", AnswerCompletedEvent(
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
                model=event.model,
                guardrail=_guardrail(event.guardrail),
            )
        case _:
            assert_never(event)


def _turn(past: tutor.PastTurn) -> Turn:
    usage = (
        Usage(prompt_tokens=past.prompt_tokens, completion_tokens=past.completion_tokens)
        if past.prompt_tokens is not None or past.completion_tokens is not None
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
        session_id=past.session_id,
        profile_id=past.profile_id,
        seq=past.seq,
        question=past.question,
        input_mode=past.input_mode,
        subject=past.subject,
        class_level=past.class_level,
        status=past.status,
        answer=past.answer,
        finish_reason=past.finish_reason,
        error_code=past.error_code,
        sources=[_source(passage) for passage in past.sources],
        model=past.model,
        usage=usage,
        timings=timings,
        created_at=past.created_at,
        completed_at=past.completed_at,
        guardrail=_guardrail(past.guardrail),
        support_card=_stored_card(past.guardrail),
    )


def _guardrail(stored: str | None) -> Literal["crisis_card", "withdrawn", "refused"] | None:
    """PastTurn.guardrail on the wire: "crisis_card:hi" is crisis_card."""
    if stored is None:
        return None
    kind = stored.split(":", 1)[0]
    return kind if kind in ("crisis_card", "withdrawn", "refused") else None  # type: ignore[return-value]


def _stored_card(stored: str | None) -> SupportCard | None:
    """The card a crisis turn showed, in its language, from today's helplines file."""
    if stored is None or not stored.startswith("crisis_card"):
        return None
    language = "hi" if stored.endswith(":hi") else "en"
    return _card(support_card(language))


def _card(card: Card) -> SupportCard:
    return SupportCard(
        language=card.language,
        title=card.title,
        message=card.message,
        helplines=[Helpline(name=h.name, number=h.number, what=h.what) for h in card.helplines],
        trusted_adult=card.trusted_adult,
        spoken=card.spoken,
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