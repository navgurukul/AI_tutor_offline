# backend\src\ai_tutor\api\schemas\turns.py
"""HTTP models for /api/v1/sessions/{session_id}/turns and its answer stream (03 §3)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ai_tutor.api.schemas.common import BookId, Grade, HexId, InputMode, LibraryName


class TurnCreate(BaseModel):
    question: str = Field(min_length=1, max_length=1000, pattern=r"\S")  # not only spaces
    input_mode: InputMode = "text"


class Source(BaseModel):
    book_id: BookId
    title: str
    grade: Grade
    subject: str
    chapter: str | None = None
    heading: str
    page_start: int
    page_end: int
    library: LibraryName
    distance: float = Field(description="Cosine distance; lower is closer.")


class Usage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class TurnTimings(BaseModel):
    retrieval_ms: int | None = None
    prefill_ms: int | None = None
    ttft_ms: int | None = None
    total_ms: int | None = None


class Turn(BaseModel):
    turn_id: HexId
    session_id: HexId
    seq: int = Field(ge=1)
    question: str
    input_mode: InputMode
    status: Literal["streaming", "completed", "cancelled", "failed"]
    answer: str | None = None
    sources: list[Source]
    model: str
    usage: Usage | None = None
    timings: TurnTimings | None = None
    created_at: datetime
    completed_at: datetime | None = None


class TurnList(BaseModel):
    turns: list[Turn]


# The `data` of each answer stream event, by event name.


class TurnStartedEvent(BaseModel):  # turn.started
    turn_id: HexId
    session_id: HexId
    model: str
    created_at: datetime


class RetrievalCompletedEvent(BaseModel):  # retrieval.completed
    sources: list[Source]
    context_chars: int
    retrieval_ms: int
    follow_up: bool


class AnswerDeltaEvent(BaseModel):  # answer.delta
    text: str


class AnswerCompletedEvent(BaseModel):  # answer.completed
    turn_id: HexId
    answer: str
    finish_reason: Literal["stop", "length"]
    usage: Usage
    timings: TurnTimings
