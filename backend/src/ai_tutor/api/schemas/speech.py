"""HTTP models for /api/v1/speech and the microphone stream's messages (03 §4)."""

from typing import Literal

from pydantic import BaseModel, Field

FinalReason = Literal["silence", "stop", "max_length"]


class Transcript(BaseModel):
    text: str = Field(description="Empty when nothing intelligible was heard.")
    duration_ms: int
    decode_ms: int
    model: str


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    voice_id: str | None = Field(default=None, description="Defaults to the configured voice.")
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class Voice(BaseModel):
    voice_id: str
    name: str
    language: str
    sample_rate: int
    default: bool


class VoiceList(BaseModel):
    voices: list[Voice]


# Microphone stream: UI → API


class SttStart(BaseModel):
    type: Literal["start"]
    sample_rate: Literal[16000]  # the only rate v1 accepts
    language: str


class SttStop(BaseModel):
    type: Literal["stop"]


# Microphone stream: API → UI


class SttReady(BaseModel):
    type: Literal["ready"] = "ready"
    model: str
    sample_rate: int


class SttSpeechStarted(BaseModel):
    type: Literal["speech_started"] = "speech_started"
    at_ms: int


class SttPartial(BaseModel):
    type: Literal["partial"] = "partial"
    text: str


class SttFinal(BaseModel):
    type: Literal["final"] = "final"
    text: str
    reason: FinalReason
    duration_ms: int
    decode_ms: int
