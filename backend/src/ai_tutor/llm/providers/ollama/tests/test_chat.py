"""The Ollama provider against a mocked HTTP API: no Ollama needed."""

import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest

from ai_tutor.common.errors import ModelTimeout, ModelUnavailable
from ai_tutor.llm import ChatEvent, ChatMessage, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.providers.ollama import OllamaChatModel, OllamaSettings

MODEL = "qwen3.5:2b-q4_K_M"
REQUEST = ChatRequest(
    [ChatMessage("system", "Patient tutor."), ChatMessage("user", "What is inertia?")],
    temperature=0.3,
    max_tokens=400,
)
# Ollama's last line: counts, and durations in nanoseconds.
DONE = {
    "message": {"role": "assistant", "content": ""},
    "done": True,
    "done_reason": "stop",
    "prompt_eval_count": 391,
    "prompt_eval_duration": 4_518_000_000,
    "eval_count": 221,
    "eval_duration": 11_800_000_000,
    "load_duration": 25_000_000,
}

Handler = Callable[[httpx.Request], httpx.Response]


def ndjson(*chunks: dict[str, Any]) -> bytes:
    return b"".join(json.dumps(chunk).encode() + b"\n" for chunk in chunks)


def word(text: str) -> dict[str, Any]:
    return {"message": {"role": "assistant", "content": text}, "done": False}


def model_with(handler: Handler, **settings: Any) -> OllamaChatModel:
    return OllamaChatModel(
        OllamaSettings(model=MODEL, **settings), transport=httpx.MockTransport(handler)
    )


async def collect(model: OllamaChatModel) -> list[ChatEvent]:
    return [event async for event in model.stream(REQUEST)]


async def test_it_streams_the_reply_then_reports_usage_in_milliseconds() -> None:
    model = model_with(
        lambda _: httpx.Response(200, content=ndjson(word("Inertia"), word(" is"), DONE))
    )

    events = await collect(model)

    assert events == [
        TextDelta("Inertia"),
        TextDelta(" is"),
        Completed(UsageReport(391, 221, prefill_ms=4518, generation_ms=11800, load_ms=25), "stop"),
    ]


async def test_it_sends_the_messages_and_the_options_the_profile_sets() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=ndjson(DONE))

    await collect(model_with(handler, num_ctx=2048, keep_alive="-1"))

    payload = sent[0]
    assert payload["model"] == MODEL
    assert payload["messages"] == [
        {"role": "system", "content": "Patient tutor."},
        {"role": "user", "content": "What is inertia?"},
    ]
    assert payload["stream"] is True
    assert payload["think"] is False  # qwen3.5 would spend the whole answer thinking
    assert payload["keep_alive"] == -1  # a number: Ollama rejects the text "-1"
    assert payload["options"] == {"num_ctx": 2048, "temperature": 0.3, "num_predict": 400}


async def test_an_answer_cut_by_the_token_cap_says_so() -> None:
    model = model_with(
        lambda _: httpx.Response(200, content=ndjson({**DONE, "done_reason": "length"}))
    )

    [completed] = await collect(model)

    assert isinstance(completed, Completed)
    assert completed.finish_reason == "length"


def refuse(error: type[httpx.TransportError]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("no", request=request)

    return handler


@pytest.mark.parametrize(
    ("handler", "error", "detail"),
    [
        (refuse(httpx.ConnectError), ModelUnavailable, "isn't running"),
        (refuse(httpx.ReadTimeout), ModelTimeout, "stopped responding"),
        (
            lambda _: httpx.Response(404, json={"error": f'model "{MODEL}" not found'}),
            ModelUnavailable,
            "isn't installed",
        ),
        (
            lambda _: httpx.Response(500, json={"error": "out of memory"}),
            ModelUnavailable,
            "couldn't",
        ),
    ],
)
async def test_engine_failures_become_tutor_errors(
    handler: Handler, error: type[Exception], detail: str
) -> None:
    with pytest.raises(error, match=detail):
        await collect(model_with(handler))


async def test_an_error_in_the_middle_of_the_stream_fails_the_answer() -> None:
    body = ndjson(word("Inertia"), {"error": "model runner has unexpectedly stopped"})
    stream = model_with(lambda _: httpx.Response(200, content=body)).stream(REQUEST)

    assert await anext(stream) == TextDelta("Inertia")
    with pytest.raises(ModelUnavailable):
        await anext(stream)


async def test_a_stream_that_ends_without_its_final_line_fails_the_answer() -> None:
    model = model_with(lambda _: httpx.Response(200, content=ndjson(word("Inertia"))))

    with pytest.raises(ModelUnavailable):
        await collect(model)


@pytest.mark.parametrize("invalid", [b"not-json\n", b"[]\n"])
async def test_a_malformed_stream_line_cannot_be_reported_as_a_success(invalid: bytes) -> None:
    body = ndjson(word("Inertia")) + invalid + ndjson(DONE)
    model = model_with(lambda _: httpx.Response(200, content=body))
    with pytest.raises(ModelUnavailable):
        await collect(model)


class EndlessBody(httpx.AsyncByteStream):
    """A reply that never finishes, and remembers whether the connection was closed."""

    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            yield ndjson(word(" more"))

    async def aclose(self) -> None:
        self.closed = True


async def test_closing_the_stream_early_closes_the_connection() -> None:
    """Closing the connection is what makes Ollama stop generating when the student stops."""
    body = EndlessBody()
    stream = model_with(lambda _: httpx.Response(200, stream=body)).stream(REQUEST)

    assert await anext(stream) == TextDelta(" more")
    await stream.aclose()

    assert body.closed


def tags(*names: str) -> Handler:
    return lambda _: httpx.Response(200, json={"models": [{"name": name} for name in names]})


async def test_health_is_ready_when_the_model_is_installed() -> None:
    health = await model_with(tags("nomic-embed-text:latest", MODEL)).health()

    assert health.status == "ready"


async def test_health_says_which_part_is_missing() -> None:
    not_installed = await model_with(tags("qwen2.5:1.5b")).health()
    not_running = await model_with(refuse(httpx.ConnectError)).health()

    assert (not_installed.status, not_installed.detail) == (
        "unavailable",
        "The tutor's AI model isn't installed.",
    )
    assert (not_running.status, not_running.detail) == (
        "unavailable",
        "The tutor's AI model isn't running.",
    )


async def test_warming_loads_the_model_at_the_size_answers_use() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"done": True, "done_reason": "load"})

    await model_with(handler, num_ctx=2048).warm()

    assert sent == [
        {"model": MODEL, "messages": [], "keep_alive": "30m", "options": {"num_ctx": 2048}}
    ]
