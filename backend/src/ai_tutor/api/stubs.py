# backend\src\ai_tutor\api\stubs.py
"""Hardcoded responses for the conversation routes: sessions, turns and speech.

They let the UI be built against the v1 contract before the tutor and speech components exist.
Every call into this module stands in for a call to SessionService, TurnService or SpeechService
(02 §3). Replace them one by one, and delete this module when nothing imports it.
"""

import io
import re
import wave
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ai_tutor.api.schemas.common import InputMode
from ai_tutor.api.schemas.sessions import Profile, Session
from ai_tutor.api.schemas.speech import FinalReason, SttFinal, SttReady, Transcript, Voice
from ai_tutor.api.schemas.turns import (
    AnswerCompletedEvent,
    RetrievalCompletedEvent,
    Source,
    Turn,
    TurnStartedEvent,
    TurnTimings,
    Usage,
)

CHAT_MODEL = "qwen3.5:2b-q4_K_M"
STT_MODEL = "indian-english-zipformer-int8"
STT_SAMPLE_RATE = 16000
TTS_SAMPLE_RATE = 22050

# Pause before each answer.delta so the UI sees a stream rather than one burst. Tests set it to 0.
ANSWER_DELTA_DELAY_S = 0.04
# The microphone stub ends the utterance after this much audio, as if the student went quiet.
UTTERANCE_MS = 3000
# Length of the silent TTS clip per character of text: about 15 characters a second.
SPEECH_MS_PER_CHAR = 65

QUESTION = "Why does a compass needle move near a wire carrying current?"
ANSWER = (
    "A wire carrying current makes a magnetic field around it. "
    "A compass needle is a small magnet, so it turns to line up with that field. "
    "If you reverse the current, the field reverses and the needle swings the other way."
)

_SESSION_ID = "5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e"
_CREATED_AT = datetime(2026, 10, 6, 9, 14, 3, tzinfo=UTC)
_PROFILE = Profile(grade=10, subject="science")
_SOURCE = Source(
    book_id="cbse-2026-g10-science",
    title="Science, Class 10",
    grade=10,
    subject="science",
    chapter="Magnetic Effects of Electric Current",
    heading="Magnetic field and field lines",
    page_start=196,
    page_end=197,
    library="curated",
    distance=0.21,
)
_USAGE = Usage(prompt_tokens=402, completion_tokens=131)
_TIMINGS = TurnTimings(retrieval_ms=64, prefill_ms=3870, ttft_ms=4120, total_ms=12950)


def new_id() -> str:
    return uuid4().hex


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


# Sessions


def new_session(profile: Profile) -> Session:
    now = utc_now()
    return Session(
        session_id=new_id(), profile=profile, turn_count=0, created_at=now, updated_at=now
    )


def session(session_id: str, profile: Profile = _PROFILE) -> Session:
    return Session(
        session_id=session_id,
        profile=profile,
        turn_count=1,
        preview=QUESTION,
        created_at=_CREATED_AT,
        updated_at=_CREATED_AT,
    )


def recent_sessions() -> list[Session]:
    return [
        session(_SESSION_ID),
        Session(
            session_id="3b8e1f0a6c2d4e9b8a7f5c3d1e0b2a4c",
            profile=Profile(grade=9, subject="science"),
            turn_count=3,
            preview="What is the difference between speed and velocity?",
            created_at=datetime(2026, 10, 5, 15, 2, 41, tzinfo=UTC),
            updated_at=datetime(2026, 10, 5, 15, 9, 12, tzinfo=UTC),
        ),
    ]


def delete_session(session_id: str) -> None:
    """Nothing is stored yet, so there is nothing to delete."""


def clear_sessions() -> None:
    """Nothing is stored yet, so there is nothing to clear."""


# Turns


def session_turns(session_id: str) -> list[Turn]:
    return [turn(session_id, "9a1e7c3b5d2f4a6e8c0b1d3f5a7e9c2b")]


def turn(
    session_id: str,
    turn_id: str,
    question: str = QUESTION,
    input_mode: InputMode = "voice",
    created_at: datetime = _CREATED_AT,
) -> Turn:
    return Turn(
        turn_id=turn_id,
        session_id=session_id,
        seq=1,
        question=question,
        input_mode=input_mode,
        status="completed",
        answer=ANSWER,
        sources=[_SOURCE],
        model=CHAT_MODEL,
        usage=_USAGE,
        timings=_TIMINGS,
        created_at=created_at,
        completed_at=created_at + timedelta(seconds=13),
    )


def turn_started(session_id: str, turn_id: str) -> TurnStartedEvent:
    return TurnStartedEvent(
        turn_id=turn_id, session_id=session_id, model=CHAT_MODEL, created_at=utc_now()
    )


def retrieval() -> RetrievalCompletedEvent:
    return RetrievalCompletedEvent(
        sources=[_SOURCE], context_chars=912, retrieval_ms=64, follow_up=False
    )


def answer_deltas() -> list[str]:
    """ANSWER cut into words with their leading space, as a model streams tokens."""
    return re.findall(r"\s*\S+", ANSWER)


def answer_completed(turn_id: str) -> AnswerCompletedEvent:
    return AnswerCompletedEvent(
        turn_id=turn_id, answer=ANSWER, finish_reason="stop", usage=_USAGE, timings=_TIMINGS
    )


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
