"""Validation and event formatting shared by the speech WebSocket and tests."""

from __future__ import annotations

from typing import Any

SAMPLE_RATE = 16000
MAX_FRAME_BYTES = 64 * 1024
MIN_FRAME_BYTES = 320 * 2  # 20 ms at 16 kHz, mono PCM16
MAX_PROTOCOL_FRAME_BYTES = 1600 * 2  # 100 ms at 16 kHz, mono PCM16


def validate_start(message: Any) -> tuple[str, str] | None:
    if not isinstance(message, dict) or message.get("type") != "start":
        return "STT_BAD_START", "Expected a start message."
    if message.get("sample_rate") != SAMPLE_RATE:
        return "STT_BAD_START", "Expected start with sample_rate 16000."
    language = message.get("language", "en")
    if not isinstance(language, str) or language not in {"en", "en-IN"}:
        return "STT_LANGUAGE_UNAVAILABLE", "Only Indian English is enabled in this release."
    return None


def validate_pcm_frame(frame: bytes | None) -> str | None:
    if frame is None:
        return "Expected a binary PCM frame."
    if (
        len(frame) < MIN_FRAME_BYTES
        or len(frame) > MAX_PROTOCOL_FRAME_BYTES
        or len(frame) > MAX_FRAME_BYTES
        or len(frame) % 2
    ):
        return "Frames must contain 20-100 ms of mono PCM16LE audio."
    return None


def transcript_event(
    *,
    text: str,
    final: bool,
    reason: str | None = None,
    duration_ms: int | None = None,
    decode_ms: int | None = None,
) -> dict[str, Any]:
    if not final:
        return {"type": "partial", "text": text}
    return {
        "type": "final",
        "text": text,
        "reason": reason or "silence",
        "duration_ms": duration_ms,
        "decode_ms": decode_ms,
    }
