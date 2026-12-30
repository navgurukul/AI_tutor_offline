"""Answers with the online model when it can, and with the local model when it cannot.

`primary` is the online model (DeepSeek through the AI gateway); `fallback` the local one
(Ollama). Each question tries the online model first. If it fails before its first word, which
happens when there is no internet, the gateway is down, the token is refused, the first word
takes longer than `first_token_timeout_s` or the answer ends with no words at all (DeepSeek too
busy), the local model answers the same question. The online
model is then skipped for a while, so an offline laptop does not wait on it for every question,
and tried again after that. How long depends on the failure: as long as the online model's
error says (`TutorError.retry_after_s`: none for a question too long for it, until UTC midnight
for a used-up daily limit, an hour for a refused token), or `cooldown_s` when it does not say.

Words already shown cannot be taken back, so a failure after the first word, or a gap of more
than `word_timeout_s` between two words, ends that answer with its error, and the next question
goes to the local model.

A refusal is different (ContentRefused: DeepSeek's content_filter, before or after its first
word). It is final: it is passed on as it is, the local model is never asked the same question,
and the online model is not paused. The turn then shows a safe reply in place of the answer.

    [chat_model]
    provider = "hybrid"

    [chat_model.primary]
    provider = "openai_compat"
    ...

    [chat_model.fallback]
    provider = "ollama"
    ...
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Any

from ai_tutor.common.errors import ContentRefused, ModelTimeout, TutorError
from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm.ports import ChatEvent, ChatModel, ChatRequest, Completed
from ai_tutor.telemetry import hooks
from ai_tutor.telemetry.constants import NOT_SET_UP_HINT

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HybridSettings:
    # The online model's first word must arrive within this, or the local model answers.
    first_token_timeout_s: float = 4.0
    # After the online model fails, the local model answers for this long without trying it,
    # unless the failure says how long itself (TutorError.retry_after_s).
    cooldown_s: float = 60.0
    # Once the online answer has started, the longest gap between two of its words before it
    # is given up on; the read timeout under it is a minute.
    word_timeout_s: float = 10.0


# The longest any failure keeps the online model off, whatever a server's Retry-After says.
LONGEST_PAUSE_S = 24 * 3600.0
STALLED = ("The online AI model stopped in the middle of the answer.", "Please ask again.")


def create_chat_model(settings: Mapping[str, Any], ctx: ProviderContext) -> "HybridChatModel":
    values = dict(settings)
    primary_section = values.pop("primary", None)
    fallback_section = values.pop("fallback", None)
    hybrid = read_settings(HybridSettings, values, ctx.section)
    fallback = _create_child(fallback_section, f"{ctx.section}.fallback")
    primary = _create_child(primary_section, f"{ctx.section}.primary")
    return HybridChatModel(primary, fallback, hybrid)


def _create_child(section: object, path: str) -> ChatModel:
    if not isinstance(section, Mapping):
        raise ProfileError(f"{path}: expected a [{path}] section")
    provider = section.get("provider")
    if not isinstance(provider, str):
        raise ProfileError(f"{path}.provider: required")
    if provider == "hybrid":
        raise ProfileError(f"{path}.provider: a hybrid model cannot hold another")
    create = load_factory("llm", provider, "create_chat_model", section=path)
    model: ChatModel = create(section, ProviderContext(path))
    return model


class HybridChatModel:
    def __init__(
        self,
        primary: ChatModel,
        fallback: ChatModel,
        settings: HybridSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.id = f"hybrid:{primary.id}|{fallback.id}"
        # What the prompt is built for: the local model's, as it is the one that always runs.
        self.capabilities = fallback.capabilities
        self._primary = primary
        self._fallback = fallback
        self._settings = settings
        self._clock = clock
        self._skip_primary_until = -math.inf
        self._primary_failing = False
        # The app's Online/Offline switch: off, the local model answers every question and the
        # online one is never asked.
        self._online_enabled = True
        hooks.hybrid_owns_failures(primary)  # telemetry-hook

    @property
    def online_enabled(self) -> bool:
        return self._online_enabled

    def set_online_enabled(self, enabled: bool) -> None:
        if enabled and not self._online_enabled:
            # Switched back on: the next question tries the online model at once, rather than
            # waiting out a pause from a failure before it was switched off.
            self._skip_primary_until = -math.inf
        if enabled != self._online_enabled:
            log_event(
                logger,
                "llm.online_switched",
                f"Online answers switched {'on' if enabled else 'off'}",
                online_enabled=enabled,
            )
        self._online_enabled = enabled

    async def warm(self) -> None:
        # The local model stays loaded, so an answer without internet starts as fast as one with.
        await self._fallback.warm()

    async def prime(self, system_prefix: str) -> bool:
        # Only the local model reads its prompts on the laptop.
        return await self._fallback.prime(system_prefix)

    async def online_ready(self) -> bool:
        """The online model is set up and not skipped after a failure. It can still fail before
        its first word; the local model then answers."""
        return self._primary_due() and (await self._primary.health()).status != "unavailable"

    async def online_model(self) -> ChatModel | None:
        """The online model, when it may be asked now; None otherwise. For extras that must
        never fall back to the laptop's model (Check me's questions). Their failures do not pause
        the online model for answers."""
        return self._primary if await self.online_ready() else None

    async def health(self) -> ComponentHealth:
        fallback = await self._fallback.health()
        if fallback.status != "unavailable" or not self._primary_due():
            return fallback
        # The local model is down: a question can still be answered online.
        primary = await self._primary.health()
        return primary if primary.status != "unavailable" else fallback

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        """The online model reads `request.online` when there is one, the local model always
        `request` itself, so neither waits for the other's prompt to be built."""
        local_request = replace(request, online=None)
        due = self._primary_due()
        primary_health = await self._primary.health() if due else None
        if due and primary_health is not None and primary_health.status != "unavailable":
            hooks.llm_attempt(self._primary.id)  # telemetry-hook
            online = request.online is not None
            primary = self._primary.stream(request.online or local_request)
            first: ChatEvent | None = None
            try:
                async with asyncio.timeout(self._settings.first_token_timeout_s):
                    first = await anext(primary)
            except ContentRefused:
                # A refusal is final: the local model is never asked a question the online one
                # refused, and the online model is not paused, since it did its job.
                await primary.aclose()
                raise
            except (TutorError, TimeoutError, StopAsyncIteration) as error:
                await primary.aclose()
                hooks.llm_online_failed(error)  # telemetry-hook
                self._primary_failed(_reason(error), self._pause(error), before_first_word=True)
            except BaseException:
                await primary.aclose()
                raise
            else:
                if isinstance(first, Completed):
                    # It finished before its first word (DeepSeek too busy): nothing for the
                    # student to read, so the local model answers
                    # rather than a blank answer being shown.
                    await primary.aclose()
                    hooks.llm_online_failed(StopAsyncIteration())  # telemetry-hook
                    self._primary_failed(
                        "EMPTY_ANSWER", self._settings.cooldown_s, before_first_word=True
                    )
                    first = None
            if first is not None:
                hooks.llm_first_word(online=True)  # telemetry-hook
                self._primary_answered()
                async with aclosing(primary):
                    try:
                        yield _answered_by(first, self._primary.id, online=online)
                        while True:
                            try:
                                async with asyncio.timeout(self._settings.word_timeout_s):
                                    event = await anext(primary)
                            except StopAsyncIteration:
                                break
                            except TimeoutError:
                                raise ModelTimeout(*STALLED) from None
                            yield _answered_by(event, self._primary.id, online=online)
                    except ContentRefused:
                        raise
                    except TutorError as error:
                        hooks.llm_online_failed(error)  # telemetry-hook
                        self._primary_failed(
                            _reason(error), self._pause(error), before_first_word=False
                        )
                        raise
                return
        if not due:  # telemetry-hook
            hooks.llm_skipped("switch_off" if not self._online_enabled else "paused")
        elif primary_health is not None and primary_health.status == "unavailable":
            hooks.llm_skipped("not_configured" if primary_health.hint == NOT_SET_UP_HINT else "not_ready")
        hooks.llm_local_attempt(self._fallback.id)  # telemetry-hook
        async with aclosing(self._fallback.stream(local_request)) as fallback:
            async for event in fallback:
                yield _answered_by(event, self._fallback.id)

    async def aclose(self) -> None:
        try:
            await self._primary.aclose()
        finally:
            await self._fallback.aclose()

    def _primary_due(self) -> bool:
        return self._online_enabled and self._clock() >= self._skip_primary_until

    def _pause(self, error: BaseException) -> float:
        """How long the online model is skipped after this failure."""
        if isinstance(error, TutorError) and error.retry_after_s is not None:
            return min(error.retry_after_s, LONGEST_PAUSE_S)
        return self._settings.cooldown_s

    def _primary_failed(self, reason: str, pause_s: float, *, before_first_word: bool) -> None:
        self._skip_primary_until = self._clock() + pause_s
        self._primary_failing = True
        skipped = f"for the next {pause_s:g} s" if pause_s > 0 else "for this question only"
        log_event(
            logger,
            "llm.online_failed",
            f"{self._primary.id} failed ({reason}); {self._fallback.id} answers {skipped}",
            level=logging.WARNING,
            chat_model=self._primary.id,
            code=reason,
            before_first_word=before_first_word,
            pause_s=pause_s,
        )

    def _primary_answered(self) -> None:
        if self._primary_failing:
            self._primary_failing = False
            log_event(
                logger, "llm.online_back", f"{self._primary.id} answers again",
                chat_model=self._primary.id,
            )


def _reason(error: BaseException) -> str:
    """The code the failure is logged under."""
    if isinstance(error, TutorError):
        return error.code
    if isinstance(error, TimeoutError):
        return "FIRST_WORD_TIMEOUT"
    return "NO_ANSWER"


def _answered_by(event: ChatEvent, model_id: str, *, online: bool = False) -> ChatEvent:
    if isinstance(event, Completed) and event.model is None:
        return replace(event, model=model_id, online=online)
    return event
