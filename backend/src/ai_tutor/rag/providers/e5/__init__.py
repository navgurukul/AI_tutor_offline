"""Offline-only Sentence-Transformers adapter for intfloat/multilingual-e5-small."""

import json
import logging
import time
from pathlib import Path
from threading import Lock

import numpy as np
from safetensors import SafetensorError
from sentence_transformers import SentenceTransformer

from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.common.logs import log_event

logger = logging.getLogger(__name__)


class E5Embedding:
    model_id = "intfloat/multilingual-e5-small"
    dimensions = 384

    def __init__(self, model_path: Path) -> None:
        self.path = model_path.resolve()
        self._model: SentenceTransformer | None = None
        self._lock = Lock()

    def validate_files(self) -> None:
        required = (
            "config.json", "modules.json", "sentence_bert_config.json",
            "tokenizer_config.json", "special_tokens_map.json", "tokenizer.json",
            "sentencepiece.bpe.model", "1_Pooling/config.json",
        )
        missing = [name for name in required if not (self.path / name).is_file()]
        if not any((self.path / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")):
            missing.append("model.safetensors (or pytorch_model.bin)")
        if missing:
            raise EmbeddingModelUnavailable(
                f"Incomplete E5 model at {self.path}: missing {', '.join(missing)}. "
                "Restore the complete intfloat/multilingual-e5-small snapshot or set "
                "AITUTOR_EMBEDDING_MODEL_PATH to its local directory."
            )
        try:
            config = json.loads((self.path / "config.json").read_text(encoding="utf-8"))
            pooling = json.loads((self.path / "1_Pooling/config.json").read_text(encoding="utf-8"))
            modules = json.loads((self.path / "modules.json").read_text(encoding="utf-8"))
            marker = self.path / ".download_complete"
            if marker.exists():
                provenance = json.loads(marker.read_text(encoding="utf-8"))
                if not isinstance(provenance, dict) or provenance.get("repo") != self.model_id:
                    raise ValueError("download provenance is not multilingual-e5-small")
            expected = [
                ("", "sentence_transformers.models.Transformer"),
                ("1_Pooling", "sentence_transformers.models.Pooling"),
                ("2_Normalize", "sentence_transformers.models.Normalize"),
            ]
            if [(m["path"], m["type"]) for m in modules] != expected:
                raise ValueError("unexpected Sentence-Transformers module layout")
            if (
                config["model_type"] != "bert"
                or config["hidden_size"] != self.dimensions
                or pooling["word_embedding_dimension"] != self.dimensions
                or not pooling["pooling_mode_mean_tokens"]
                or config.get("auto_map")
            ):
                raise ValueError("expected the 384-dimensional E5 BERT with mean pooling")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise EmbeddingModelUnavailable(
                f"Invalid E5 model configuration at {self.path}: {exc}. "
                "Restore the original intfloat/multilingual-e5-small snapshot."
            ) from exc

    def warm(self) -> None:
        """Loads the model and runs one query through it, so the first real question does not
        pay for either (about 3 s on a laptop CPU)."""
        started = time.perf_counter()
        self.embed_queries(["warm-up"])
        log_event(logger, "embedding.warmed", model=self.model_id, warm_ms=_ms_since(started))

    def _load(self) -> SentenceTransformer:
        if self._model is None:
            started = time.perf_counter()
            self.validate_files()
            try:
                model = SentenceTransformer(
                    str(self.path), device="cpu", local_files_only=True, trust_remote_code=False,
                )
                if model.get_embedding_dimension() != self.dimensions:
                    raise ValueError("loaded model has an unexpected embedding dimension")
                model.max_seq_length = 512
            except (OSError, RuntimeError, ValueError, KeyError, ImportError, SafetensorError) as exc:
                raise EmbeddingModelUnavailable(
                    f"Cannot load local E5 model at {self.path}: {exc}. "
                    "Restore the model weights/tokenizer and run uv sync; no download was attempted."
                ) from exc
            self._model = model
            log_event(
                logger,
                "embedding.loaded",
                f"Loaded {self.model_id} locally from {self.path}",
                model=self.model_id,
                load_ms=_ms_since(started),
            )
        return self._model

    def _encode(self, texts: list[str], prefix: str) -> list[list[float]]:
        if not texts or any(not text.strip() for text in texts):
            raise ValueError("Embedding input must contain non-empty text.")
        asked = time.perf_counter()
        with self._lock:
            # Waiting here means another encode (an ingestion batch, or the warm-up) holds E5.
            locked = time.perf_counter()
            loaded = self._model is not None
            model = self._load()
            encoding = time.perf_counter()
            try:
                vectors = model.encode(
                    [prefix + text for text in texts], normalize_embeddings=True,
                    show_progress_bar=False, batch_size=16, convert_to_numpy=True,
                )
            except (RuntimeError, ValueError, OSError) as exc:
                raise EmbeddingModelUnavailable(f"E5 inference failed: {exc}") from exc
        log_event(
            logger,
            "embedding.encoded",
            # Queries are one per question; document batches are many per ingestion.
            level=logging.INFO if prefix == "query: " else logging.DEBUG,
            kind=prefix.rstrip(": "),
            texts=len(texts),
            chars=sum(map(len, texts)),
            lock_wait_ms=_ms_since(asked, locked),
            load_ms=0 if loaded else _ms_since(locked, encoding),
            encode_ms=_ms_since(encoding),
        )
        if vectors.shape != (len(texts), self.dimensions) or not np.isfinite(vectors).all():
            raise EmbeddingModelUnavailable("E5 returned invalid embeddings; restore the local model.")
        return vectors.tolist()

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts, "query: ")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts, "passage: ")


def _ms_since(start: float, end: float | None = None) -> int:
    return round(((time.perf_counter() if end is None else end) - start) * 1000)
