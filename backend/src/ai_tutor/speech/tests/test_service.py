import asyncio

import pytest

from ai_tutor.speech.ports import TranscriptUpdate
from ai_tutor.speech.service import SpeechService, SpeechStreamBusy


class FakeStream:
    def __init__(self) -> None:
        self.closed = False

    def accept_audio(self, samples: memoryview) -> None:
        del samples

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        return TranscriptUpdate(text="", final=True, reason=reason)

    def close(self) -> None:
        self.closed = True


class FakeSpeechToText:
    blocking = True
    model_id = "fake"
    max_utterance_s = 30

    def __init__(self) -> None:
        self.stream = FakeStream()

    def create_stream(self) -> FakeStream:
        return self.stream

    def health(self) -> tuple[bool, str | None]:
        return True, None

    def close(self) -> None:
        return None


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
