"""The OpenAI-compatible provider against a mocked HTTP API: no network needed."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ai_tutor.common.errors import ContentRefused, ModelTimeout, ModelUnavailable
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext
from ai_tutor.llm import ChatEvent, ChatMessage, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.providers.openai_compat import (
    OpenAICompatChatModel,
    OpenAICompatSettings,
    create_chat_model,
)
from ai_tutor.tutor.memory.extractor import MemoryExtractor

MODEL = "deepseek-flash"
BASE_URL = "https://gateway.example/v1"
REQUEST = ChatRequest(
    [ChatMessage("system", "Patient tutor."), ChatMessage("user", "What is inertia?")],
    temperature=0.3,
    max_tokens=400,
)

Handler = Callable[[httpx.Request], httpx.Response]


def sse(*chunks: dict[str, Any] | str) -> bytes:
    lines = [f"data: {c if isinstance(c, str) else json.dumps(c)}\n\n" for c in chunks]
    return "".join(lines).encode()


def word(text: str, finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]}


USAGE = {"choices": [], "usage": {"prompt_tokens": 391, "completion_tokens": 2}}


def model_with(
    handler: Handler, api_key: str | None = "token", **settings: Any
) -> OpenAICompatChatModel:
    return OpenAICompatChatModel(
        OpenAICompatSettings(base_url=BASE_URL, model=MODEL, **settings),
        api_key,
        transport=httpx.MockTransport(handler),
    )


async def collect(model: OpenAICompatChatModel) -> list[ChatEvent]:
    return [event async for event in model.stream(REQUEST)]


def answering(*chunks: dict[str, Any] | str) -> Handler:
    return lambda _: httpx.Response(200, content=sse(*chunks))


async def test_memory_refusal_does_not_log_gateway_response_text(caplog: pytest.LogCaptureFixture) -> None:
    secret = "private student text"
    model = model_with(lambda _: httpx.Response(429, text=secret))
    with pytest.raises(ModelUnavailable):
        await MemoryExtractor().extract(model, secret)
    assert secret not in caplog.text


async def test_it_streams_the_reply_then_reports_the_token_counts() -> None:
    model = model_with(answering(word("Inertia"), word(" is", "stop"), USAGE, "[DONE]"))

    events = await collect(model)

    assert events == [
        TextDelta("Inertia"),
        TextDelta(" is"),
        Completed(UsageReport(391, 2, prefill_ms=None, generation_ms=None, load_ms=None), "stop"),
    ]


async def test_it_sends_the_token_the_messages_and_the_generation_settings() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, content=sse(word("", "stop"), "[DONE]"))

    await collect(model_with(handler, api_key="secret"))

    request = sent[0]
    assert str(request.url) == f"{BASE_URL}/chat/completions"
    assert request.headers["authorization"] == "Bearer secret"
    payload = json.loads(request.content)
    assert payload["model"] == MODEL
    assert payload["messages"] == [
        {"role": "system", "content": "Patient tutor."},
        {"role": "user", "content": "What is inertia?"},
    ]
    assert (payload["stream"], payload["temperature"], payload["max_tokens"]) == (True, 0.3, 400)


async def test_no_mobile_number_email_or_aadhaar_leaves_the_laptop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Whatever built the request: here a profile note in the system message and a message the
    # memory extractor or a suggestion would send as it is.
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, content=sse(word("", "stop"), "[DONE]"))

    request = ChatRequest(
        [
            ChatMessage("system", "Patient tutor. Notes: likes cricket, mail riya@example.com"),
            ChatMessage("user", "mera number nau aath saat chhe paanch chaar teen do ek shunya"),
        ],
        temperature=0.3,
        max_tokens=400,
    )
    caplog.set_level("INFO")
    _ = [event async for event in model_with(handler).stream(request)]

    payload = json.loads(sent[0].content)
    assert payload["messages"] == [
        {"role": "system", "content": "Patient tutor. Notes: likes cricket, mail [email]"},
        {"role": "user", "content": "mera number [phone]"},
    ]
    assert "guardrail.contact_hidden" in caplog.text
    assert "nau aath" not in caplog.text and "riya@" not in caplog.text


async def test_an_answer_cut_at_max_tokens_finishes_with_length() -> None:
    events = await collect(model_with(answering(word("Inertia", "length"), "[DONE]")))

    assert isinstance(events[-1], Completed)
    assert events[-1].finish_reason == "length"


async def test_keep_alive_comments_and_blank_lines_are_skipped() -> None:
    body = b": keep-alive\n\n" + sse(word("Inertia", "stop"), "[DONE]")
    model = model_with(lambda _: httpx.Response(200, content=body))

    assert (await collect(model))[0] == TextDelta("Inertia")


async def test_without_a_token_it_is_unavailable_and_sends_nothing() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    model = model_with(handler, api_key=None)

    assert (await model.health()).status == "unavailable"
    with pytest.raises(ModelUnavailable):
        await collect(model)
    assert sent == []


async def test_with_a_token_it_is_ready_without_a_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("health must not reach the network")

    assert (await model_with(handler).health()).status == "ready"


@pytest.mark.parametrize("status", [401, 402, 403, 429, 500, 503])
async def test_a_refused_request_is_unavailable(status: int) -> None:
    model = model_with(lambda _: httpx.Response(status, json={"error": {"message": "no"}}))

    with pytest.raises(ModelUnavailable):
        await collect(model)


async def test_no_internet_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Name or service not known", request=request)

    with pytest.raises(ModelUnavailable):
        await collect(model_with(handler))


async def test_a_stalled_answer_is_a_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(ModelTimeout):
        await collect(model_with(handler))


async def test_an_error_event_mid_answer_is_unavailable() -> None:
    model = model_with(answering(word("Inertia"), {"error": {"message": "overloaded"}}))

    with pytest.raises(ModelUnavailable):
        await collect(model)


async def test_a_stream_that_ends_without_a_finish_reason_is_unavailable() -> None:
    with pytest.raises(ModelUnavailable):
        await collect(model_with(answering(word("Inertia"))))


async def test_a_malformed_event_is_unavailable() -> None:
    with pytest.raises(ModelUnavailable):
        await collect(model_with(answering("{not json")))


def test_the_factory_reads_the_token_from_the_named_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_GATEWAY_TOKEN", "from-env")
    settings = {
        "provider": "openai_compat",
        "base_url": BASE_URL,
        "model": MODEL,
        "api_key_env": "TEST_GATEWAY_TOKEN",
    }

    model = create_chat_model(settings, ProviderContext("chat_model.primary"))

    assert model.id == f"openai_compat:{MODEL}"
    assert model._api_key == "from-env"


def refusing(status: int, **headers: str) -> Handler:
    return lambda _: httpx.Response(status, json={"error": {"message": "no"}}, headers=headers)


async def refusal(handler: Handler) -> ModelUnavailable:
    with pytest.raises(ModelUnavailable) as caught:
        await collect(model_with(handler))
    return caught.value


async def test_a_question_too_long_says_to_ask_again_at_once() -> None:
    assert (await refusal(refusing(413))).retry_after_s == 0.0


async def test_a_refusal_with_retry_after_says_when_to_ask_again() -> None:
    assert (await refusal(refusing(429, **{"Retry-After": "5400"}))).retry_after_s == 5400.0
    assert (await refusal(refusing(429))).retry_after_s is None
    date = "Wed, 21 Oct 2026 07:28:00 GMT"
    assert (await refusal(refusing(429, **{"Retry-After": date}))).retry_after_s is None


async def test_a_refused_token_is_not_asked_again_for_an_hour() -> None:
    assert (await refusal(refusing(401))).retry_after_s == 3600.0


@pytest.mark.parametrize(("thinking", "sent"), [("disabled", {"type": "disabled"}), ("", None)])
async def test_thinking_is_sent_only_when_the_profile_names_it(
    thinking: str, sent: dict[str, str] | None
) -> None:
    payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, content=sse(word("Inertia", "stop"), "[DONE]"))

    await collect(model_with(handler, thinking=thinking))

    assert payloads[0].get("thinking") == sent


def test_the_factory_refuses_an_unknown_thinking_value() -> None:
    settings = {"base_url": BASE_URL, "model": MODEL, "thinking": "off"}

    with pytest.raises(ProfileError, match="thinking"):
        create_chat_model(settings, ProviderContext("chat_model.primary"))


@pytest.mark.parametrize(
    ("usage", "cached"),
    [
        ({"prompt_tokens": 900, "prompt_cache_hit_tokens": 640}, 640),  # DeepSeek
        ({"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 512}}, 512),  # OpenAI
        ({"prompt_tokens": 900}, None),
    ],
)
def test_the_cached_prompt_tokens_are_reported(usage: dict[str, Any], cached: int | None) -> None:
    from ai_tutor.llm.providers.openai_compat.chat import _usage

    assert _usage(usage).cached_prompt_tokens == cached


async def test_a_content_filter_finish_is_a_final_refusal() -> None:
    model = model_with(answering(word("Inertia"), word("", "content_filter"), USAGE, "[DONE]"))

    with pytest.raises(ContentRefused):
        await collect(model)


async def test_a_content_filter_with_no_words_is_a_refusal_too() -> None:
    with pytest.raises(ContentRefused):
        await collect(model_with(answering(word("", "content_filter"), "[DONE]")))


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (422, {"error": {"code": "content_refused", "message": "refused"}}),  # our gateway
        (400, {"error": {"message": "Content Exists Risk"}}),  # DeepSeek, called directly
    ],
)
async def test_a_refused_question_is_a_refusal(status: int, body: dict[str, Any]) -> None:
    with pytest.raises(ContentRefused):
        await collect(model_with(lambda _: httpx.Response(status, json=body)))


async def test_insufficient_resources_is_still_an_ordinary_finish() -> None:
    model = model_with(answering(word("Inertia", "insufficient_system_resource"), "[DONE]"))

    events = await collect(model)

    assert isinstance(events[-1], Completed) and events[-1].finish_reason == "stop"
