"""ChatModel over an OpenAI-compatible /chat/completions API, streamed as server-sent events.

It answers with DeepSeek through NavGurukul's AI gateway, which holds the DeepSeek key. The
laptop holds only the gateway's token, in the environment variable `api_key_env` names, never in
the profile. A developer can point `base_url` at https://api.deepseek.com with their own key in
that variable: the API is the same.
"""

import importlib.metadata
import json
import logging
import os
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from ai_tutor.common.errors import ContentRefused, ModelTimeout, ModelUnavailable, TutorError
from ai_tutor.common.logs import log_event, private_model_input
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.types import ComponentHealth
from ai_tutor.guardrails.redact import hide_contact_details
from ai_tutor.llm.ports import (
    ChatCapabilities,
    ChatEvent,
    ChatRequest,
    Completed,
    TextDelta,
    UsageReport,
)

logger = logging.getLogger(__name__)

# (detail, hint), written for a student. A hybrid model answers with the local model instead,
# so a student sees these only when the online model is the profile's only one.
NOT_SET_UP = (
    "The online AI model isn't set up on this laptop.",
    "Ask your teacher to check the tutor's settings.",
)
NOT_REACHABLE = (
    "The online AI model can't be reached.",
    "Check the internet connection, then ask again.",
)
STOPPED_RESPONDING = ("The online AI model stopped responding.", "Please ask again.")
COULD_NOT_ANSWER = ("The online AI model couldn't answer that.", "Please ask again.")
REFUSED = ("The online AI model refused to answer that.", None)

# Sent with every request: the gateway counts its guardrails' refusals per app version, and can
# refuse versions too old for its rules.
try:
    _APP_VERSION = importlib.metadata.version("ai-tutor-backend")
except importlib.metadata.PackageNotFoundError:
    _APP_VERSION = "unknown"

# A refused token stays refused until the launcher registers the laptop again, which takes
# effect at the next start: asking every minute would only add a refusal to every question.
TOKEN_REFUSED_RETRY_S = 3600.0


@dataclass(frozen=True)
class OpenAICompatSettings:
    base_url: str  # up to and including the version, such as "https://<gateway>/v1"
    model: str  # such as "deepseek-flash"
    # The environment variable that holds the bearer token. The token is never in a profile.
    api_key_env: str = "AITUTOR_LLM_API_KEY"
    max_context_tokens: int = 65536
    connect_timeout_s: float = 5.0
    # The longest wait between two parts of the answer.
    read_timeout_s: float = 60.0
    # DeepSeek's thinking before it answers: "enabled", "disabled", or "" to send nothing and
    # leave it to the provider. NavGurukul's gateway enforces its own setting whatever is sent;
    # sending the same here makes DeepSeek called directly (dev.toml) behave like the gateway.
    thinking: str = ""


def create_chat_model(
    settings: Mapping[str, Any], ctx: ProviderContext
) -> "OpenAICompatChatModel":
    read = read_settings(OpenAICompatSettings, settings, ctx.section)
    if read.thinking not in ("", "enabled", "disabled"):
        raise ProfileError(f'{ctx.section}.thinking: expected "enabled", "disabled" or ""')
    return OpenAICompatChatModel(read, os.environ.get(read.api_key_env) or None)


