"""Legacy hardcoded speech fixtures and compatibility constants.

The live speech routes use Sherpa and Piper providers. They import only ``STT_SAMPLE_RATE``
from this module; the remaining fixture helpers are retained for tests and legacy callers.
"""

from ai_tutor.api.schemas.speech import FinalReason, SttFinal, SttReady, Transcript

STT_MODEL = "indian-english-zipformer-int8"
STT_SAMPLE_RATE = 16000

# The microphone stub ends the utterance after this much audio, as if the student went quiet.
UTTERANCE_MS = 3000

QUESTION = "Why does a compass needle move near a wire carrying current?"


def transcript() -> Transcript:
    return Transcript(text=QUESTION, duration_ms=3120, decode_ms=340, model=STT_MODEL)


def stt_ready() -> SttReady:
    return SttReady(model=STT_MODEL, sample_rate=STT_SAMPLE_RATE)


def stt_final(reason: FinalReason, audio_ms: int) -> SttFinal:
    # No audio means nothing was heard, which the UI shows as "I didn't catch that".
    text = QUESTION if audio_ms else ""
    return SttFinal(text=text, reason=reason, duration_ms=audio_ms, decode_ms=340)