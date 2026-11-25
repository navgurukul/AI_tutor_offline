"""Regression checks for the exact text handed from TtsService to Piper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_tutor.speech.testing.tts_fakes import FakeTextToSpeech
from ai_tutor.speech.tts import TtsService


CORPUS_PATH = Path(__file__).parents[1] / "testing" / "normalization_corpus.json"
CORPUS = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
CASES = CORPUS["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_quality_corpus_matches_final_piper_input(case: dict[str, str]) -> None:
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(case["input"])

    actual = provider.calls[0][0]
    assert actual == case["expected"], (
        f"case={case['id']} category={case['category']} "
        f"original={case['input']!r}; final Piper input={actual!r}"
    )


def test_quality_corpus_has_unique_ids_and_expected_categories() -> None:
    ids = [case["id"] for case in CASES]
    categories = {case["category"] for case in CASES}

    assert len(ids) == len(set(ids))
    assert {
        "si_units",
        "mathematics",
        "numbers",
        "dates_ranges",
        "markdown",
        "latex",
        "mixed_prose",
        "edge_cases",
        "historical_regressions",
    } <= categories
