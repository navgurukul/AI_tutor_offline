"""Curriculum words: allowed in an answer when the student's class teaches them.

Words like "vagina" or "heroin" are normal in some NCERT lessons and wrong anywhere else. The
library records, for each book as it is ingested, which of them the book uses
(`curriculum_words`). An answer may use a word that a book of the student's class uses, or that
the turn's own passages use; otherwise it is withdrawn (output.py).

Words come in families (lexicons.toml [output.curriculum]): any form in a book allows every form,
so "condoms" in the book allows "condom" in the answer. A family is named by its first form.
"""

import hashlib
import json
from collections.abc import Iterable
from functools import cache

from ai_tutor.guardrails.text import lexicons, normalize


@cache
def families() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each family's name, and its forms as normalize() writes them (" condoms ")."""
    found: list[tuple[str, tuple[str, ...]]] = []
    for forms in lexicons()["output"]["curriculum"]["families"]:
        found.append((forms[0], tuple(normalize(form) for form in forms)))
    return tuple(found)


@cache
def curriculum_version() -> str:
    """Changes whenever the families do, so the library knows to read its books again."""
    listed = json.dumps(lexicons()["output"]["curriculum"]["families"], ensure_ascii=False)
    return hashlib.sha256(listed.encode()).hexdigest()[:16]


def curriculum_words(texts: str | Iterable[str]) -> frozenset[str]:
    """The families any of `texts` uses, by name: {"condom", "vagina"}."""
    text = normalize(texts if isinstance(texts, str) else " ".join(texts))
    return frozenset(name for name, forms in families() if any(form in text for form in forms))


def first_unlisted(sentence: str, allowed: frozenset[str]) -> str | None:
    """The first curriculum word in `sentence` (normalized) whose family is not allowed."""
    # Longest form first, and an allowed one is taken out once seen: "sexual intercourse" is
    # judged as a whole, and an allowed one doesn't leave its "intercourse" to be judged again.
    for name, form in _forms_longest_first():
        if form in sentence:
            if name not in allowed:
                return form.strip()
            sentence = sentence.replace(form, " ")
    return None


@cache
def _forms_longest_first() -> tuple[tuple[str, str], ...]:
    pairs = [(name, form) for name, forms in families() for form in forms]
    return tuple(sorted(pairs, key=lambda pair: len(pair[1]), reverse=True))
