"""Platform-neutral configuration for the locally provisioned SPICOR Piper voice."""

import os
from dataclasses import dataclass
from pathlib import Path


_MODEL_FILENAME = "model.onnx"
_CONFIG_FILENAME = "model.onnx.json"


@dataclass(frozen=True)
class PiperConfig:
    model_path: Path
    config_path: Path
    voice_id: str = "en_IN-spicor"
    voice_name: str = "SPICOR Indian English"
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
        """Load the sole configured voice, allowing only its installation directory to vary."""
        backend_dir = Path(__file__).resolve().parents[5]
        model_dir = Path(
            os.environ.get("AI_TUTOR_TTS_MODEL_DIR", backend_dir / "models" / "tts-spicor")
        )
        return cls(
            model_path=model_dir / _MODEL_FILENAME,
            config_path=model_dir / _CONFIG_FILENAME,
        )
