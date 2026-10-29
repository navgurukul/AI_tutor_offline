from pathlib import Path

from ai_tutor.rag.config import RagSettings


def test_default_embedding_model_path_is_the_backend_rag_model(
    monkeypatch,
) -> None:
    monkeypatch.delenv("AITUTOR_EMBEDDING_MODEL_PATH", raising=False)

    settings = RagSettings.from_env()

    backend = Path(__file__).resolve().parents[4]
    assert settings.model_path == backend / "models" / "rag" / "embeddings" / "e5-small"
