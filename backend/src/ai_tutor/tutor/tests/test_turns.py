"""TurnService against the fakes: the turn's events, follow-ups, the gate and stopping."""

import asyncio
from collections.abc import AsyncGenerator

import pytest

from ai_tutor.common.errors import ModelTimeout, ModelUnavailable, SessionNotFound, TurnInProgress
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm import ChatEvent, ChatRequest, Completed
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.rag import Passage
from ai_tutor.rag.testing import FakeKnowledgeBase
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    SessionService,
    SourcesFound,
    TurnEvent,
    TurnPolicy,
    TurnService,
    TurnStarted,
)

REPLY = "Inertia is the tendency of an object to keep doing what it is already doing."
INERTIA = Passage(
    chunk_id="cbse-2026-g9-science:116",
    text=(
        "The first law of motion is stated as: An object remains in a state of rest or of "
        "uniform motion in a straight line unless compelled to change that state by an applied "
        "force. In other words, all objects resist a change in their state of motion. In a "
        "qualitative way, the tendency of undisturbed objects to stay at rest or to keep moving "
        "with the same velocity is called inertia. This is why, the first law of motion is also "
        "known as the law of inertia. Clearly, heavier or more massive objects offer larger "
        "inertia. Quantitatively, the inertia of an object is measured by its mass. We may thus "
        "relate inertia and mass as follows: Inertia is the natural tendency of an object to "
        "resist a change in its state of motion or of rest. The mass of an object is a measure "
        "of its inertia."
    ),
    book_id="cbse-2026-g9-science",
    title="Science, Class 9",
    grade=9,
    subject="science",
    chapter="Force and Laws of Motion",
    heading="First Law of Motion",
    page_start=116,
    page_end=116,
    library="curated",
    distance=0.5,
)


class Tutor:
    """A TurnService on the fakes, with one session open."""

    def __init__(
        self,
        chat: FakeChatModel | None = None,
        passages: tuple[Passage, ...] = (INERTIA,),
        policy: TurnPolicy | None = None,
    ) -> None:
        self.chat = chat or FakeChatModel(REPLY)
        self.knowledge = FakeKnowledgeBase(passages)
        self.sessions = SessionService()
        self.service = TurnService(self.chat, self.knowledge, self.sessions, policy or TurnPolicy())
        self.session = self.sessions.create(9, "science")

    async def ask(self, question: str) -> list[TurnEvent]:
        turn = await self.service.start(self.session.session_id, question)
        return [event async for event in self.service.run(turn)]

    def sent(self, index: int = -1) -> tuple[str, str]:
        """The system and user message of a request the model received."""
        system, user = self.chat.requests[index].messages
        return system.content, user.content


async def test_a_turn_streams_started_then_sources_then_words_then_finished() -> None:
    events = await Tutor().ask("What is inertia?")

    started, found, *words, finished = events
    assert isinstance(started, TurnStarted)
    assert started.model == "fake:scripted"
    assert isinstance(found, SourcesFound)
    assert [p.chunk_id for p in found.sources] == [INERTIA.chunk_id]
    assert all(isinstance(word, AnswerDelta) for word in words)
    assert isinstance(finished, AnswerFinished)
    assert "".join(word.text for word in words if isinstance(word, AnswerDelta)) == REPLY
    assert finished.answer == REPLY
    assert finished.finish_reason == "stop"
    assert finished.timings.ttft_ms is not None
    assert finished.timings.total_ms >= finished.timings.ttft_ms


async def test_the_model_reads_the_excerpts_and_the_question() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    system, user = tutor.sent()
    assert system.startswith("Patient tutor for a Class 9 student. Subject: Science.")
    assert "[1] Science, Class 9 - First Law of Motion - p. 116" in system
    assert user == "What is inertia?"
    request = tutor.chat.requests[0]
    assert (request.temperature, request.max_tokens) == (0.3, 400)


async def test_every_question_is_searched_and_asked_on_its_own() -> None:
    """Nothing from the last turn is carried: not its question, and never its answer."""
    tutor = Tutor()
    await tutor.ask("What is inertia?")

    await tutor.ask("How is it related to mass?")

    assert tutor.knowledge.queries[-1].text == "How is it related to mass?"
    system, user = tutor.sent()
    assert user == "How is it related to mass?"
    assert REPLY not in system + user


