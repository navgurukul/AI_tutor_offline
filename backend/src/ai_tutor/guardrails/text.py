"""Text normalisation and whole-word phrase lists, shared by the input checks and the output filter.

A phrase list is matched against normalised text: lower case, punctuation as spaces, apostrophes
dropped, Devanagari nukta and chandrabindu folded, single spaces, and a space at each end. A
phrase then matches only as whole words: " kill myself " is not in " skill myselfie ".
"""

import tomllib
import unicodedata
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Any

_HERE = Path(__file__).parent

# Dropped before anything else: apostrophes ("don't" is "dont") and the Devanagari nukta, which
# students often leave out ("ख़" is typed as "ख"). Chandrabindu becomes anusvara ("हूँ" = "हूं").
_FOLD = str.maketrans({"'": None, "’": None, "‘": None, "़": None, "ँ": "ं"})


def normalize(text: str) -> str:
    """The text as phrase lists match it, with a space at each end."""
    # NFC leaves the nukta letters (क़ ख़ ग़ ...) as base + nukta, which _FOLD then drops.
    folded = unicodedata.normalize("NFC", text).lower().translate(_FOLD)
    kept = "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in folded)
    return f" {' '.join(kept.split())} "


class PhraseList:
    def __init__(self, phrases: Iterable[str]) -> None:
        self._phrases = tuple(dict.fromkeys(p for p in map(normalize, phrases) if p.strip()))

    def find(self, normalized: str) -> str | None:
        """The first phrase in `normalized` (text from normalize()), or None."""
        return next((phrase.strip() for phrase in self._phrases if phrase in normalized), None)

    def __contains__(self, normalized: str) -> bool:
        return self.find(normalized) is not None


@cache
def lexicons() -> dict[str, Any]:
    with (_HERE / "lexicons.toml").open("rb") as file:
        return tomllib.load(file)


@cache
def helplines_file() -> dict[str, Any]:
    with (_HERE / "helplines.toml").open("rb") as file:
        return tomllib.load(file)


def phrases(*path: str) -> PhraseList:
    """Every list under lexicons.toml's table at `path`, whatever its language."""
    table: Any = lexicons()
    for key in path:
        table = table[key]
    return PhraseList(phrase for words in table.values() for phrase in words)
