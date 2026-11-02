"""HTTP models for /api/v2 turns and their answer stream (03 §3).

A turn is one question and its answer. Its `turn_id` is the reference for everything the backend
logged while answering it.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ai_tutor.api.schemas.common import (
    BookId,
    ClassLevel,
    Grade,
    HexId,
    InputMode,
    LibraryName,
    Subject,
    TurnLanguage,
)


class TurnCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"question": "What is inertia?", "input_mode": "text"},
                {"question": "What is inertia?", "input_mode": "text", "subject": "science"},
                {"question": "जड़त्व क्या है?", "input_mode": "text", "language": "hi-IN"},
            ]
        },
    )

    question: str = Field(
        min_length=1, max_length=1000, pattern=r"\S", examples=["What is inertia?"]
    )  # not only spaces
    input_mode: InputMode = "text"
    subject: Subject = Field(
        default=None,
        description="A new chat's subject; on an existing chat, this one question's. "
        "null, \"\" or leaving it out: the chat's own subject, or any subject.",
    )
    language: TurnLanguage | None = Field(
        default=None,
        description="A new chat's language; on an existing chat, this one question's. `hi-IN` "
        "takes the question in Hindi, Hinglish or English and answers in Hindi. null or leaving "
        "it out: the chat's own language, or `en-IN`.",
    )


class Source(BaseModel):
    book_id: BookId
    title: str
    grade: Grade
    subject: str | None = None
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
    profile_id: HexId
    seq: int = Field(ge=1, description="1, 2, 3... within the session.")
    question: str
    input_mode: InputMode
    subject: str | None = Field(description="What the question was searched in; None: any.")
    class_level: ClassLevel
    language: str = Field(description="BCP 47 tag: what the answer is in.")
    status: Literal["streaming", "completed", "cancelled", "failed"]
    answer: str | None = Field(default=None, description="As far as it got, if it did not finish.")
    finish_reason: Literal["stop", "length"] | None = None
    error_code: str | None = Field(default=None, description="Why a failed turn failed.")
    sources: list[Source]
    model: str
    usage: Usage | None = None
    timings: TurnTimings | None = None
    created_at: datetime
    completed_at: datetime | None = None


class TurnList(BaseModel):
    turns: list[Turn]
    has_more: bool


# The `data` of each answer stream event, by event name.


class TurnStartedEvent(BaseModel):  # turn.started
    turn_id: HexId
    session_id: HexId
    profile_id: HexId
    seq: int
    subject: str | None
    class_level: ClassLevel
    new_session: bool = Field(description="The question started this chat.")
    model: str
    created_at: datetime
    language: str = Field(description="BCP 47 tag: what the answer is in.")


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