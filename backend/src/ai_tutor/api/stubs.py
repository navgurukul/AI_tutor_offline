"""Hardcoded responses for the routes whose services do not exist yet.

Sessions and turns run on the tutor component. Only speech still comes from here: every call
into this module stands in for a call to SpeechService (02 §3). Delete this module when nothing
imports it.
"""

import io
import wave

from ai_tutor.api.schemas.speech import FinalReason, SttFinal, SttReady, Transcript, Voice

STT_MODEL = "whisper-base.en-int8"
STT_SAMPLE_RATE = 16000
TTS_SAMPLE_RATE = 22050

# The microphone stub ends the utterance after this much audio, as if the student went quiet.
UTTERANCE_MS = 3000
# Length of the silent TTS clip per character of text: about 15 characters a second.
SPEECH_MS_PER_CHAR = 65

QUESTION = "Why does a compass needle move near a wire carrying current?"

# Speech


def transcript() -> Transcript:
    return Transcript(text=QUESTION, duration_ms=3120, decode_ms=340, model=STT_MODEL)


def stt_ready() -> SttReady:
    return SttReady(model=STT_MODEL, sample_rate=STT_SAMPLE_RATE)


def stt_final(reason: FinalReason, audio_ms: int) -> SttFinal:
    # No audio means nothing was heard, which the UI shows as "I didn't catch that".
    text = QUESTION if audio_ms else ""
    return SttFinal(text=text, reason=reason, duration_ms=audio_ms, decode_ms=340)


def voices() -> list[Voice]:
    return [
        Voice(
            voice_id="en_IN-indian_accent_60",
            name="Indian English",
            language="en-IN",
            sample_rate=TTS_SAMPLE_RATE,
            default=True,
        )
    ]


def silent_wav(text: str) -> tuple[bytes, int]:
    """A silent WAV as long as `text` would take to say, and its duration in milliseconds."""
    duration_ms = len(text) * SPEECH_MS_PER_CHAR
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(TTS_SAMPLE_RATE)
        clip.writeframes(bytes(TTS_SAMPLE_RATE * duration_ms // 1000 * 2))
    return buffer.getvalue(), duration_ms
