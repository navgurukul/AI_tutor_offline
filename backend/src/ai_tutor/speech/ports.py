"""Provider-independent types and ports for speech."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AudioClip:
    """Raw PCM audio returned by a speech provider."""

    data: bytes
    sample_rate: int
    channels: int = 1
    sample_width_bytes: int = 2


@dataclass(frozen=True)
class Voice:
    voice_id: str
    name: str
    language: str
    sample_rate: int
    default: bool = False


class SpeechUnavailable(RuntimeError):
    """Raised when the configured speech provider cannot synthesize speech."""


class TextToSpeech(Protocol):
    """Provider capability for synthesizing text and listing available voices."""

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> AudioClip: ...

    def list_voices(self) -> tuple[Voice, ...]: ...
