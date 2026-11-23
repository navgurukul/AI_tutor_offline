"""The hybrid model on two fake models: when the online one answers, and when the local one does."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace

import pytest

from ai_tutor.common.errors import ContentRefused, ModelTimeout, ModelUnavailable
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.providers import ProviderContext
from ai_tutor.llm import ChatEvent, ChatMessage, ChatRequest, Completed, TextDelta
from ai_tutor.llm.providers.hybrid import HybridChatModel, HybridSettings, create_chat_model
from ai_tutor.llm.testing import FakeChatModel

REQUEST = ChatRequest([ChatMessage("user", "What is inertia?")], temperature=0.3, max_tokens=400)
ONLINE_REPLY = "Inertia is resistance to a change in motion."
LOCAL_REPLY = "Inertia keeps things as they are."


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def online(**fake: object) -> FakeChatModel:
    model = FakeChatModel(ONLINE_REPLY, **fake)  # type: ignore[arg-type]
    model.id = "openai_compat:deepseek-flash"
    return model


def local(**fake: object) -> FakeChatModel:
    model = FakeChatModel(LOCAL_REPLY, **fake)  # type: ignore[arg-type]
    model.id = "ollama:qwen3.5:2b-q4_K_M"
    return model


def hybrid(
    primary: FakeChatModel,
    fallback: FakeChatModel,
    clock: Clock | None = None,
    first_token_timeout_s: float = 1.0,
) -> HybridChatModel:
    settings = HybridSettings(first_token_timeout_s=first_token_timeout_s, cooldown_s=60.0)
    return HybridChatModel(primary, fallback, settings, clock=clock or Clock())


async def answer(model: HybridChatModel) -> tuple[str, str | None]:
    events: list[ChatEvent] = [event async for event in model.stream(REQUEST)]
    text = "".join(event.text for event in events if isinstance(event, TextDelta))
    completed = events[-1]
    assert isinstance(completed, Completed)
    return text, completed.model


async def test_online_the_online_model_answers() -> None:
    primary, fallback = online(), local()

    assert await answer(hybrid(primary, fallback)) == (ONLINE_REPLY, primary.id)
    assert fallback.requests == []


async def test_offline_the_local_model_answers_the_same_question() -> None:
    primary, fallback = online(fail_after_words=0), local()

    assert await answer(hybrid(primary, fallback)) == (LOCAL_REPLY, fallback.id)
    assert fallback.requests == [REQUEST]


async def test_an_online_model_slow_to_start_gives_way_to_the_local_one() -> None:
    primary, fallback = online(delay_s=1.0), local()
    model = hybrid(primary, fallback, first_token_timeout_s=0.05)

    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    assert primary.streams_closed == 1


async def test_after_a_failure_the_online_model_is_skipped_until_the_cooldown_ends() -> None:
    clock = Clock()
    primary, fallback = online(fail_after_words=0), local()
    model = hybrid(primary, fallback, clock)
    await answer(model)

    clock.now = 59.0
    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    assert len(primary.requests) == 1  # not tried again

    primary.fail_after_words = None  # back online
    clock.now = 61.0
    assert await answer(model) == (ONLINE_REPLY, primary.id)


async def test_an_online_answer_with_no_words_gives_way_to_the_local_one() -> None:
    # DeepSeek's content filter, or DeepSeek too busy: finished, with nothing to read.
    clock = Clock()
    primary, fallback = online(), local()
    primary.reply = ""
    model = hybrid(primary, fallback, clock)

    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    assert fallback.requests == [REQUEST]
    assert primary.streams_closed == 1

    clock.now = 30.0
    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    assert len(primary.requests) == 1  # in its cooldown, like any other failure


async def test_an_online_model_with_no_token_is_skipped_without_trying() -> None:
    primary, fallback = online(available=False), local()

    assert await answer(hybrid(primary, fallback)) == (LOCAL_REPLY, fallback.id)
    assert primary.requests == []


async def test_a_failure_after_the_first_word_ends_the_answer_and_starts_the_cooldown() -> None:
    clock = Clock()
    primary, fallback = online(fail_after_words=2), local()
    model = hybrid(primary, fallback, clock)

    words: list[str] = []
    with pytest.raises(ModelTimeout):
        async for event in model.stream(REQUEST):
            if isinstance(event, TextDelta):
                words.append(event.text)

    assert "".join(words) == "Inertia is"
    assert fallback.requests == []
    assert await answer(model) == (LOCAL_REPLY, fallback.id)


async def test_stopping_an_online_answer_closes_its_stream() -> None:
    primary = online(delay_s=0.01)
    model = hybrid(primary, local())

    async with aclosing(model.stream(REQUEST)) as stream:
        async for _ in stream:
            break

    assert primary.streams_closed == 1


async def test_it_is_ready_while_either_model_is() -> None:
    assert (await hybrid(online(), local()).health()).status == "ready"
    assert (await hybrid(online(available=False), local()).health()).status == "ready"
    assert (await hybrid(online(), local(available=False)).health()).status == "ready"
    both_down = hybrid(online(available=False), local(available=False))
    assert (await both_down.health()).status == "unavailable"


async def test_warming_loads_the_local_model() -> None:
    with pytest.raises(ModelUnavailable):
        await hybrid(online(), local(available=False)).warm()
    await hybrid(online(available=False), local()).warm()


def test_the_factory_builds_both_models_from_their_sections() -> None:
    settings = {
        "provider": "hybrid",
        "first_token_timeout_s": 3.0,
        "primary": {"provider": "fake", "reply": ONLINE_REPLY},
        "fallback": {"provider": "fake", "reply": LOCAL_REPLY},
    }

    model = create_chat_model(settings, ProviderContext("chat_model"))

    assert model.id == "hybrid:fake:scripted|fake:scripted"


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"primary": {"provider": "fake", "reply": "x"}}, "chat_model.fallback"),
        (
            {
                "primary": {"provider": "hybrid"},
                "fallback": {"provider": "fake", "reply": "x"},
            },
            "chat_model.primary.provider",
        ),
        (
            {
                "primary": {"provider": "fake", "reply": "x"},
                "fallback": {"provider": "fake", "reply": "x"},
                "cooldown": 5,
            },
            "chat_model.cooldown",
        ),
        (
            {
                "primary": {"provider": "fake", "reply": "x", "nope": 1},
                "fallback": {"provider": "fake", "reply": "x"},
            },
            "chat_model.primary.nope",
        ),
    ],
)
def test_the_factory_names_the_setting_at_fault(settings: dict[str, object], message: str) -> None:
    with pytest.raises(ProfileError, match=message):
        create_chat_model({"provider": "hybrid", **settings}, ProviderContext("chat_model"))


ONLINE_REQUEST = ChatRequest(
    [ChatMessage("system", "A longer prompt for the online model."),
     ChatMessage("user", "What is inertia?")],
    temperature=0.5,
    max_tokens=600,
)


async def test_the_online_model_reads_its_own_prompt_and_the_answer_says_so() -> None:
    primary, fallback = online(), local()
    request = replace(REQUEST, online=ONLINE_REQUEST)

    events = [event async for event in hybrid(primary, fallback).stream(request)]

    assert primary.requests == [ONLINE_REQUEST]
    completed = events[-1]
    assert isinstance(completed, Completed) and completed.online


async def test_offline_the_local_model_reads_the_local_prompt() -> None:
    primary, fallback = online(fail_after_words=0), local()
    request = replace(REQUEST, online=ONLINE_REQUEST)

    events = [event async for event in hybrid(primary, fallback).stream(request)]

    assert primary.requests == [ONLINE_REQUEST]
    assert fallback.requests == [REQUEST]  # without the online prompt
    completed = events[-1]
    assert isinstance(completed, Completed) and not completed.online


class Refusing(FakeChatModel):
    """An online model whose every answer is refused before its first word, saying when to
    ask again, as the gateway's 413 and 429 replies do."""

    def __init__(self, retry_after_s: float | None) -> None:
        super().__init__(ONLINE_REPLY)
        self.id = "openai_compat:deepseek-flash"
        self.retry_after_s = retry_after_s

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        self.requests.append(request)
        error = ModelUnavailable("refused")
        error.retry_after_s = self.retry_after_s
        raise error
        yield  # an async generator, like every model's stream


