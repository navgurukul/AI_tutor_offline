"""ChatModel over Ollama's /api/chat, streamed as newline-delimited JSON.

Ported from the POC's services/ollama_client.py, where the reasons for these options were
measured on the reference laptop.
"""

import json
import logging
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from ai_tutor.common.errors import ModelTimeout, ModelUnavailable, TutorError
from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm.ports import (
    ChatCapabilities,
    ChatEvent,
    ChatRequest,
    Completed,
    TextDelta,
    UsageReport,
)

logger = logging.getLogger(__name__)

# (detail, hint), written for a student. The log line beside each says what happened.
NOT_RUNNING = (
    "The tutor's AI model isn't running.",
    "Close the tutor and open it again. If it keeps happening, tell your teacher.",
)
NOT_INSTALLED = (
    "The tutor's AI model isn't installed.",
    "Ask your teacher to reinstall the AI Tutor.",
)
STOPPED_RESPONDING = ("The tutor's AI model stopped responding.", "Please ask again.")
COULD_NOT_ANSWER = ("The tutor's AI model couldn't answer that.", "Please ask again.")


@dataclass(frozen=True)
class OllamaSettings:
    model: str
    host: str = "http://127.0.0.1:11434"
    num_ctx: int = 4096
    # Without it Ollama unloads the model after 5 idle minutes and the next question pays a
    # reload. A number is seconds (-1 keeps it loaded); text is a duration such as "30m".
    keep_alive: int | str = "30m"
    # Qwen3.5 thinks by default and spends the whole num_predict budget on a reasoning block
    # that Ollama strips from the reply, which leaves an empty answer.
    think: bool = False
    connect_timeout_s: float = 5.0
    # A cold load plus a 400-token answer on the reference laptop's CPU.
    read_timeout_s: float = 180.0
    # The model's chat format up to the system message's text, with {prefix} where it goes:
    # "<|im_start|>system\n{prefix}" for Qwen. A hybrid model like Qwen3.5 resumes a prompt
    # only from a checkpoint, which Ollama saves a few tokens before the end of each prompt;
    # priming sends the fixed prefix alone, raw, so one lands where every question's own text
    # begins. Unset: no priming.
    prime_prompt: str | None = None


def create_chat_model(settings: Mapping[str, Any], ctx: ProviderContext) -> "OllamaChatModel":
    return OllamaChatModel(read_settings(OllamaSettings, settings, ctx.section))