async def test_a_passage_sent_last_turn_is_sent_again_word_for_word() -> None:
    """So the next prompt starts like the last one and the engine reuses its cache."""
    tutor = Tutor()
    first = (await tutor.ask("What is inertia?"))[1]

    second = (await tutor.ask("How is it related to mass?"))[1]

    assert isinstance(first, SourcesFound) and isinstance(second, SourcesFound)
    assert len(first.sources[0].text) <= 600  # shortened, so it could have been cut differently
    assert second.sources[0].text == first.sources[0].text


async def test_a_question_with_no_passages_reaches_the_model_without_excerpts() -> None:
    tutor = Tutor(passages=())

    found = (await tutor.ask("Explain photosynthesis"))[1]

    assert isinstance(found, SourcesFound)
    assert (found.sources, found.context_chars) == ((), 0)
    assert "textbook excerpts" not in tutor.sent()[0]


async def test_only_one_turn_runs_at_a_time() -> None:
    tutor = Tutor()
    turn = await tutor.service.start(tutor.session.session_id, "What is inertia?")
    events = tutor.service.run(turn)
    await anext(events)  # running now

    with pytest.raises(TurnInProgress):
        await tutor.service.start(tutor.session.session_id, "What is mass?")

    await events.aclose()
    assert len(await tutor.ask("What is mass?")) > 2


class SlowToCheck(FakeChatModel):
    async def health(self) -> ComponentHealth:
        await asyncio.sleep(0)  # lets a second start() run while this one checks
        return await super().health()


async def test_two_questions_sent_at_once_are_not_both_accepted() -> None:
    """The second is refused as a plain error, before its answer would have streamed."""
    tutor = Tutor(chat=SlowToCheck(REPLY))

    accepted, refused = await asyncio.gather(
        tutor.service.start(tutor.session.session_id, "What is inertia?"),
        tutor.service.start(tutor.session.session_id, "What does the ozone layer do?"),
        return_exceptions=True,
    )

    assert isinstance(refused, TurnInProgress)
    assert not isinstance(accepted, BaseException)
    assert tutor.session.turn_count == 1
    assert isinstance([event async for event in tutor.service.run(accepted)][-1], AnswerFinished)


async def test_a_turn_that_never_starts_streaming_frees_the_tutor_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ai_tutor.tutor.turns._START_WITHIN_S", 0.0)
    tutor = Tutor()
    abandoned = await tutor.service.start(tutor.session.session_id, "What is inertia?")

    turn = await tutor.service.start(tutor.session.session_id, "What is mass?")

    with pytest.raises(TurnInProgress):
        await anext(tutor.service.run(abandoned))
    assert isinstance([event async for event in tutor.service.run(turn)][-1], AnswerFinished)


async def test_stopping_an_answer_closes_the_model_stream_and_frees_the_tutor() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, delay_s=0.01))
    turn = await tutor.service.start(tutor.session.session_id, "What is inertia?")
    events = tutor.service.run(turn)
    async for event in events:
        if isinstance(event, AnswerDelta):
            break

    await events.aclose()

    assert (tutor.chat.streams_opened, tutor.chat.streams_closed) == (1, 1)
    assert isinstance((await tutor.ask("What is inertia?"))[-1], AnswerFinished)


async def test_a_model_that_is_down_is_refused_before_anything_streams() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, available=False))

    with pytest.raises(ModelUnavailable):
        await tutor.service.start(tutor.session.session_id, "What is inertia?")
    assert tutor.session.turn_count == 0

    tutor.chat.available = True
    await tutor.service.start(tutor.session.session_id, "What is inertia?")  # not left busy


async def test_a_failure_mid_answer_raises_after_the_words_so_far() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, fail_after_words=2))
    turn = await tutor.service.start(tutor.session.session_id, "What is inertia?")
    words = []

    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            if isinstance(event, AnswerDelta):
                words.append(event.text)

    assert words == ["Inertia", " is"]
    await tutor.service.start(tutor.session.session_id, "Why?")  # the gate is free again


class EndsEarly(FakeChatModel):
    """An engine that closes the stream without saying it has finished."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        async for event in super().stream(request):
            if not isinstance(event, Completed):
                yield event


async def test_an_answer_the_engine_cut_short_is_a_timeout() -> None:
    with pytest.raises(ModelTimeout):
        await Tutor(chat=EndsEarly(REPLY)).ask("What is inertia?")


async def test_an_unknown_session_is_refused() -> None:
    with pytest.raises(SessionNotFound):
        await Tutor().service.start("0" * 32, "What is inertia?")
