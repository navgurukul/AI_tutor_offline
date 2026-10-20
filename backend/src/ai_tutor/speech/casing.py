"""Local, case-only restoration for transcripts from uppercase-only ASR models."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import re
from typing import Literal, Protocol

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

CasingLabel = Literal["O", "CAP", "UPPER"]
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_SENTENCE_END = re.compile(r"[.!?]")


class CasePredictor(Protocol):
    def predict(self, words: Sequence[str]) -> Sequence[CasingLabel]: ...


class TranscriptCaseRestorer:
    """Restore case labels while preserving every original separator and punctuation mark.

    This component never changes lexical content. Already mixed-case/lowercase input is left
    alone; the configured Sherpa model emits uppercase text, which is the input this targets.
    """

    def __init__(self, predictor: CasePredictor) -> None:
        self._predictor = predictor

    def restore(self, raw_text: str) -> str:
        matches = list(_WORD.finditer(raw_text))
        if (
            not matches
            or any(not match.group().isascii() for match in matches)
            or not all(match.group() == match.group().upper() for match in matches)
        ):
            return raw_text

        groups: list[list[re.Match[str]]] = []
        group: list[re.Match[str]] = []
        for match in matches:
            between = raw_text[group[-1].end() : match.start()] if group else ""
            if group and _SENTENCE_END.search(between):
                groups.append(group)
                group = []
            group.append(match)
        if group:
            groups.append(group)

        output: list[str] = []
        cursor = 0
        for words in groups:
            labels = self._predictor.predict([word.group().lower() for word in words])
            for index, word in enumerate(words):
                output.append(raw_text[cursor : word.start()])
                original = word.group()
                label = labels[index] if index < len(labels) else "O"
                if label == "CAP":
                    restored = original[:1].upper() + original[1:].lower()
                elif label == "UPPER":
                    restored = original.upper()
                else:
                    restored = original.lower()
                output.append(restored)
                cursor = word.end()
        output.append(raw_text[cursor:])
        return "".join(output)


class ReCasePunctPredictor:
    """CPU ONNX inference adapter for the pinned ReCasePunct ALBERT casing head."""

    def __init__(
        self, tokenizer: Tokenizer, model: ort.InferenceSession, max_length: int,
    ) -> None:
        self._tokenizer = tokenizer
        self._model = model
        self._max_length = max_length

    @classmethod
    def from_local(cls, model_dir: Path) -> ReCasePunctPredictor:
        required = ("config.json", "model.onnx", "tokenizer.json")
        missing = [name for name in required if not (model_dir / name).is_file()]
        if missing:
            raise FileNotFoundError(
                f"Case-restoration ONNX assets missing from {model_dir}: {', '.join(missing)}. "
                "Fetch the pinned model and export it with "
                "`backend/tools/export_case_restorer_onnx.py` during setup."
            )
        import json

        try:
            config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
            tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
            tokenizer.enable_truncation(max_length=config["max_position_embeddings"])
            model = ort.InferenceSession(
                str(model_dir / "model.onnx"),
                providers=["CPUExecutionProvider"],
            )
            input_names = {value.name for value in model.get_inputs()}
            if not {"input_ids", "attention_mask", "token_type_ids"} <= input_names:
                raise ValueError("ONNX graph is missing a required ALBERT input")
            if not any(value.name == "casing_logits" for value in model.get_outputs()):
                raise ValueError("ONNX graph is missing casing_logits output")
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            ort.capi.onnxruntime_pybind11_state.Fail,
            ort.capi.onnxruntime_pybind11_state.InvalidArgument,
            ort.capi.onnxruntime_pybind11_state.InvalidGraph,
            ort.capi.onnxruntime_pybind11_state.InvalidProtobuf,
            ort.capi.onnxruntime_pybind11_state.NoSuchFile,
            ort.capi.onnxruntime_pybind11_state.RuntimeException,
        ) as exc:
            raise ValueError(
                f"Cannot load local case-restoration ONNX model at {model_dir}: {exc}"
            ) from exc
        return cls(tokenizer, model, int(config["max_position_embeddings"]))

    def predict(self, words: Sequence[str]) -> Sequence[CasingLabel]:
        if not words:
            return []
        sentence = " ".join(words)
        encoded = self._tokenizer.encode(sentence)
        logits = self._model.run(
            ["casing_logits"],
            {
                "input_ids": np.asarray([encoded.ids], dtype=np.int64),
                "attention_mask": np.asarray([encoded.attention_mask], dtype=np.int64),
                "token_type_ids": np.asarray([encoded.type_ids], dtype=np.int64),
            },
        )[0]
        predictions = logits.argmax(axis=-1)[0].tolist()
        labels: list[CasingLabel] = ["O"] * len(words)
        word_ids = encoded.word_ids
        seen: set[int] = set()
        label_names: tuple[CasingLabel, ...] = ("O", "CAP", "UPPER")
        for word_id, prediction in zip(word_ids, predictions, strict=False):
            if word_id is not None and word_id not in seen and word_id < len(labels):
                labels[word_id] = label_names[prediction]
                seen.add(word_id)
        return labels


def make_transcript_case_restorer(model_dir: Path) -> TranscriptCaseRestorer:
    return TranscriptCaseRestorer(ReCasePunctPredictor.from_local(model_dir))
