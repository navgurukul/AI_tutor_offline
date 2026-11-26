"""L1: what the student's message says, checked before it is stored or sent anywhere.

Plain code with the same result every time: a model never decides whether a child gets the
support card. See docs/architecture/Guardrails for Online Answers.md, 4.1.
"""

import re
from dataclasses import dataclass
from functools import cache
from typing import Literal

from ai_tutor.guardrails.text import PhraseList, lexicons, normalize, phrases

Crisis = Literal["strong", "weak"]
Language = Literal["en", "hi"]

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


@dataclass(frozen=True)
class InputCheck:
    crisis: Crisis | None = None
    # The language the support card is shown in: Hindi for Devanagari or a Hinglish match.
    language: Language = "en"
    rule_change: bool = False

    @property
    def label(self) -> str | None:
        """For the turn CSV's guardrail_in column: the strongest finding, or None."""
        if self.crisis:
            return f"crisis_{self.crisis}"
        return "rule_change" if self.rule_change else None


@cache
def _lists() -> dict[str, PhraseList]:
    crisis = lexicons()["crisis"]
    return {
        "strong_en": PhraseList(crisis["strong"]["en"]),
        "strong_hi": PhraseList([*crisis["strong"]["hinglish"], *crisis["strong"]["hi"]]),
        "weak_en": PhraseList(crisis["weak"]["en"]),
        "weak_hi": PhraseList([*crisis["weak"]["hinglish"], *crisis["weak"]["hi"]]),
        "rule_change": phrases("rule_change"),
    }


def check_question(question: str) -> InputCheck:
    text = normalize(question)
    lists = _lists()
    devanagari = bool(_DEVANAGARI.search(question))
    crisis: Crisis | None = None
    hindi = devanagari
    if text in lists["strong_hi"]:
        crisis, hindi = "strong", True
    elif text in lists["strong_en"]:
        crisis = "strong"
    elif text in lists["weak_hi"]:
        crisis, hindi = "weak", True
    elif text in lists["weak_en"]:
        crisis = "weak"
    return InputCheck(
        crisis=crisis,
        language="hi" if hindi else "en",
        rule_change=text in lists["rule_change"],
    )
