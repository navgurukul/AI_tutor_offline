"""TurnLog: the port a turn's measurements leave through, and what it carries (15 §4).

TurnService hands over one TurnRecord per turn that started, at its end, whether it completed,
was cancelled or failed. The API's implementation writes it to turns-backend.csv and to the
log as `turn.completed`, so the two never disagree.

A TurnRecord holds timings, sizes and outcomes, never text (09 §4). PromptCapture is the one
exception: the exact prompt and answer, for development only, handed over only to a TurnLog
that `captures_prompts`, which a packaged build never does.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

TurnStatus = Literal["completed", "cancelled", "failed"]
# How far a turn got. Only a Hindi turn is "translated" on the way to "retrieved".
TurnStage = Literal["accepted", "translated", "retrieved", "streaming", "done"]


@dataclass(frozen=True)
class TurnRecord:
    """A turn's columns of turns-backend.csv, except those the API knows (profile, version)."""

    turn_id: str
    session_id: str
    chat_model: str
    template_set: str
    status: TurnStatus
    last_stage: TurnStage
    question_chars: int
    history_msgs: int  # earlier questions carried into the prompt (0 or 1)
    accept_ms: int  # start() called → accepted: session lookup and model health check
    retrieval_ms: int | None = None
    sources: int | None = None  # passages retrieved, including any the budget cut
    passages_read: int | None = None  # passages given to the model, after the budget
    context_chars: int | None = None
    prompt_chars: int | None = None  # all the messages sent
    prompt_tokens: int | None = None  # the whole prompt, cached tokens included (05 §2)
    completion_tokens: int | None = None
    prefill_ms: int | None = None
    generation_ms: int | None = None
    load_ms: int | None = None
    ttft_ms: int | None = None  # start() called → first answer token
    total_ms: int | None = None  # start() called → last token; empty unless completed
    max_gap_ms: int | None = None  # longest pause between two answer deltas
    answer_chars: int | None = None
    finish_reason: Literal["stop", "length"] | None = None
    error_code: str | None = None
    idle_s: float | None = None  # since the previous turn ended; None for the first
    power: Literal["ac", "battery"] | None = None
    free_ram_mb: int | None = None
    language: str | None = None
    question_translate_ms: int | None = None  # the question into English; empty if it needed none
    answer_translate_ms: int | None = None  # every sentence of the answer into Hindi, added up

    @property
    def tokens_per_second(self) -> float | None:
        if not self.generation_ms or self.completion_tokens is None:
            return None
        return round(self.completion_tokens / self.generation_ms * 1000, 1)


@dataclass(frozen=True)
class PromptCapture:
    """What the model was sent and what it answered. Development only (15 §8)."""

    turn_id: str
    session_id: str
    chat_model: str
    template_set: str
    status: TurnStatus
    messages: tuple[tuple[str, str], ...]  # (role, content)
    temperature: float
    max_tokens: int
    answer: str  # as the model wrote it
    translated_answer: str | None = None  # as the student read it, when that is not the same


class TurnLog(Protocol):
    captures_prompts: bool

    def record(self, turn: TurnRecord) -> None:
        """Must not block: it is called on the event loop at the end of every turn."""
        ...

    def capture(self, prompt: PromptCapture) -> None:
        """Called only when `captures_prompts` is true."""
        ...


class NoTurnLog:
    """Keeps nothing: for a TurnService run without the API, as in its own tests."""

    captures_prompts = False

    def record(self, turn: TurnRecord) -> None:
        pass

    def capture(self, prompt: PromptCapture) -> None:
        pass
