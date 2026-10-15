"""HTTP models for /api/v1/system (keys as in docs/architecture/openapi.yaml)."""

from typing import Literal

from pydantic import BaseModel


class SystemModels(BaseModel):
    """The models this run uses. A key is left out when that part is not running."""

    llm: str | None = None  # such as "ollama:qwen3.5:2b-q4_K_M"
    embedder: str | None = None
    stt: str | None = None
    tts_voice: str | None = None


class SystemInfo(BaseModel):
    app_version: str  # such as 0.1.0+e612ab0: a test build adds the commit it was built from
    api_version: Literal["v1"] = "v1"
    payload_version: str | None = None
    corpus_version: str | None = None
    ollama_version: str | None = None
    packaged: bool
    models: SystemModels