class OpenAICompatChatModel:
    def __init__(
        self,
        settings: OpenAICompatSettings,
        api_key: str | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.id = f"openai_compat:{settings.model}"
        self.capabilities = ChatCapabilities(
            streaming=True,
            prefix_cache_reuse=False,
            max_context_tokens=settings.max_context_tokens,
            reports_prefill_timing=False,
        )
        self._settings = settings
        self._api_key = api_key
        headers = {"X-Tutor-App-Version": _APP_VERSION}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.AsyncClient(
            base_url=settings.base_url.rstrip("/") + "/",
            headers=headers,
            timeout=httpx.Timeout(settings.read_timeout_s, connect=settings.connect_timeout_s),
            transport=transport,
        )

    async def warm(self) -> None:
        """Nothing to load: the model runs on the provider's servers."""

    async def prime(self, system_prefix: str) -> bool:
        return False  # the provider caches prompts itself

    async def online_ready(self) -> bool:
        return self._api_key is not None

    async def health(self) -> ComponentHealth:
        # No request: health is checked before every question, and the online model's
        # reachability shows on the answer's own request.
        if not self._api_key:
            return ComponentHealth("unavailable", *NOT_SET_UP)
        return ComponentHealth("ready")

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        if not self._api_key:
            logger.warning("No token for %s: %s is not set", self.id, self._settings.api_key_env)
            raise ModelUnavailable(*NOT_SET_UP)
        # The last check before text leaves the laptop, whatever feature built the request
        # (answers, memory, suggestions, the getting-to-know-you questions): no mobile number,
        # email or Aadhaar number reaches the provider.
        messages: list[dict[str, str]] = []
        hidden: set[str] = set()
        for message in request.messages:
            checked = hide_contact_details(message.content)
            hidden |= checked.kinds
            messages.append({"role": message.role, "content": checked.text})
        if hidden:
            # Kinds only, never the text. Answers are redacted before this, so for them a hit
            # here is a detail the earlier check missed.
            log_event(logger, "guardrail.contact_hidden", kinds=sorted(hidden))
        payload = {
            "model": self._settings.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if self._settings.thinking:
            payload["thinking"] = {"type": self._settings.thinking}
        finish: str | None = None
        usage: Mapping[str, Any] = {}
        try:
            # Leaving this block closes the connection, which stops the answer upstream when the
            # student stops it.
            async with self._client.stream("POST", "chat/completions", json=payload) as response:
                if response.is_error:
                    await response.aread()
                    raise self._refused(
                        response.status_code, response.text, response.headers.get("retry-after")
                    )
                async for line in response.aiter_lines():
                    data = _event_data(line)
                    if data is None:
                        continue
                    if data == "[DONE]":
                        break
                    chunk = _decode(data)
                    if "error" in chunk:
                        if private_model_input.get():
                            logger.warning("%s failed mid-answer", self.id)
                        else:
                            logger.warning("%s failed mid-answer: %s", self.id, _error_text(chunk))
                        raise ModelUnavailable(*COULD_NOT_ANSWER)
                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        text = (choice.get("delta") or {}).get("content") or ""
                        if text:
                            yield TextDelta(text)
                        finish = choice.get("finish_reason") or finish
        except httpx.HTTPError as error:
            raise self._failed(error) from error
        if finish is None:
            logger.warning("%s's stream ended without a finish reason", self.id)
            raise ModelUnavailable(*COULD_NOT_ANSWER)
        if finish == "content_filter":
            # DeepSeek's own review refused it, with or without some text first. Final: the
            # turn withdraws whatever was shown, and no other model is asked.
            logger.warning("%s refused the answer (content_filter)", self.id)
            raise ContentRefused(*REFUSED)
        if finish not in ("stop", "length"):
            # insufficient_system_resource, often with no text at all.
            logger.warning("%s finished with %s", self.id, finish)
        reason: Literal["stop", "length"] = "length" if finish == "length" else "stop"
        yield Completed(_usage(usage), reason)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _failed(self, error: httpx.HTTPError) -> TutorError:
        if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
            logger.warning("%s is not reachable at %s: %s", self.id, self._settings.base_url, error)
            return ModelUnavailable(*NOT_REACHABLE)
        if isinstance(error, httpx.TimeoutException):
            logger.warning("%s did not respond within %ss", self.id, self._settings.read_timeout_s)
            return ModelTimeout(*STOPPED_RESPONDING)
        logger.warning("%s request failed: %r", self.id, error)
        return ModelUnavailable(*NOT_REACHABLE)

    def _refused(self, status: int, body: str, retry_after: str | None) -> TutorError:
        if _content_refused(status, body):
            # The gateway's content_refused, or DeepSeek's own 400 "Content Exists Risk" when a
            # developer calls it directly: the question itself was refused.
            logger.warning("%s refused the question (%s)", self.id, status)
            return ContentRefused(*REFUSED)
        why = {
            401: "the token was refused",
            402: "the account has no balance left",
            403: "the token was refused",
            413: "the question was too long",
            429: "too many requests",
        }.get(status, "the request failed")
        if private_model_input.get():
            logger.warning("%s answered %s (%s)", self.id, status, why)
        else:
            logger.warning("%s answered %s (%s): %s", self.id, status, why, body[:200])
        error = ModelUnavailable(*(NOT_SET_UP if status in (401, 403) else COULD_NOT_ANSWER))
        if status in (401, 403):
            error.retry_after_s = TOKEN_REFUSED_RETRY_S
        elif status == 413:
            error.retry_after_s = 0.0  # this question's own: the next one may be fine
        else:
            error.retry_after_s = _seconds(retry_after)
        return error


def _content_refused(status: int, body: str) -> bool:
    if status == 422 and "content_refused" in body:
        return True
    return status == 400 and "content exists risk" in body.lower()


def _seconds(retry_after: str | None) -> float | None:
    """A Retry-After header in seconds; None when it is missing or an HTTP date."""
    try:
        seconds = float(retry_after) if retry_after else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


def _event_data(line: str) -> str | None:
    """The data of one server-sent event line, or None for blank lines, comments and the like."""
    if not line.startswith("data:"):
        return None
    return line[len("data:") :].strip() or None


def _decode(data: str) -> dict[str, Any]:
    try:
        chunk = json.loads(data)
    except ValueError as error:
        # Its length only: an event may hold answer text (15 §8).
        logger.warning("The online model sent a malformed event (%d characters)", len(data))
        raise ModelUnavailable(*COULD_NOT_ANSWER) from error
    if not isinstance(chunk, dict):
        logger.warning("The online model sent a non-object event")
        raise ModelUnavailable(*COULD_NOT_ANSWER)
    return chunk


def _error_text(chunk: Mapping[str, Any]) -> str:
    error = chunk.get("error")
    message = error.get("message") if isinstance(error, dict) else error
    return str(message)[:200]


def _usage(usage: Mapping[str, Any]) -> UsageReport:
    # The provider reports token counts only; its timings are not ours to see.
    return UsageReport(
        prompt_tokens=usage.get("prompt_tokens") or 0,
        completion_tokens=usage.get("completion_tokens") or 0,
        prefill_ms=None,
        generation_ms=None,
        load_ms=None,
        cached_prompt_tokens=_cached(usage),
    )


def _cached(usage: Mapping[str, Any]) -> int | None:
    """The prompt tokens read from the provider's cache: DeepSeek's `prompt_cache_hit_tokens`,
    or OpenAI's `prompt_tokens_details.cached_tokens`; None when it says neither."""
    hit = usage.get("prompt_cache_hit_tokens")
    if isinstance(hit, int):
        return hit
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, Mapping) else None
    return cached if isinstance(cached, int) else None
