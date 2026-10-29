"""Answers with the online model when it can, and with the local model when it cannot.

`primary` is the online model (DeepSeek through the AI gateway); `fallback` the local one
(Ollama). Each question tries the online model first. If it fails before its first word, which
happens when there is no internet, the gateway is down, the token is refused or the first word
takes longer than `first_token_timeout_s`, the local model answers the same question. The online
model is then skipped for `cooldown_s`, so an offline laptop does not wait on it for every
question, and tried again after that.

Words already shown cannot be taken back, so a failure after the first word ends that answer
with its error, and the next question goes to the local model.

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

from ai_tutor.common.errors import TutorError
from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.registry import load_factory
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm.ports import ChatEvent, ChatModel, ChatRequest, Completed

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HybridSettings:
    # The online model's first word must arrive within this, or the local model answers.
    first_token_timeout_s: float = 4.0
    # After the online model fails, the local model answers for this long without trying it.
    cooldown_s: float = 60.0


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

    async def warm(self) -> None:
        # The local model stays loaded, so an answer without internet starts as fast as one with.
        await self._fallback.warm()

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
        if self._primary_due() and (await self._primary.health()).status != "unavailable":
            online = request.online is not None
            primary = self._primary.stream(request.online or local_request)
            try:
                async with asyncio.timeout(self._settings.first_token_timeout_s):
                    first = await anext(primary)
            except (TutorError, TimeoutError, StopAsyncIteration) as error:
                await primary.aclose()
                self._primary_failed(error, before_first_word=True)
            except BaseException:
                await primary.aclose()
                raise
            else:
                self._primary_answered()
                async with aclosing(primary):
                    try:
                        yield _answered_by(first, self._primary.id, online=online)
                        async for event in primary:
                            yield _answered_by(event, self._primary.id, online=online)
                    except TutorError as error:
                        self._primary_failed(error, before_first_word=False)
                        raise
                return
        async with aclosing(self._fallback.stream(local_request)) as fallback:
            async for event in fallback:
                yield _answered_by(event, self._fallback.id)

    async def aclose(self) -> None:
        try:
            await self._primary.aclose()
        finally:
            await self._fallback.aclose()

    def _primary_due(self) -> bool:
        return self._clock() >= self._skip_primary_until

    def _primary_failed(self, error: BaseException, *, before_first_word: bool) -> None:
        self._skip_primary_until = self._clock() + self._settings.cooldown_s
        if isinstance(error, TutorError):
            reason = error.code
        elif isinstance(error, TimeoutError):
            reason = "FIRST_WORD_TIMEOUT"
        else:
            reason = "NO_ANSWER"
        self._primary_failing = True
        log_event(
            logger,
            "llm.online_failed",
            f"{self._primary.id} failed ({reason}); {self._fallback.id} answers for the next "
            f"{self._settings.cooldown_s:g} s",
            level=logging.WARNING,
            chat_model=self._primary.id,
            code=reason,
            before_first_word=before_first_word,
        )

    def _primary_answered(self) -> None:
        if self._primary_failing:
            self._primary_failing = False
            log_event(
                logger, "llm.online_back", f"{self._primary.id} answers again",
                chat_model=self._primary.id,
            )


def _answered_by(event: ChatEvent, model_id: str, *, online: bool = False) -> ChatEvent:
    if isinstance(event, Completed) and event.model is None:
        return replace(event, model=model_id, online=online)
    return event
