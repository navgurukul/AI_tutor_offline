"""Versioned domain labels and lexicon for student memories."""

import json
import re
import unicodedata
from importlib.resources import files
from typing import Final

DOMAIN_VERSION: Final = "student-memory-domains-v1"
DOMAIN_CODES: Final = frozenset(
    {
        "sports",
        "movies_tv",
        "music",
        "gaming",
        "books_reading",
        "art_creative",
        "science_tech",
        "coding_computers",
        "food_cooking",
        "travel_places",
        "animals_nature",
        "fashion",
        "vehicles",
        "online_media",
        "academics",
        "learning_preferences",
        "other",
        "unclassified",
    }
)

_LEXICON_PATH = files(__package__).joinpath("domain_lexicon.json")
_LEXICON = json.loads(_LEXICON_PATH.read_text(encoding="utf-8"))
if _LEXICON.get("version") != DOMAIN_VERSION:
    raise ValueError("The student-memory domain lexicon version does not match the code.")
_NORMALIZE_PUNCTUATION = re.compile(r"[^\w]+", re.UNICODE)


def normalize_domain_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).lower()
    return " ".join(_NORMALIZE_PUNCTUATION.sub(" ", normalized).split())


def normalize_profile_value(value: str) -> str:
    return " ".join(value.split()).lower()


LEXICON_ENTRIES: Final = tuple(
    (normalize_domain_text(phrase), entry["domain"])
    for entry in _LEXICON["entries"]
    for phrase in entry["phrases"]
)


def lexicon_domain(value: str) -> str | None:
    normalized = f" {normalize_domain_text(value)} "
    matches = [
        (len(phrase), domain)
        for phrase, domain in LEXICON_ENTRIES
        if phrase and f" {phrase} " in normalized
    ]
    if not matches:
        return None
    return max(matches, key=lambda match: match[0])[1]


def extracted_domain(
    kind: str,
    key: str,
    value: str,
    evidence: str,
    model_domain: str,
    confidence: float,
) -> tuple[str, str]:
    if kind in {"goal", "strength", "difficulty"}:
        return "academics", "lexicon"
    if kind == "preference" and normalize_domain_text(key) in {
        "explain style",
        "language",
    }:
        return "learning_preferences", "lexicon"
    match, source = classify_memory_domain(kind, key, value, evidence)
    if source != "unclassified":
        return match, source
    if confidence >= 0.7:
        return (
            model_domain,
            "unclassified" if model_domain == "unclassified" else "llm",
        )
    return "unclassified", "unclassified"


def classify_memory_domain(kind: str, key: str, value: str, evidence: str = "") -> tuple[str, str]:
    if kind in {"goal", "strength", "difficulty"}:
        return "academics", "lexicon"
    if kind == "preference" and normalize_domain_text(key) in {
        "explain style",
        "language",
    }:
        return "learning_preferences", "lexicon"
    match = lexicon_domain(f"{key} {value} {evidence}")
    if match is not None:
        return match, "lexicon"
    return "unclassified", "unclassified"