class OllamaChatModel:
    def __init__(
        self, settings: OllamaSettings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.id = f"ollama:{settings.model}"
        self.capabilities = ChatCapabilities(
            streaming=True,
            prefix_cache_reuse=True,  # Ollama keeps the KV cache of an unchanged prompt prefix
            max_context_tokens=settings.num_ctx,
            reports_prefill_timing=True,
        )
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.host,
            timeout=httpx.Timeout(settings.read_timeout_s, connect=settings.connect_timeout_s),
            transport=transport,
        )

    async def warm(self) -> None:
        # Empty messages only load the model. num_ctx must match real requests: Ollama keys a
        # loaded model by its options, and warming at another size reloads on the first question.
        payload: dict[str, Any] = {
            "model": self._settings.model,
            "messages": [],
            "keep_alive": self._keep_alive(),
            "options": {"num_ctx": self._settings.num_ctx},
        }
        try:
            response = await self._client.post("/api/chat", json=payload)
        except httpx.HTTPError as error:
            raise self._failed(error) from error
        if response.is_error:
            raise self._refused(response.status_code, response.text)

    async def prime(self, system_prefix: str) -> bool:
        if self._settings.prime_prompt is None:
            return False
        # Same num_ctx as a question, or Ollama reloads the model and the prime is lost.
        payload: dict[str, Any] = {
            "model": self._settings.model,
            "prompt": self._settings.prime_prompt.replace("{prefix}", system_prefix),
            "raw": True,
            "stream": False,
            "keep_alive": self._keep_alive(),
            "options": {"num_ctx": self._settings.num_ctx, "num_predict": 1},
        }
        try:
            response = await self._client.post("/api/generate", json=payload)
        except httpx.HTTPError as error:
            raise self._failed(error) from error
        if response.is_error:
            raise self._refused(response.status_code, response.text)
        return True

    async def online_ready(self) -> bool:
        return False  # it runs on the laptop

    async def health(self) -> ComponentHealth:
        try:
            response = await self._client.get("/api/tags", timeout=self._settings.connect_timeout_s)
            response.raise_for_status()
            installed = {model.get("name") for model in response.json().get("models", [])}
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("Ollama is not reachable at %s: %s", self._settings.host, error)
            return ComponentHealth("unavailable", *NOT_RUNNING)
        model = self._settings.model
        if model not in installed and f"{model}:latest" not in installed:
            logger.warning("Ollama has no model %r; pull it with `ollama pull %s`", model, model)
            return ComponentHealth("unavailable", *NOT_INSTALLED)
        return ComponentHealth("ready")

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        payload = {
            "model": self._settings.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": True,
            "think": self._settings.think,
            "keep_alive": self._keep_alive(),
            "options": {
                "num_ctx": self._settings.num_ctx,
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        try:
            # Leaving this block closes the connection, which is what stops Ollama generating
            # when the student stops the answer.
            async with self._client.stream("POST", "/api/chat", json=payload) as response:
                if response.is_error:
                    await response.aread()
                    raise self._refused(response.status_code, response.text)
                async for line in response.aiter_lines():
                    chunk = _decode(line)
                    if chunk is None:
                        continue
                    if "error" in chunk:
                        logger.warning("Ollama failed mid-answer: %s", chunk["error"])
                        raise ModelUnavailable(*COULD_NOT_ANSWER)
                    text = (chunk.get("message") or {}).get("content") or ""
                    if text:
                        yield TextDelta(text)
                    if chunk.get("done"):
                        length = chunk.get("done_reason") == "length"
                        reason: Literal["stop", "length"] = "length" if length else "stop"
                        yield Completed(_usage(chunk), reason)
                        return
        except httpx.HTTPError as error:
            raise self._failed(error) from error
        logger.warning("Ollama's stream ended without a final message")
        raise ModelUnavailable(*COULD_NOT_ANSWER)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _keep_alive(self) -> int | str:
        # Ollama reads a number as seconds and text as a duration, so "-1" has to go as -1.
        value = self._settings.keep_alive
        if isinstance(value, str) and value.lstrip("-").isdigit():
            return int(value)
        return value

    def _failed(self, error: httpx.HTTPError) -> TutorError:
        if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
            logger.warning("Ollama is not reachable at %s: %s", self._settings.host, error)
            return ModelUnavailable(*NOT_RUNNING)
        if isinstance(error, httpx.TimeoutException):
            logger.warning("Ollama did not respond within %ss", self._settings.read_timeout_s)
            return ModelTimeout(*STOPPED_RESPONDING)
        logger.warning("Ollama request failed: %r", error)
        return ModelUnavailable(*COULD_NOT_ANSWER)

    def _refused(self, status: int, body: str) -> TutorError:
        logger.warning("Ollama answered %s for %r: %s", status, self._settings.model, body[:200])
        if status == 404:
            return ModelUnavailable(*NOT_INSTALLED)
        return ModelUnavailable(*COULD_NOT_ANSWER)


def _decode(line: str) -> dict[str, Any] | None:
    if not line.strip():
        return None
    try:
        chunk = json.loads(line)
    except ValueError as error:
        # Its length only: a line of the answer stream may hold answer text (15 §8).
        logger.warning("Ollama sent a malformed stream line (%d characters)", len(line))
        raise ModelUnavailable(*COULD_NOT_ANSWER) from error
    if not isinstance(chunk, dict):
        logger.warning("Ollama sent a non-object stream line")
        raise ModelUnavailable(*COULD_NOT_ANSWER)
    return chunk


def _usage(done: Mapping[str, Any]) -> UsageReport:
    return UsageReport(
        prompt_tokens=done.get("prompt_eval_count") or 0,
        completion_tokens=done.get("eval_count") or 0,
        prefill_ms=_ms(done.get("prompt_eval_duration")),
        generation_ms=_ms(done.get("eval_duration")),
        load_ms=_ms(done.get("load_duration")),
    )


def _ms(nanoseconds: object) -> int | None:
    return round(nanoseconds / 1_000_000) if isinstance(nanoseconds, int) else None
