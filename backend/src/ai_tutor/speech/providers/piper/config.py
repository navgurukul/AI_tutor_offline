"""Platform-neutral configuration for a locally provisioned Piper voice."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PiperConfig:
    model_path: Path
    config_path: Path
    voice_id: str = "en_IN-indian_accent_60"
    voice_name: str = "Indian English"
    language: str = "en-IN"

    def __post_init__(self) -> None:
        object.__setattr__(self, "model_path", Path(self.model_path))
        object.__setattr__(self, "config_path", Path(self.config_path))
        if not self.voice_id.strip():
            raise ValueError("voice_id must not be empty")
        if not self.voice_name.strip():
            raise ValueError("voice_name must not be empty")
        if not self.language.strip():
            raise ValueError("language must not be empty")

    @classmethod
    def from_environment(cls) -> "PiperConfig":
        """Read local asset paths, defaulting to the backend's packaged model directory."""
        backend_dir = Path(__file__).resolve().parents[5]
        model_dir = Path(os.environ.get("AI_TUTOR_TTS_MODEL_DIR", backend_dir / "models/tts"))
        model_path = Path(os.environ.get("AI_TUTOR_TTS_MODEL_PATH", model_dir / "model.onnx"))
        return cls(
            model_path=model_path,
            config_path=Path(
                os.environ.get("AI_TUTOR_TTS_CONFIG_PATH", model_path.with_suffix(".json"))
            ),
            voice_id=os.environ.get("AI_TUTOR_TTS_VOICE_ID", "en_IN-indian_accent_60"),
            voice_name=os.environ.get("AI_TUTOR_TTS_VOICE_NAME", "Indian English"),
            language=os.environ.get("AI_TUTOR_TTS_LANGUAGE", "en-IN"),
        )