async def test_a_question_too_long_for_the_online_model_does_not_pause_it() -> None:
    primary, fallback = Refusing(retry_after_s=0.0), local()
    model = hybrid(primary, fallback)

    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    await answer(model)
    assert len(primary.requests) == 2  # the next question tried it again at once


async def test_a_failure_that_says_when_to_ask_again_pauses_that_long() -> None:
    clock = Clock()
    primary, fallback = Refusing(retry_after_s=3600.0), local()  # a used-up daily limit
    model = hybrid(primary, fallback, clock)
    await answer(model)

    clock.now = 61.0  # past cooldown_s, short of the hour
    await answer(model)
    assert len(primary.requests) == 1

    clock.now = 3601.0
    await answer(model)
    assert len(primary.requests) == 2


class Stalling(FakeChatModel):
    """Two words, then nothing: a connection that stays open with no more of the answer."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        self.requests.append(request)
        try:
            yield TextDelta("Inertia")
            yield TextDelta(" is")
            await asyncio.sleep(60)
        finally:
            self.streams_closed += 1


async def test_an_online_answer_that_stalls_between_words_ends_with_a_timeout() -> None:
    clock = Clock()
    primary, fallback = Stalling(ONLINE_REPLY), local()
    settings = HybridSettings(first_token_timeout_s=1.0, cooldown_s=60.0, word_timeout_s=0.05)
    model = HybridChatModel(primary, fallback, settings, clock=clock)

    words: list[str] = []
    with pytest.raises(ModelTimeout):
        async for event in model.stream(REQUEST):
            if isinstance(event, TextDelta):
                words.append(event.text)

    assert "".join(words) == "Inertia is"
    assert primary.streams_closed == 1
    assert await answer(model) == (LOCAL_REPLY, fallback.id)  # in its cooldown


async def test_switched_off_the_local_model_answers_and_the_online_one_is_never_asked() -> None:
    primary, fallback = online(), local()
    model = hybrid(primary, fallback)

    model.set_online_enabled(False)

    assert await answer(model) == (LOCAL_REPLY, fallback.id)
    assert primary.requests == []
    assert not await model.online_ready()
    assert model.online_enabled is False


async def test_switched_back_on_the_online_model_answers_at_once_despite_an_earlier_pause() -> None:
    clock = Clock()
    primary, fallback = online(fail_after_words=0), local()
    model = hybrid(primary, fallback, clock)
    await answer(model)  # fails online: paused for the cooldown
    primary.fail_after_words = None

    model.set_online_enabled(False)
    model.set_online_enabled(True)

    assert await model.online_ready()
    assert await answer(model) == (ONLINE_REPLY, primary.id)


async def test_a_refusal_before_the_first_word_is_final_and_the_local_model_is_not_asked() -> None:
    clock = Clock()
    primary, fallback = online(refuse_after_words=0), local()
    model = hybrid(primary, fallback, clock)

    with pytest.raises(ContentRefused):
        await answer(model)

    assert fallback.requests == []
    # The online model did its job: the next question still goes to it.
    primary.refuse_after_words = None
    assert await answer(model) == (ONLINE_REPLY, primary.id)


async def test_a_refusal_mid_answer_is_passed_on_and_does_not_pause_the_online_model() -> None:
    primary, fallback = online(refuse_after_words=2), local()
    model = hybrid(primary, fallback)

    with pytest.raises(ContentRefused):
        await answer(model)

    assert fallback.requests == []
    primary.refuse_after_words = None
    assert await answer(model) == (ONLINE_REPLY, primary.id)
