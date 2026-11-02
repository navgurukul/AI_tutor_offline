import asyncio
import time

import pytest

from ai_tutor.speech import SpeechService, SpeechStreamBusy
from ai_tutor.speech.ports import TranscriptUpdate
from ai_tutor.speech.testing import FakeSpeechToText


class TrackedModel(FakeSpeechToText):
    """A model that writes down when it is opened and freed, in one list shared with the other."""

    def __init__(self, model_id: str, events: list[str]) -> None:
        super().__init__()
        self.model_id = model_id
        self.events = events

    def create_stream(self):
        self.events.append(f"open {self.model_id}")
        return super().create_stream()

    def release(self) -> None:
        self.events.append(f"free {self.model_id}")


def test_speech_service_allows_one_active_stream() -> None:
    provider = FakeSpeechToText()
    service = SpeechService(provider)

    async def exercise_lifecycle() -> None:
        stream = await service.create_stream()
        with pytest.raises(SpeechStreamBusy):
            await service.create_stream()

        await service.close_stream(stream)
        assert provider.stream.closed
        assert await service.create_stream() is stream

    asyncio.run(exercise_lifecycle())
    service.close()


def test_async_shutdown_does_not_block_event_loop() -> None:
    provider = FakeSpeechToText()
    service = SpeechService(provider)
    original_close = provider.close
    close_finished = False

    def slow_close() -> None:
        nonlocal close_finished
        time.sleep(0.05)
        original_close()
        close_finished = True

    provider.close = slow_close

    async def exercise_shutdown() -> None:
        nonlocal close_finished
        ticks = 0

        async def ticker() -> None:
            nonlocal ticks
            while not close_finished:
                ticks += 1
                await asyncio.sleep(0.005)

        ticker_task = asyncio.create_task(ticker())
        await service.aclose()
        await ticker_task
        assert ticks > 1
        assert close_finished

    asyncio.run(exercise_shutdown())


def test_speech_service_forwards_transcript_without_modification() -> None:
    class TextStream:
        closed = False

        def accept_audio(self, samples: memoryview) -> TranscriptUpdate:
            del samples
            return TranscriptUpdate(text="WHAT IS CLOUD COMPUTING?")

        def finish(self, reason: str = "stop") -> TranscriptUpdate:
            return TranscriptUpdate(text="WHAT IS CLOUD COMPUTING?", final=True, reason=reason)

        def close(self) -> None:
            self.closed = True

    class TextProvider(FakeSpeechToText):
        def __init__(self) -> None:
            self.stream = TextStream()

    service = SpeechService(TextProvider())

    async def exercise() -> None:
        stream = await service.create_stream()
        update = await service.accept_audio(stream, memoryview(b"pcm"))
        assert update is not None
        assert update.text == "WHAT IS CLOUD COMPUTING?"

    try:
        asyncio.run(exercise())
    finally:
        service.close()


def test_each_language_gets_its_own_model() -> None:
    english = FakeSpeechToText()
    hindi = FakeSpeechToText()
    hindi.model_id = "hindi"
    service = SpeechService(english, hindi_stt=hindi)

    async def exercise() -> None:
        assert await service.create_stream("hi-IN") is hindi.stream
        await service.close_stream(hindi.stream)
        assert await service.create_stream("hi") is hindi.stream
        await service.close_stream(hindi.stream)
        assert await service.create_stream("en-IN") is english.stream
        await service.close_stream(english.stream)
        assert await service.create_stream() is english.stream

    try:
        asyncio.run(exercise())
        assert service.model_for("hi-IN") == "hindi"
        assert service.model_for("en-IN") == "fake"
    finally:
        service.close()


def test_a_dictation_frees_the_other_model_before_opening_its_own() -> None:
    events: list[str] = []
    english = TrackedModel("english", events)
    hindi = TrackedModel("hindi", events)
    service = SpeechService(english, hindi_stt=hindi)

    async def exercise() -> None:
        await service.close_stream(await service.create_stream("hi-IN"))
        await service.close_stream(await service.create_stream("en-IN"))

    try:
        asyncio.run(exercise())
    finally:
        service.close()

    assert events == ["free english", "open hindi", "free hindi", "open english"]


def test_without_a_hindi_model_hindi_is_not_spoken_and_english_stays_loaded() -> None:
    events: list[str] = []
    service = SpeechService(TrackedModel("english", events))

    async def exercise() -> None:
        with pytest.raises(ValueError, match="hi-IN"):
            await service.create_stream("hi-IN")
        # The refused start holds nothing: the next dictation goes ahead.
        await service.close_stream(await service.create_stream("en-IN"))

    try:
        assert service.speaks("en-IN")
        assert not service.speaks("hi-IN")
        assert not service.speaks("ta-IN")
        assert service.health("hi-IN")[0] is False
        asyncio.run(exercise())
    finally:
        service.close()

    assert events == ["open english"]


def test_health_answers_for_the_language_it_is_asked_about() -> None:
    class MissingModel(FakeSpeechToText):
        def health(self) -> tuple[bool, str | None]:
            return False, "files are missing"

    service = SpeechService(FakeSpeechToText(), hindi_stt=MissingModel())
    try:
        assert service.health() == (True, None)
        assert service.health("en-IN") == (True, None)
        assert service.health("hi-IN") == (False, "files are missing")
    finally:
        service.close()


def test_closing_the_service_closes_both_models() -> None:
    closed: list[str] = []

    class ClosingModel(FakeSpeechToText):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

        def close(self) -> None:
            closed.append(self.name)

    SpeechService(ClosingModel("english"), hindi_stt=ClosingModel("hindi")).close()

    assert closed == ["english", "hindi"]
