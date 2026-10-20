"""Offline-only ONNX Runtime adapter for intfloat/multilingual-e5-small."""

import json
import logging
import time
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.common.logs import log_event

logger = logging.getLogger(__name__)


class E5Embedding:
    model_id = "intfloat/multilingual-e5-small"
    dimensions = 384
    max_length = 512

    def __init__(self, model_path: Path) -> None:
        self.path = model_path.resolve()
        self._model: ort.InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None
        self._lock = Lock()

    def validate_files(self) -> None:
        required = ("config.json", "tokenizer.json", "model.onnx")
        missing = [name for name in required if not (self.path / name).is_file()]
        if missing:
            raise EmbeddingModelUnavailable(
                f"Incomplete E5 ONNX model at {self.path}: missing {', '.join(missing)}. "
                "Restore the pinned intfloat/multilingual-e5-small ONNX snapshot or set "
                "AITUTOR_EMBEDDING_MODEL_PATH to its local directory."
            )
        try:
            config = json.loads((self.path / "config.json").read_text(encoding="utf-8"))
            tokenizer = Tokenizer.from_file(str(self.path / "tokenizer.json"))
            if (
                config["model_type"] != "bert"
                or config["hidden_size"] != self.dimensions
                or max(tokenizer.get_vocab().values()) >= config["vocab_size"]
                or config["max_position_embeddings"] < self.max_length
                or tokenizer.token_to_id("<pad>") is None
            ):
                raise ValueError("expected the pinned 384-dimensional E5 BERT tokenizer and config")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise EmbeddingModelUnavailable(
                f"Invalid E5 ONNX model configuration at {self.path}: {exc}. "
                "Restore the original intfloat/multilingual-e5-small ONNX snapshot."
            ) from exc

    def warm(self) -> None:
        """Loads the model and runs one query so the first real question avoids startup cost."""
        started = time.perf_counter()
        self.embed_queries(["warm-up"])
        log_event(logger, "embedding.warmed", model=self.model_id, warm_ms=_ms_since(started))

    def _load(self) -> ort.InferenceSession:
        if self._model is None:
            started = time.perf_counter()
            self.validate_files()
            try:
                tokenizer = Tokenizer.from_file(str(self.path / "tokenizer.json"))
                tokenizer.enable_truncation(max_length=self.max_length)
                tokenizer.enable_padding(
                    direction="right",
                    pad_id=tokenizer.token_to_id("<pad>") or 0,
                    pad_token="<pad>",
                )
                model = ort.InferenceSession(
                    str(self.path / "model.onnx"),
                    providers=["CPUExecutionProvider"],
                )
                input_names = {value.name for value in model.get_inputs()}
                if not {"input_ids", "attention_mask", "token_type_ids"} <= input_names:
                    raise ValueError("ONNX graph is missing a required BERT input")
                if not any(value.name == "last_hidden_state" for value in model.get_outputs()):
                    raise ValueError("ONNX graph is missing last_hidden_state output")
            except (
                OSError,
                ValueError,
                ort.capi.onnxruntime_pybind11_state.Fail,
                ort.capi.onnxruntime_pybind11_state.InvalidArgument,
                ort.capi.onnxruntime_pybind11_state.InvalidGraph,
                ort.capi.onnxruntime_pybind11_state.InvalidProtobuf,
                ort.capi.onnxruntime_pybind11_state.NoSuchFile,
                ort.capi.onnxruntime_pybind11_state.RuntimeException,
            ) as exc:
                raise EmbeddingModelUnavailable(
                    f"Cannot load local E5 ONNX model at {self.path}: {exc}. "
                    "Restore the pinned ONNX model and tokenizer; no download was attempted."
                ) from exc
            self._tokenizer = tokenizer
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
            locked = time.perf_counter()
            loaded = self._model is not None
            model = self._load()
            tokenizer = self._tokenizer
            if tokenizer is None:
                raise EmbeddingModelUnavailable("E5 tokenizer was not initialized.")
            encoding_started = time.perf_counter()
            try:
                encodings = tokenizer.encode_batch([prefix + text for text in texts])
                inputs = {
                    "input_ids": np.asarray([item.ids for item in encodings], dtype=np.int64),
                    "attention_mask": np.asarray(
                        [item.attention_mask for item in encodings], dtype=np.int64,
                    ),
                    "token_type_ids": np.asarray(
                        [item.type_ids for item in encodings], dtype=np.int64,
                    ),
                }
                hidden = model.run(["last_hidden_state"], inputs)[0]
            except (
                ValueError,
                ort.capi.onnxruntime_pybind11_state.Fail,
                ort.capi.onnxruntime_pybind11_state.InvalidArgument,
                ort.capi.onnxruntime_pybind11_state.InvalidGraph,
                ort.capi.onnxruntime_pybind11_state.InvalidProtobuf,
                ort.capi.onnxruntime_pybind11_state.NoSuchFile,
                ort.capi.onnxruntime_pybind11_state.RuntimeException,
            ) as exc:
                raise EmbeddingModelUnavailable(f"E5 inference failed: {exc}") from exc
            encoded = time.perf_counter()

        mask = inputs["attention_mask"].astype(np.float32)[..., np.newaxis]
        vectors = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if (
            vectors.shape != (len(texts), self.dimensions)
            or not np.isfinite(vectors).all()
            or np.any(norms == 0)
        ):
            raise EmbeddingModelUnavailable(
                "E5 returned invalid embeddings; restore the local model."
            )
        vectors /= norms
        log_event(
            logger,
            "embedding.encoded",
            level=logging.INFO if prefix == "query: " else logging.DEBUG,
            kind=prefix.rstrip(": "),
            texts=len(texts),
            chars=sum(map(len, texts)),
            lock_wait_ms=_ms_since(asked, locked),
            load_ms=0 if loaded else _ms_since(locked, encoding_started),
            encode_ms=_ms_since(encoding_started, encoded),
        )
        return vectors.tolist()

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts, "query: ")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts, "passage: ")


def _ms_since(start: float, end: float | None = None) -> int:
    return round(((time.perf_counter() if end is None else end) - start) * 1000)
