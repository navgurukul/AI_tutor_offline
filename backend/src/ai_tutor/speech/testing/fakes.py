"""Reusable fake TTS provider for service and application tests."""

import time

from ai_tutor.speech.ports import AudioClip, SpeechUnavailable, Voice


class FakeTextToSpeech:
    def __init__(
        self,
        *,
        audio: AudioClip | None = None,
        voices: tuple[Voice, ...] | None = None,
        failure: Exception | None = None,
        delay_s: float = 0,
    ) -> None:
        self.audio = audio or AudioClip(data=b"fake-audio", sample_rate=22050)
        self.voices = voices or (
            Voice("en-IN-test", "Test voice", "en-IN", 22050, default=True),
        )
        self.failure = failure
        self.delay_s = delay_s
        self.calls: list[tuple[str, str | None]] = []
        self.speeds: list[float] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> AudioClip:
        self.calls.append((text, voice_id))
        self.speeds.append(speed)
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.failure is not None:
            raise self.failure
        return self.audio

    def list_voices(self) -> tuple[Voice, ...]:
        if self.failure is not None:
            raise self.failure
        return self.voices


__all__ = ["FakeTextToSpeech", "SpeechUnavailable"]
