"""Local, case-only restoration for transcripts from uppercase-only ASR models."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import re
from typing import Any, Literal, Protocol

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
    """CPU inference adapter for the pinned ReCasePunct ALBERT casing head."""

    def __init__(
        self, tokenizer: object, model: object, torch_module: object, max_length: int
    ) -> None:
        self._tokenizer = tokenizer
        self._model = model
        self._torch = torch_module
        self._max_length = max_length

    @classmethod
    def from_local(cls, model_dir: Path) -> ReCasePunctPredictor:
        required = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json")
        missing = [name for name in required if not (model_dir / name).is_file()]
        if missing:
            raise FileNotFoundError(
                f"Case-restoration assets missing from {model_dir}: {', '.join(missing)}. "
                "Run `uv run python -m ai_tutor.tools.fetch_stt_case_model` during setup."
            )

        import torch
        from safetensors.torch import load_file
        from transformers import AlbertConfig, AlbertModel, AutoTokenizer

        class ReCaseModel(torch.nn.Module):
            def __init__(self, config: Any) -> None:
                super().__init__()
                self.albert = AlbertModel(config)
                self.dropout = torch.nn.Dropout(config.classifier_dropout_prob)
                self.punctuation_classifier = torch.nn.Linear(config.hidden_size, 11)
                self.casing_classifier = torch.nn.Linear(config.hidden_size, 3)

            def forward(
                self,
                input_ids: Any,
                attention_mask: Any,
                token_type_ids: Any | None = None,
            ) -> Any:
                outputs = self.albert(
                    input_ids,
                    attention_mask=attention_mask,
                    token_type_ids=token_type_ids,
                )
                hidden = self.dropout(outputs.last_hidden_state)
                return self.casing_classifier(hidden)

        tokenizer = AutoTokenizer.from_pretrained(
            str(model_dir), local_files_only=True, use_fast=True
        )
        config = AlbertConfig.from_pretrained(str(model_dir), local_files_only=True)
        model = ReCaseModel(config)
        model.load_state_dict(load_file(str(model_dir / "model.safetensors"), device="cpu"))
        model.eval()
        return cls(tokenizer, model, torch, config.max_position_embeddings)

    def predict(self, words: Sequence[str]) -> Sequence[CasingLabel]:
        if not words:
            return []
        sentence = " ".join(words)
        encoded = self._tokenizer(
            sentence,
            return_tensors="pt",
            truncation=True,
            max_length=self._max_length,
        )
        with self._torch.inference_mode():
            logits = self._model(
                input_ids=encoded["input_ids"],
                attention_mask=encoded["attention_mask"],
                token_type_ids=encoded.get("token_type_ids"),
            )
        predictions = logits.argmax(dim=-1)[0].tolist()
        labels: list[CasingLabel] = ["O"] * len(words)
        word_ids = encoded.word_ids(batch_index=0)
        seen: set[int] = set()
        label_names: tuple[CasingLabel, ...] = ("O", "CAP", "UPPER")
        for word_id, prediction in zip(word_ids, predictions, strict=False):
            if word_id is not None and word_id not in seen and word_id < len(labels):
                labels[word_id] = label_names[prediction]
                seen.add(word_id)
        return labels


def make_transcript_case_restorer(model_dir: Path) -> TranscriptCaseRestorer:
    return TranscriptCaseRestorer(ReCasePunctPredictor.from_local(model_dir))
