"""Turns: one question and its answer, streamed as Server-Sent Events (03 §3).

A question without a session starts a new chat: its session is created only once the question
is accepted, so a refused first question leaves no empty chat behind.
"""

import itertools
import logging
import re
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import replace
from typing import assert_never, get_args

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ai_tutor import tutor
from ai_tutor.api import errors, sse
from ai_tutor.api.deps import AllServices, Learner, Practice, Sessions, Suggestions, Turns
from ai_tutor.api.routes.v2.profiles import _profile
from ai_tutor.api.schemas.common import HexIdPath, Limit, Offset
from ai_tutor.api.schemas.profiles import LearnedItem, LearnResult
from ai_tutor.api.schemas.turns import (
    AnswerCompletedEvent,
    AnswerDeltaEvent,
    AnswerProvisionalEvent,
    AnswerRetractEvent,
    AnswerWithdrawnEvent,
    Guardrail,
    Helpline,
    NextQuestions,
    PersonalDetailsEvent,
    PracticeAttemptItem,
    PracticeHint,
    PracticeHistory,
    PracticeRequest,
    PracticeResult,
    PracticeSummary,
    RetrievalCompletedEvent,
    SelfCheck,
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
from ai_tutor.guardrails import check_question, support_card
from ai_tutor.tutor.practice import asked_in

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
    profile_id: HexIdPath,
    session_id: HexIdPath,
    turn_id: HexIdPath,
    sessions: Sessions,
) -> Turn:
    return _turn(sessions.turn(profile_id, session_id, turn_id))


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/practice",
    operation_id="answerPractice",
    responses={404: {"description": "PROFILE_NOT_FOUND, SESSION_NOT_FOUND or TURN_NOT_FOUND"}},
)
async def answer_practice(
    profile_id: HexIdPath,
    session_id: HexIdPath,
    turn_id: HexIdPath,
    body: PracticeRequest,
    sessions: Sessions,
    practice: Practice,
) -> PracticeResult:
    """Your turn: the student's answer to the practice question this turn's answer ended with.

    Never says wrong. `right` is true only online, for a short answer, when code finds the
    answer key's short answer in the reply; the key is used only if that short answer is in this
    turn's textbook pages and DeepSeek gave it twice. Otherwise the reply gets the right answer
    to compare with, or none (offline), and the app asks the tutor to explain. Each reply is
    stored as an attempt. With an empty `answer` it only makes the key, as the question appears.
    """
    past = sessions.turn(profile_id, session_id, turn_id)
    asked = past.status == "completed" and past.answer and asked_in(body.question, past.answer)
    if not asked or not past.answer:
        return PracticeResult(right=False, answer=None, attempt_id=None)
    chat = _chat_questions(sessions, past)
    if not body.answer.strip():
        await practice.prepare(
            past.turn_id, body.question, past.answer, past.sources, past.class_level, chat
        )
        return PracticeResult(right=False, answer=None, attempt_id=None)
    marking = await practice.mark(
        past.turn_id, body.question, past.answer, past.sources, past.class_level, body.answer,
        chat,
    )
    attempt = sessions.add_attempt(
        profile_id, session_id, turn_id, body.question, body.answer.strip(),
        "right" if marking.right else "shown", past.concept_id,
    )
    return PracticeResult(
        right=marking.right, answer=marking.answer, attempt_id=attempt.attempt_id
    )


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/learn",
    operation_id="learnFromTurn",
    responses={404: {"description": "PROFILE_NOT_FOUND, SESSION_NOT_FOUND or TURN_NOT_FOUND"}},
)
async def learn_from_turn(
    profile_id: HexIdPath,
    session_id: HexIdPath,
    turn_id: HexIdPath,
    sessions: Sessions,
    learner: Learner,
    services: AllServices,
) -> LearnResult:
    """What the tutor learned about the student from this question, added to the profile for
    the next ones: hobbies and study notes the student mentioned ("I love football"). Online
    only, only for a student who agreed to the personal questions, and only from an answered
    question in the student's own words; nothing private is kept. The app sends it as an answer
    ends, and shows what was learned with an undo."""
    past = sessions.turn(profile_id, session_id, turn_id)
    interests: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    if past.status == "completed" and services.memory is not None:
        interests, notes = await services.memory.join(profile_id, turn_id)
    profile = learner.nothing(profile_id)
    return LearnResult(
        learned=[LearnedItem(kind="interest", text=i) for i in interests]
        + [LearnedItem(kind="note", text=n) for n in notes],
        profile=_profile(profile),
    )


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/practice/hint",
    operation_id="practiceHint",
    responses={404: {"description": "PROFILE_NOT_FOUND, SESSION_NOT_FOUND or TURN_NOT_FOUND"}},
)
async def practice_hint(
    profile_id: HexIdPath,
    session_id: HexIdPath,
    turn_id: HexIdPath,
    body: PracticeRequest,
    sessions: Sessions,
    practice: Practice,
) -> PracticeHint:
    """A hint for this turn's practice question that is right and on topic: the checked answer
    key's online, else the sentence of the turn's textbook pages closest to the question. No
    model writes a hint on the spot."""
    past = sessions.turn(profile_id, session_id, turn_id)
    if past.status != "completed" or not past.answer or not asked_in(body.question, past.answer):
        return PracticeHint(hint=None, source=None)
    hint = await practice.hint(
        past.turn_id, body.question, past.answer, past.sources, past.class_level,
        _chat_questions(sessions, past),
    )
    if hint is None:
        return PracticeHint(hint=None, source=None)
    return PracticeHint(
        hint=hint.text, source=_source(hint.passage) if hint.passage else None
    )


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/next",
    operation_id="nextQuestions",
    responses={404: {"description": "PROFILE_NOT_FOUND, SESSION_NOT_FOUND or TURN_NOT_FOUND"}},
)
async def next_questions(
    profile_id: HexIdPath,
    session_id: HexIdPath,
    turn_id: HexIdPath,
    sessions: Sessions,
    suggestions: Suggestions,
) -> NextQuestions:
    """One or two questions the student could ask next ("What are the types of force?"), for
    the app to show under this turn's answer. DeepSeek writes them once per turn from the
    question, the answer and its textbook pages, and only those that find a textbook page when
    searched in the student's class and subject are kept; offline, or for an answer that is not
    done, there are none. A tap sends one as a new question. None either where a guardrail
    acted (a support card, a withdrawn answer) or the message matched a crisis list: a student
    who may be struggling is not shown what to study next."""
    past = sessions.turn(profile_id, session_id, turn_id)
    # The pages the answer cites: none when it was not taught from the books.
    pages = past.cited_sources()
    if past.status != "completed" or not past.answer or not pages:
        return NextQuestions(questions=[])
    if past.guardrail is not None or check_question(past.question).crisis is not None:
        return NextQuestions(questions=[])
    made = await suggestions.suggest(
        past.turn_id, past.question, past.answer, pages, past.class_level, past.subject,
        _chat_questions(sessions, past),
    )
    return NextQuestions(questions=list(made))


