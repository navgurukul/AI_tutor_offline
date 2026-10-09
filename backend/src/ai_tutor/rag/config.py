"""Local RAG settings; relative environment paths are anchored to the backend."""

import os
from dataclasses import dataclass
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[3]
_MODEL = Path(__file__).resolve().parent / "models" / "embeddings" / "e5-small"


def _path(name: str, default: Path) -> Path:
    value = Path(os.environ.get(name, str(default))).expanduser()
    return (value if value.is_absolute() else _BACKEND / value).resolve()


@dataclass(frozen=True)
class RagSettings:
    model_path: Path = _MODEL
    db_path: Path = _BACKEND / "data" / "user-library.db"
    max_upload_bytes: int = 80 * 1024 * 1024
    max_pages: int = 600

    @classmethod
    def from_env(cls) -> "RagSettings":
        return cls(
            model_path=_path("AITUTOR_EMBEDDING_MODEL_PATH", _MODEL),
            db_path=_path("AITUTOR_DB_PATH", _BACKEND / "data" / "user-library.db"),
        )
