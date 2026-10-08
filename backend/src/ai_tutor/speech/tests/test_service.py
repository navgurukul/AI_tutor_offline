import asyncio

import pytest

from ai_tutor.speech import SpeechService, SpeechStreamBusy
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
