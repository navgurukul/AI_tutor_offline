"""HTTP models for /api/v1/system (SystemInfo in openapi.yaml)."""

from typing import Literal

from pydantic import BaseModel, Field


class SystemModels(BaseModel):
    llm: str
    embedder: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Left out when nothing is embedded, as with the sample library.",
    )
    stt: str | None = Field(description="Null when speech recognition is not loaded.")
    stt_hindi: str | None = Field(
        default=None,
        description="The backend's Hindi model, for when Chrome's pack is not ready. Null when it "
        "is not on this laptop. It loads with its first dictation.",
    )
    tts_voice: str | None = Field(description="Null when speech synthesis is not loaded.")
    translator: str | None = Field(
        default=None, description="Null when Hindi translation is not on this laptop."
    )


class SystemInfo(BaseModel):
    app_version: str
    api_version: Literal["v1"] = "v1"
    payload_version: str | None = None
    corpus_version: str | None = None
    ollama_version: str | None = None
    packaged: bool
    models: SystemModels
