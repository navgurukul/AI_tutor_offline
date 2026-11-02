"""Provider-independent text-to-speech contracts and orchestration."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import emoji

from ai_tutor.speech.math_speech import normalize_latex_for_speech


@dataclass(frozen=True, slots=True)
class AudioClip:
    """Raw PCM audio returned by a synthesis provider."""

    data: bytes
    sample_rate: int
    channels: int = 1
    sample_width_bytes: int = 2


@dataclass(frozen=True, slots=True)
class Voice:
    voice_id: str
    name: str
    language: str
    sample_rate: int
    default: bool = False


class SpeechUnavailable(RuntimeError):
    """Raised when the configured TTS provider cannot synthesize speech."""


class TextToSpeech(Protocol):
    """Synthesis capability, separate from the Sherpa speech recognition contract."""

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> AudioClip: ...

    def list_voices(self) -> tuple[Voice, ...]: ...


@dataclass(frozen=True, slots=True)
class SynthesisResult:
    audio: AudioClip
    started_at: float
    completed_at: float
    duration_ms: float


class TtsService:
    """Validates TTS input and delegates to its provider."""

    def __init__(self, provider: TextToSpeech) -> None:
        self._provider = provider

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> SynthesisResult:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        normalized = normalize_speech_text(text)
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


def normalize_speech_text(text: str) -> str:
    """Remove Markdown and Unicode emoji from speech input, preserving readable text."""
    # Links keep their label, while code spans and fences keep the enclosed text.
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"```[^\n]*\n?", "", text)
    text = text.replace("```", "")
    text = re.sub(r"`([^`]*)`", r"\1", text)

    # Markdown block markers are syntax only. Preserve the words/numbers that follow.
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+", "", text)
    text = re.sub(r"(?<!\S)#{1,6}(?=\s|$)", "", text)
    # Paired emphasis/strike delimiters, then any orphaned Markdown markers.
    text = re.sub(r"(?<!\w)(\*\*|__|~~|\*|_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    text = text.replace("**", "").replace("~~", "")
    text = normalize_latex_for_speech(text)
    # Dollar signs used as math delimiters are omitted. Currency keeps its value and unit.
    text = re.sub(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)", r"\1 dollars", text)
    text = text.replace("$", "")
    text = _remove_emoji_sequences(text)
    return " ".join(text.split())


def _remove_emoji_sequences(text: str) -> str:
    """Remove Unicode emoji while preserving word boundaries and unrelated spacing."""
    # These have emoji presentation variants, but their bare forms are commonly
    # used as text symbols (copyright, registered mark, and trademark).
    text_symbols = {"©", "®", "™"}
    matches = [
        match
        for match in emoji.emoji_list(text)
        if match["emoji"] not in text_symbols
    ]
    if not matches:
        return text

    spans: list[tuple[int, int]] = []
    for match in matches:
        start = match["match_start"]
        end = match["match_end"]
        if spans and start == spans[-1][1]:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))

    pieces: list[str] = []
    cursor = 0
    punctuation = ",.;:!?"
    for start, end in spans:
        before = text[cursor:start]
        after = text[end:]
        next_char = after[:1]
        if next_char in punctuation:
            pieces.append(before.rstrip())
        else:
            pieces.append(before)
            if before and after and not before[-1].isspace() and not next_char.isspace():
                pieces.append(" ")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


class TextChunker:
    """Accumulates streamed text and emits complete, reasonably sized chunks."""

    MIN_CHUNK_CHARS = 16
    MAX_CHUNK_CHARS = 180

    def __init__(
        self, *, min_chunk_chars: int = MIN_CHUNK_CHARS, max_chunk_chars: int = MAX_CHUNK_CHARS
    ) -> None:
        if min_chunk_chars < 1 or max_chunk_chars < min_chunk_chars:
            raise ValueError("chunk limits must satisfy 1 <= min_chunk_chars <= max_chunk_chars")
        self.min_chunk_chars = min_chunk_chars
        self.max_chunk_chars = max_chunk_chars
        self._pending = ""

    def feed(self, fragment: str) -> list[str]:
        if not isinstance(fragment, str):
            raise TypeError("fragment must be a string")
        self._pending = re.sub(r"\s+", " ", self._pending + fragment)
        return self._drain(final=False)

    def flush(self) -> list[str]:
        return self._drain(final=True)

    def consume(self, fragments: Iterable[str]) -> list[str]:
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
            self._pending = re.sub(r"\s+", " ", self._pending[boundary:])
        if final and self._pending:
            chunks.append(self._pending.strip())
            self._pending = ""
        return [chunk for chunk in chunks if chunk]


def _first_speakable_boundary(text: str, minimum: int, maximum: int) -> int | None:
    for index, char in enumerate(text[:maximum]):
        end = index + 1
        if char in ".?!" and end >= minimum and (end == len(text) or text[end].isspace()):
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
