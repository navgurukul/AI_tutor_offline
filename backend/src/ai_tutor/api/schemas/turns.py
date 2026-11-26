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
)


class TurnCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"question": "What is inertia?", "input_mode": "text"},
                {"question": "What is inertia?", "input_mode": "text", "subject": "science"},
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


Guardrail = Literal["crisis_card", "withdrawn", "refused"]


class Helpline(BaseModel):
    name: str
    number: str = Field(description="As shown and dialled: 3 to 5 digits.")
    what: str = Field(description="Who it is for, in one line.")


class SupportCard(BaseModel):
    """The crisis support card, shown in place of an answer. Every word is from the app's
    reviewed helplines file, never from a model."""

    language: Literal["en", "hi"]
    title: str
    message: str
    helplines: list[Helpline]
    trusted_adult: str
    spoken: str = Field(description="What the voice reads: the numbers digit by digit.")


class Turn(BaseModel):
    turn_id: HexId
    session_id: HexId
    profile_id: HexId
    seq: int = Field(ge=1, description="1, 2, 3... within the session.")
    question: str
    input_mode: InputMode
    subject: str | None = Field(description="What the question was searched in; None: any.")
    class_level: ClassLevel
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
    guardrail: Guardrail | None = Field(
        default=None,
        description="How a guardrail changed the answer: crisis_card (the support card instead "
        "of an answer; `answer` is the card as text), withdrawn (an answer taken back; `answer` "
        "is the reply that replaced it) or refused (the model refused; `answer` is the safe "
        "reply). null: the answer is the model's.",
    )
    support_card: SupportCard | None = Field(
        default=None, description="With guardrail crisis_card: the card to show."
    )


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
    model: str = Field(description="The model that wrote the answer.")
    guardrail: Guardrail | None = Field(default=None, description="As Turn.guardrail.")


class SupportCardEvent(BaseModel):  # support.card
    card: SupportCard


class PersonalDetailsEvent(BaseModel):  # personal_details.noted
    note: str = Field(description="What to tell the student, once a chat.")
    kinds: list[Literal["name", "phone", "id", "email", "link", "address"]] = Field(
        description="What was replaced in what went to the online model."
    )


class AnswerWithdrawnEvent(BaseModel):  # answer.withdrawn
    replacement: str = Field(
        description="Shown and spoken in place of everything shown of the answer so far."
    )
    reason: Literal["blocked", "refused"] = Field(
        description="blocked: by the app's check of each sentence; refused: by the model."
    )