@router.get("/practice", operation_id="listPractice")
async def list_practice(
    profile_id: HexIdPath, sessions: Sessions, limit: Limit = 50, offset: Offset = 0
) -> PracticeHistory:
    """My practice: every practice answer, newest first, and how they went overall."""
    page = sessions.attempts(profile_id, limit, offset)
    every = sessions.attempts(profile_id, 10_000, 0).items
    # One question answered several times counts once, by its last attempt.
    last: dict[str, tutor.PracticeAttempt] = {}
    for attempt in every:
        last.setdefault(attempt.turn_id, attempt)
    finals = list(last.values())
    summary = PracticeSummary(
        answered=len(finals),
        right=sum(1 for a in finals if a.outcome == "right"),
        had_it=sum(1 for a in finals if a.outcome != "right" and a.self_check == "got_it"),
        to_revise=sum(1 for a in finals if a.self_check == "missed"),
    )
    return PracticeHistory(
        summary=summary,
        attempts=[
            PracticeAttemptItem(
                attempt_id=a.attempt_id,
                session_id=a.session_id,
                turn_id=a.turn_id,
                question=a.question,
                reply=a.reply,
                outcome=a.outcome,
                self_check=a.self_check,
                attempt=a.attempt,
                created_at=a.created_at,
            )
            for a in page.items
        ],
        has_more=page.has_more,
    )


