"""Provider-independent TTS orchestration and incremental text chunking."""

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

from ai_tutor.speech.ports import AudioClip, SpeechUnavailable, TextToSpeech, Voice


@dataclass(frozen=True)
class SynthesisResult:
    audio: AudioClip
    started_at: float
    completed_at: float
    duration_ms: float


class SpeechService:
    """Validates TTS input and delegates synthesis without exposing the provider."""

    def __init__(self, provider: TextToSpeech) -> None:
        self._provider = provider

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> SynthesisResult:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        normalized = " ".join(text.split())
        if not normalized:
            raise ValueError("text must not be empty")
        if voice_id is not None and (not isinstance(voice_id, str) or not voice_id.strip()):
            raise ValueError("voice_id must be a non-empty string when provided")
        if not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2.0:
            raise ValueError("speed must be between 0.5 and 2.0")

        started_at = time.monotonic()
        try:
            audio = self._provider.synthesize(normalized, voice_id=voice_id, speed=float(speed))
        except SpeechUnavailable:
            raise
        except Exception as exc:
            raise SpeechUnavailable("speech synthesis failed") from exc
        completed_at = time.monotonic()
        return SynthesisResult(
            audio=audio,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=max(0.0, (completed_at - started_at) * 1000),
        )

    def list_voices(self) -> tuple[Voice, ...]:
        try:
            return self._provider.list_voices()
        except SpeechUnavailable:
            raise
        except Exception as exc:
            raise SpeechUnavailable("voice listing failed") from exc


class TextChunker:
    """Accumulates text fragments and emits complete, reasonably sized speech chunks."""

    MIN_CHUNK_CHARS = 16
    MAX_CHUNK_CHARS = 180

    def __init__(self, *, min_chunk_chars: int = MIN_CHUNK_CHARS,
                 max_chunk_chars: int = MAX_CHUNK_CHARS) -> None:
        if min_chunk_chars < 1 or max_chunk_chars < min_chunk_chars:
            raise ValueError("chunk limits must satisfy 1 <= min_chunk_chars <= max_chunk_chars")
        self.min_chunk_chars = min_chunk_chars
        self.max_chunk_chars = max_chunk_chars
        self._pending = ""

    def feed(self, fragment: str) -> list[str]:
        """Add a text fragment and return chunks ready for synthesis."""
        if not isinstance(fragment, str):
            raise TypeError("fragment must be a string")
        self._pending = _normalize_whitespace(self._pending + fragment)
        return self._drain(final=False)

    def flush(self) -> list[str]:
        """Return any remaining text when the source stream ends."""
        return self._drain(final=True)

    def consume(self, fragments: Iterable[str]) -> list[str]:
        """Consume a finite text stream and include its final partial chunk."""
        chunks: list[str] = []
        for fragment in fragments:
            chunks.extend(self.feed(fragment))
        chunks.extend(self.flush())
        return chunks

    def _drain(self, *, final: bool) -> list[str]:
        chunks: list[str] = []
        while self._pending:
            boundary = _first_speakable_boundary(
                self._pending, self.min_chunk_chars, self.max_chunk_chars
            )
            if boundary is None:
                break
            chunks.append(self._pending[:boundary].strip())
            self._pending = _normalize_whitespace(self._pending[boundary:])
        if final and self._pending:
            chunks.append(self._pending.strip())
            self._pending = ""
        return [chunk for chunk in chunks if chunk]


def _normalize_whitespace(text: str) -> str:
    # Keep one separator between adjacent fragments without stripping a partial final word.
    return re.sub(r"\s+", " ", text)


def _first_speakable_boundary(text: str, minimum: int, maximum: int) -> int | None:
    # Sentence punctuation is preferred; a comma/semicolon/colon is a fallback for long text.
    for index, char in enumerate(text[:maximum]):
        end = index + 1
        if char in ".?!" and end >= minimum:
            if end == len(text) or text[end].isspace():
                return end
    if len(text) < maximum:
        return None
    eligible = [
        index + 1
        for index, char in enumerate(text[:maximum])
        if char in ",;:" and index + 1 >= minimum
    ]
    if eligible:
        return eligible[0]
    space = text.rfind(" ", 0, maximum + 1)
    return space if space >= minimum else None
