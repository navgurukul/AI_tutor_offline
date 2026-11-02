"""Small deterministic fakes for speech component tests."""

from ai_tutor.speech import TranscriptUpdate
from ai_tutor.speech.testing.tts_fakes import FakeTextToSpeech


class FakeRecognitionStream:
    def __init__(self) -> None:
        self.closed = False

    def accept_audio(self, samples: memoryview) -> TranscriptUpdate | None:
        del samples
        return None

    def finish(self, reason: str = "stop") -> TranscriptUpdate:
        return TranscriptUpdate(text="", final=True, reason=reason)

    def close(self) -> None:
        self.closed = True


class FakeSpeechToText:
    blocking = True
    provider_id = "fake"
    model_id = "fake"
    max_utterance_s = 30

    def __init__(self) -> None:
        self.stream = FakeRecognitionStream()

    def create_stream(self) -> FakeRecognitionStream:
        return self.stream

    def health(self) -> tuple[bool, str | None]:
        return True, None

    def release(self) -> None:
        return None

    def close(self) -> None:
        return None


__all__ = ["FakeRecognitionStream", "FakeSpeechToText", "FakeTextToSpeech"]
