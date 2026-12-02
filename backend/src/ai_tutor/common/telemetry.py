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
TurnStage = Literal["accepted", "retrieved", "streaming", "done"]  # how far a turn got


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
    history_msgs: int  # earlier exchanges carried into the prompt (context.history_turns at most)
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
    cached_prompt_tokens: int | None = None  # of prompt_tokens, read from the engine's cache
    interaction: str | None = None  # how the tutor was told to reply (tutor/interactions.py)
    # What the guardrails found, as labels only, never text: on the question ("crisis_strong",
    # "crisis_weak", "rule_change", "personal_details") and on the answer ("withdrawn",
    # "refused", "dropped_contact", "distress_card": the model wrote the support marker, which
    # outranks the others).
    guardrail_in: str | None = None
    guardrail_out: str | None = None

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
    answer: str
    interaction: str | None = None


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