@router.post(
    "/practice/{attempt_id}/self-check",
    status_code=204,
    operation_id="selfCheckPractice",
    responses={404: {"description": "PROFILE_NOT_FOUND or ATTEMPT_NOT_FOUND"}},
)
async def self_check_practice(
    profile_id: HexIdPath, attempt_id: HexIdPath, body: SelfCheck, sessions: Sessions
) -> None:
    """What the student said once they saw the right answer: they had it, or missed something."""
    sessions.self_check(profile_id, attempt_id, "got_it" if body.got_it else "missed")


async def _ask(
    turns: tutor.TurnService,
    request: Request,
    profile_id: str,
    session_id: str | None,
    body: TurnCreate,
) -> Response:
    # Raises before anything streams, so these failures are plain HTTP errors (03 §3).
    turn = await turns.start(
        profile_id,
        session_id,
        body.question,
        body.input_mode,
        body.subject,
        keep_pages=body.keep_pages,
        practice_answer=body.practice_answer,
        practice_turn_id=body.practice_turn_id,
        simplify_turn_id=body.simplify_turn_id,
    )
    if _wants_json(request.headers.get("accept", "")):
        return JSONResponse((await _run_to_end(turns, turn)).model_dump(mode="json"))
    if request.headers.get("x-ai-tutor-provisional") == "1":
        turn = replace(turn, allow_provisional=True)
    return StreamingResponse(_answer_stream(turns, turn), media_type="text/event-stream")


def _chat_questions(sessions: tutor.SessionService, past: tutor.PastTurn) -> list[str]:
    """The chat's questions up to and including this turn's, oldest first: a name the student
    gave in one ("my name is Amit") is replaced in what DeepSeek reads about the turn."""
    chat = sessions.turns(past.profile_id, past.session_id, limit=past.seq).items
    return [turn.question for turn in chat]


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
                if isinstance(event, tutor.AnswerDelta) and event.text:
                    for chunk in re.finditer(r"\s*\S+|\s+", event.text):
                        yield sse.event(
                            next(event_ids), "answer.delta", AnswerDeltaEvent(text=chunk.group())
                        )
                    continue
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
        case tutor.AnswerProvisional():
            return "answer.provisional", AnswerProvisionalEvent(text=event.text)
        case tutor.AnswerRetract():
            return "answer.retract", AnswerRetractEvent(reason=event.reason)
        case tutor.SupportCardShown():
            return "support.card", SupportCardEvent(
                card=_card(event.card), after_answer=event.after_answer
            )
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
                sources=(
                    None if event.cited is None else [_source(page) for page in event.cited]
                ),
                not_from_books=event.not_from_books,
                pages_unnamed=event.pages_unnamed,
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
        sources=[_source(passage) for passage in past.cited_sources()],
        model=past.model,
        usage=usage,
        timings=timings,
        created_at=past.created_at,
        completed_at=past.completed_at,
        guardrail=_guardrail(past.guardrail),
        support_card=_stored_card(past.guardrail),
        practice_turn_id=past.practice_turn_id,
        not_from_books=past.not_from_books(),
        pages_unnamed=past.pages_unnamed(),
    )


def _guardrail(stored: str | None) -> Guardrail | None:
    """PastTurn.guardrail on the wire: "crisis_card:hi" is crisis_card."""
    if stored is None:
        return None
    kind = stored.split(":", 1)[0]
    return kind if kind in get_args(Guardrail) else None  # type: ignore[return-value]


def _stored_card(stored: str | None) -> SupportCard | None:
    """The card a turn showed, in place of its answer or under it, in its language, from
    today's helplines file."""
    if stored is None or stored.split(":", 1)[0] not in ("crisis_card", "distress_card"):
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