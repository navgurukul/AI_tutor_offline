import asyncio
import time

import pytest

from ai_tutor.speech import SpeechService, SpeechStreamBusy
from ai_tutor.speech.ports import TranscriptUpdate
from ai_tutor.speech.testing import FakeSpeechToText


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
