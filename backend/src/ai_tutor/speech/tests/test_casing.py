from __future__ import annotations

from pathlib import Path
from typing import Literal, Sequence

import pytest

from ai_tutor.speech.casing import TranscriptCaseRestorer, make_transcript_case_restorer

CasingLabel = Literal["O", "CAP", "UPPER"]


class FixedPredictor:
    def __init__(self, labels: dict[str, CasingLabel]) -> None:
        self.labels = labels
        self.calls: list[list[str]] = []

    def predict(self, words: Sequence[str]) -> Sequence[CasingLabel]:
        self.calls.append(list(words))
        return [self.labels.get(word, "O") for word in words]


def test_restores_sentence_case_and_acronym_without_changing_words() -> None:
    predictor = FixedPredictor({"what": "CAP", "today": "CAP", "ai": "UPPER"})
    restorer = TranscriptCaseRestorer(predictor)

    assert restorer.restore("WHAT IS CLOUD COMPUTING?") == "What is cloud computing?"
    assert restorer.restore("TODAY WE ARE LEARNING ABOUT AI") == "Today we are learning about AI"


def test_restorer_preserves_punctuation_spacing_and_existing_mixed_case() -> None:
    predictor = FixedPredictor({"hello": "CAP"})
    restorer = TranscriptCaseRestorer(predictor)

    assert restorer.restore("HELLO  EVERYONE!") == "Hello  everyone!"
    already_cased = "I am learning Python."
    assert restorer.restore(already_cased) == already_cased
    code_switched = "HELLO नमस्ते"
    assert restorer.restore(code_switched) == code_switched
    assert predictor.calls == [["hello", "everyone"]]


def test_restorer_uses_sentence_context_without_consuming_separators() -> None:
    predictor = FixedPredictor({"hello": "CAP", "again": "CAP"})
    restorer = TranscriptCaseRestorer(predictor)

    assert restorer.restore("HELLO!  AGAIN?") == "Hello!  Again?"
    assert predictor.calls == [["hello"], ["again"]]


@pytest.mark.model
def test_local_recase_model_restores_requested_phrases() -> None:
    model_dir = (
        Path(__file__).resolve().parents[4]
        / "models"
        / "stt"
        / "case-restorer"
    )
    required = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json")
    if not all((model_dir / name).is_file() for name in required):
        pytest.skip("Pinned local case-restoration model is not installed")

    restorer = make_transcript_case_restorer(model_dir)
    cases = {
        "HELLO EVERYONE": "Hello everyone",
        "I AM LEARNING PYTHON": "I am learning Python",
        "TODAY WE ARE LEARNING ABOUT AI": "Today we are learning about AI",
        "WHAT IS CLOUD COMPUTING?": "What is cloud computing?",
    }
    for raw, expected in cases.items():
        assert restorer.restore(raw) == expected
