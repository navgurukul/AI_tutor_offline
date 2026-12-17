"""Live provisional output, independently of the verified answer."""

import asyncio
import threading
from collections.abc import AsyncGenerator
from dataclasses import replace

import pytest

from ai_tutor.common.errors import ModelTimeout
from ai_tutor.guardrails.output import OutputFilter
from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    AnswerProvisional,
    AnswerRetract,
    AnswerWithdrawn,
)
from ai_tutor.tutor.tests.test_turns import Tutor


class ChunkedChat(FakeChatModel):
    def __init__(self, chunks: list[str]) -> None:
        super().__init__("".join(chunks))
        self.chunks = chunks

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        for chunk in self.chunks:
            await asyncio.sleep(0)
            yield TextDelta(chunk)
        yield Completed(UsageReport(0, len(self.chunks), None, None, None), "stop")


async def run_chunks(chunks: list[str]) -> list[object]:
    tutor = Tutor(chat=ChunkedChat(chunks))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    return [event async for event in tutor.service.run(turn)]


async def test_live_cumulative_events_follow_complete_chunks() -> None:
    chunks = ["Current ", "flows ", "through ", "an ", "electrical ", "conductor ",
              "because ", "the ", "charges ", "move ", "together."]
    events = await run_chunks(chunks)
    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews[:4] == ["Current ", "Current flows ", "Current flows through ",
                            "Current flows through an "]
    assert len(previews) >= 9
    assert "".join(event.text for event in events if isinstance(event, AnswerDelta)) == "".join(chunks)
    assert isinstance(events[-1], AnswerFinished)


@pytest.mark.parametrize("delimiter", [".", ",", ";"])
async def test_preview_stops_at_first_delimiter(delimiter: str) -> None:
    prefix = "A sufficiently long explanation describes how moving objects continue"
    events = await run_chunks([prefix + delimiter + " ", "Later words are not previewed."])
    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews and previews[-1] == prefix + delimiter + " "


async def test_preview_stops_at_twenty_words() -> None:
    chunks = [f"word{i} " for i in range(25)]
    events = await run_chunks(chunks)
    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews[-1] == "".join(chunks[:20])
    assert len(previews) == 20


async def test_partial_words_are_not_sent() -> None:
    chunks = ["This answer explains the topic for learners and ", "elec", "trical ", "motion."]
    events = await run_chunks(chunks)
    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert not any(text.endswith("elec") for text in previews)
    assert any("electrical " in text for text in previews)


@pytest.mark.parametrize("word", ["3.5", "e.g."])
async def test_delimiter_inside_word_stops_before_the_word(word: str) -> None:
    prefix = "A sufficiently long explanation describes how moving objects continue "
    events = await run_chunks([prefix, word + " ", "more text."])
    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews[-1] == prefix


async def test_preview_continues_while_verification_is_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    original = OutputFilter.feed

    def blocked(self: OutputFilter, text: str) -> str:
        started.set()
        if not release.wait(5):
            raise TimeoutError("verification was not released")
        return original(self, text)

    monkeypatch.setattr(OutputFilter, "feed", blocked)
    tutor = Tutor(chat=ChunkedChat(["A lengthy answer explains the topic in detail ",
                                    "while ", "verification ", "waits."]))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    stream = tutor.service.run(turn)
    previews: list[str] = []
    try:
        async def wait_for_while() -> None:
            async for event in stream:
                if isinstance(event, AnswerProvisional):
                    previews.append(event.text)
                    if event.text.endswith("while "):
                        return
            pytest.fail("The preview ended before the next word arrived")

        await asyncio.wait_for(wait_for_while(), 2)
        assert await asyncio.to_thread(started.wait, 1)
        assert not release.is_set()
        assert len(previews) >= 2
        assert previews[-1].endswith("while ")
        assert all(not any(marker in text for marker in (
            "<<<", "SUPPORT", "practice_question", "Practice question",
            "Great question", "A real case:",
        )) for text in previews)
    finally:
        release.set()
        await stream.aclose()
    assert turn.past.answer is None


async def test_cancel_does_not_wait_for_a_blocked_verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    original = OutputFilter.feed

    def blocked(self: OutputFilter, text: str) -> str:
        started.set()
        if not release.wait(5):
            raise TimeoutError("verification was not released")
        return original(self, text)

    monkeypatch.setattr(OutputFilter, "feed", blocked)
    tutor = Tutor(chat=ChunkedChat(["A lengthy answer explains the topic in detail ", "and continues."]))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    stream = tutor.service.run(turn)
    try:
        async for event in stream:
            if isinstance(event, AnswerProvisional):
                break
        assert await asyncio.to_thread(started.wait, 1)
        await asyncio.wait_for(stream.aclose(), 1)
        assert turn.past.status == "cancelled"
        assert turn.past.answer is None
    finally:
        release.set()
        await stream.aclose()


async def test_dropped_first_sentence_retracts_and_keeps_later_verified_text() -> None:
    reply = ("Please remember these details carefully before adding 98765 43210 for help. "
             "Inertia resists change.")
    events = await run_chunks([reply[:55], reply[55:]])
    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert [event.reason for event in events if isinstance(event, AnswerRetract)] == ["dropped"]
    assert "".join(event.text for event in events if isinstance(event, AnswerDelta)) == (
        "Inertia resists change."
    )


async def test_withdrawal_replaces_unchecked_preview() -> None:
    events = await run_chunks(["The topic is vagina and the explanation continues for a long time."])
    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert any(isinstance(event, AnswerWithdrawn) for event in events)


async def test_opener_is_removed_before_preview_and_verified_text() -> None:
    events = await run_chunks(["Great question! Inertia keeps objects moving until a force changes motion."])
    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert all(not event.text.startswith("Great question") for event in events
               if isinstance(event, AnswerProvisional))
    assert "".join(event.text for event in events if isinstance(event, AnswerDelta)).startswith("Inertia")


async def test_error_keeps_checked_partial_answer() -> None:
    reply = "Inertia is the tendency of an object to keep doing what it is already doing until a force acts."
    tutor = Tutor(chat=FakeChatModel(reply, fail_after_words=12))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events: list[object] = []
    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            events.append(event)
    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert not [event for event in events if isinstance(event, AnswerRetract)]
    checked = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert checked and reply.startswith(checked)
    assert turn.past.answer == checked


async def test_removed_entire_practice_answer_is_not_previewed() -> None:
    events = await run_chunks(["Practice question: Why do moving objects continue to move?"])
    assert not any(isinstance(event, AnswerProvisional) for event in events)
    assert not any(isinstance(event, AnswerRetract) for event in events)


async def test_stream_without_completion_retracts_preview() -> None:
    class CutShort(ChunkedChat):
        async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
            yield TextDelta("Inertia keeps moving objects moving until a force changes their motion")

    tutor = Tutor(chat=CutShort([]))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events: list[object] = []
    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            events.append(event)
    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert [event.reason for event in events if isinstance(event, AnswerRetract)] == ["error"]
    assert turn.past.answer is None


async def test_zero_disables_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai_tutor.tutor.turns.EARLY_RELEASE_WORDS", 0)
    chunks = ["An answer that has enough words to reach the original preview threshold."]
    events = await run_chunks(chunks)
    tutor = Tutor(chat=ChunkedChat(chunks))
    turn = await tutor.start("What is inertia?")
    old_events = [event async for event in tutor.service.run(turn)]
    assert not any(isinstance(event, AnswerProvisional | AnswerRetract) for event in events)
    assert [event.text for event in events if isinstance(event, AnswerDelta)] == [
        event.text for event in old_events if isinstance(event, AnswerDelta)
    ]
