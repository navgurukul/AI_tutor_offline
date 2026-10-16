"""Speech component contracts. Engine-specific objects stay in providers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class TranscriptUpdate:
    text: str
    final: bool = False
    reason: str | None = None
    speech_started: bool = False
    speech_ended: bool = False
    end_reason: str | None = None
    sherpa_endpoint: bool = False
    decode_ms: int | None = None
    samples_processed: int = 0
    decoder_updates: int = 0
    finish_padding_samples: int = 0
    endpoint_detected_at: float | None = None
    vad_speaking: bool | None = None
    speech_seen: bool = False
    samples_since_text_change: int | None = None
    sherpa_endpoint_rule: str | None = None
    raw_text: str | None = None


class RecognitionStream(Protocol):
    def accept_audio(self, samples: memoryview) -> TranscriptUpdate | None: ...

    def finish(self, reason: str = "stop") -> TranscriptUpdate: ...

    def close(self) -> None: ...


class SpeechToText(Protocol):
    """Streaming PCM16LE mono audio to transcript updates."""

    blocking: bool
    provider_id: str
    model_id: str
    max_utterance_s: int
    # True when transcripts already have natural casing, so no case restorer runs after them.
    cased_output: bool

    def create_stream(self) -> RecognitionStream: ...

    def health(self) -> tuple[bool, str | None]: ...

    def close(self) -> None: ...
