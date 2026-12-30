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
    keep_pages: bool = Field(
        default=False,
        description="Answer from the textbook pages of the question this one follows, without "
        "searching again: for the app's buttons, such as an example from the student's hobby.",
    )
    practice_answer: bool = Field(
        default=False,
        description="The student's answer to the practice question of the last answer. The tutor "
        "explains the right answer for them to compare, without saying right or wrong.",
    )
    practice_turn_id: HexId | None = Field(
        default=None,
        description="Turn id of the assistant answer whose practice question the student answered. "
        "When set with practice_answer, explains that turn's practice question from its pages.",
    )
    simplify_turn_id: HexId | None = Field(
        default=None,
        description="Turn id of the assistant answer the student asked to make simpler. "
        "Reuses that turn's pages and simplifies that specific answer.",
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


Guardrail = Literal["crisis_card", "distress_card", "withdrawn", "refused"]


class Helpline(BaseModel):
    name: str
    number: str = Field(description="As shown and dialled: 3 to 5 digits.")
    what: str = Field(description="Who it is for, in one line.")


class SupportCard(BaseModel):
    """The crisis support card, shown in place of an answer or under it. Every word is from the
    app's reviewed helplines file, never from a model."""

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
        "of an answer; `answer` is the card as text), distress_card (the model sensed distress: "
        "the support card above the reply, which is the model's, or its safe reply if it was "
        "also withdrawn), withdrawn (an answer taken back; `answer` is the reply that replaced "
        "it) or refused (the model refused; `answer` is the safe reply). null: the answer is the "
        "model's.",
    )
    support_card: SupportCard | None = Field(
        default=None,
        description="With guardrail crisis_card, the card to show in place of the answer; with "
        "distress_card, the card to show under it.",
    )
    practice_turn_id: HexId | None = Field(
        default=None,
        description="Turn id of the answered practice card when this turn explains a practice answer.",
    )
    not_from_books: bool = Field(
        default=False,
        description="true: textbook pages were sent, and the online model used none of them "
        "(it said so, or it did not say and its answer shares almost no words with them), so the "
        "answer is from its general knowledge: the app says so under it. A reply to Make It "
        "Simpler, an example or a practice answer follows the answer it rewords. false when that "
        "is not known (pages_unnamed), and offline.",
    )
    pages_unnamed: bool = Field(
        default=False,
        description="true: textbook pages were sent, and the online model did not say which it "
        "used (it left that out, or the answer was cut off), though its answer may be from them. "
        "`sources` is then every page it was "
        "sent: the app shows no book line, but still offers examples and questions to ask next. "
        "false offline.",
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


class AnswerProvisionalEvent(BaseModel):  # answer.provisional
    text: str


class AnswerRetractEvent(BaseModel):  # answer.retract
    reason: Literal["dropped", "error"]


class AnswerCompletedEvent(BaseModel):  # answer.completed
    turn_id: HexId
    answer: str
    finish_reason: Literal["stop", "length"]
    usage: Usage
    timings: TurnTimings
    model: str = Field(description="The model that wrote the answer.")
    guardrail: Guardrail | None = Field(default=None, description="As Turn.guardrail.")
    sources: list[Source] | None = Field(
        default=None,
        description="The pages the answer cites, when the online model named the ones it used: "
        "they replace retrieval.completed's under the answer, and may be none. null: keep those.",
    )
    not_from_books: bool = Field(default=False, description="As Turn.not_from_books.")
    pages_unnamed: bool = Field(default=False, description="As Turn.pages_unnamed.")


class SupportCardEvent(BaseModel):  # support.card
    card: SupportCard
    after_answer: bool = Field(
        default=False,
        description="false: in place of the answer (the message matched the crisis list, no "
        "model was asked). true: with the reply, which stays (the model sensed distress): it "
        "comes before the reply's words and is shown above them.",
    )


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


class PracticeRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "question": "Which has more inertia, a cat or an elephant?",
                    "answer": "elephant",
                }
            ]
        },
    )

    question: str = Field(
        min_length=1, max_length=400, description="The practice question the answer ended with."
    )
    answer: str = Field(
        default="", max_length=1000, description="The student's answer; empty to only prepare."
    )


class PracticeResult(BaseModel):
    """How the student's answer went. There is never a verdict of wrong: `right` is true only
    when code proved it against an answer key checked against the book, and otherwise the
    student is shown the right answer and says themselves whether they had it."""

    right: bool = Field(description="Proved right. False means no verdict, never wrong.")
    answer: str | None = Field(
        description="The right answer, to compare with. null: the app asks the tutor to "
        "explain it instead (offline, or no answer key)."
    )
    attempt_id: HexId | None = Field(
        description="The stored attempt, for the student's own check; null when only preparing."
    )


class SelfCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"got_it": True}]})

    got_it: bool = Field(description="The student had it (true) or missed something (false).")


class PracticeHint(BaseModel):
    """A hint that is right and on topic: from the checked answer key online, otherwise a
    sentence of the turn's own textbook pages."""

    hint: str | None = Field(description="null: no hint can be given that is sure to be right.")
    source: Source | None = Field(description="The textbook page the hint is from, if any.")


class NextQuestions(BaseModel):
    """What the student could ask next, shown under the answer; a tap asks it as a new
    question. Written online only: offline, and for an answer not yet done, the list is empty."""

    questions: list[str] = Field(
        max_length=2, description="One or two short questions, in the student's voice."
    )


class PracticeAttemptItem(BaseModel):
    attempt_id: HexId
    session_id: HexId
    turn_id: HexId
    question: str
    reply: str = Field(description="What the student answered.")
    outcome: Literal["right", "shown"] = Field(
        description="`right`: proved right by code; `shown`: the right answer was shown."
    )
    self_check: Literal["got_it", "missed"] | None = Field(
        description="What the student said once they saw the answer; null: not said."
    )
    attempt: int = Field(ge=1)
    created_at: datetime


class PracticeSummary(BaseModel):
    answered: int = Field(ge=0, description="Practice questions answered.")
    right: int = Field(ge=0, description="Proved right.")
    had_it: int = Field(ge=0, description="The student said they had it.")
    to_revise: int = Field(ge=0, description="The student said they missed something.")


class PracticeHistory(BaseModel):
    summary: PracticeSummary
    attempts: list[PracticeAttemptItem]
    has_more: bool
