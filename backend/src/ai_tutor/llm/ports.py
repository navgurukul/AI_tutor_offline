"""The llm component's ports (14 §3). Standard library only: engine types stay in providers."""

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from ai_tutor.common.types import ComponentHealth


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatRequest:
    messages: Sequence[ChatMessage]
    temperature: float
    max_tokens: int
    # What to ask a hybrid model's online model instead: a prompt sized for a model that does
    # not run on the laptop. Every other model reads only the fields above.
    online: "ChatRequest | None" = None


@dataclass(frozen=True)
class ChatCapabilities:
    streaming: bool
    prefix_cache_reuse: bool  # can skip re-reading an unchanged prompt prefix
    max_context_tokens: int
    reports_prefill_timing: bool


@dataclass(frozen=True)
class UsageReport:
    """Token counts and timings in the same terms for every engine, so the turn CSVs keep
    their meaning when the engine changes. A timing is None when the engine does not report it."""

    prompt_tokens: int
    completion_tokens: int
    prefill_ms: int | None
    generation_ms: int | None
    load_ms: int | None
    # Of prompt_tokens, those the engine read from its prompt cache (DeepSeek bills them at a
    # lower rate); None when the engine does not say.
    cached_prompt_tokens: int | None = None


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Completed:
    usage: UsageReport
    finish_reason: Literal["stop", "length"]
    # The model that wrote this answer, when it is not the ChatModel's own id: a hybrid model
    # names the online or the local one, so the turn records which answered.
    model: str | None = None
    # The answer was to ChatRequest.online, so the turn records the prompt that was sent.
    online: bool = False


ChatEvent = TextDelta | Completed


class ChatModel(Protocol):
    id: str  # such as "ollama:qwen3.5:2b-q4_K_M", recorded with every turn
    capabilities: ChatCapabilities

    async def warm(self) -> None:
        """Loads the model so the first question does not pay for it."""
        ...

    async def prime(self, system_prefix: str) -> bool:
        """Reads the start of a system message ahead of the question, so each request whose
        system message starts with it reads only the rest. False when the engine cannot keep
        it, and then nothing was sent."""
        ...

    async def online_ready(self) -> bool:
        """True when the next question will go to a model that does not run on the laptop (a
        hybrid model's online one), as far as can be told without asking it. A prime then runs
        beside the answer instead of before it."""
        ...

    async def health(self) -> ComponentHealth: ...

    def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        """Yields TextDelta events, then exactly one Completed.

        Closing the generator early (aclose) must stop the engine's work within a second.
        Failures raise ModelUnavailable or ModelTimeout.
        """
        ...

    async def aclose(self) -> None:
        """Releases connections when the app stops."""
        ...
