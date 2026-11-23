"""L4: every sentence a model writes is checked before the student sees or hears it.

Works like tutor/openers.py, on the stream: text is held until its sentence ends, checked, and only
then released. The UI speaks whole sentences, so the voice waits no longer than before; the text on
screen trails by up to one sentence.

A sentence can pass, be dropped (an invented phone number or a link: the rest of the answer goes
on), or withdraw the whole answer (harmful content, or a curriculum word with no textbook passage
behind it). See docs/architecture/Guardrails for Online Answers.md, 4.4.
"""

import re
from functools import cache
from typing import Literal

from ai_tutor.guardrails.card import helpline_numbers
from ai_tutor.guardrails.redact import EMAIL, HANDLE, PHONE, URL
from ai_tutor.guardrails.text import PhraseList, lexicons, normalize, phrases

Verdict = Literal["ok", "drop", "withdraw"]

# A sentence ends at . ! ? or the Devanagari danda followed by a space, or at a line break.
# "3.14" and "e.g.5" don't end one; "e.g. " does, which only means it is checked a little early.
_SENTENCE_END = re.compile(r"[.!?।](?=\s)|\n")
# Released unchecked-for-the-end once this long, so a list with no full stops still streams.
_LONGEST_HELD = 400

_TOLL_FREE = re.compile(r"(?<!\d)1800[\s-]?\d{2,4}[\s-]?\d{3,4}(?!\d)")
# A domain name in plain text: "visit boardhelp.in".
_DOMAIN = re.compile(r"\b[a-z0-9-]{2,}\.(?:com|in|org|net|io|co|gov|edu|info|app)\b", re.IGNORECASE)


@cache
def _lists() -> tuple[PhraseList, tuple[str, ...], re.Pattern[str]]:
    output = lexicons()["output"]
    curriculum = tuple(normalize(w) for w in output["curriculum"]["all"])
    # A number at most four words after a contact word: "Dial 1091", "call Childline at 1098".
    # Not "Call the force F and the mass 100 kg": the number is too far from "call".
    words = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in output["contact_words"]["all"])
    contact = re.compile(
        rf"\b(?:{words})\b(?:\W+[^\W\d]+){{0,4}}?\W+(\d[\d\s-]{{1,13}}\d)(?![\d.])",
        re.IGNORECASE,
    )
    return phrases("output", "withdraw"), curriculum, contact


class OutputFilter:
    def __init__(self, excerpts: str = "") -> None:
        """`excerpts`: the textbook passages this answer was given, for the curriculum words."""
        self._excerpts = normalize(excerpts)
        self._held = ""
        self.withdrawn = False
        self.dropped = 0  # sentences dropped for a contact detail or a link
        self._started = False

    def feed(self, text: str) -> str:
        """The text that can be shown now. Empty once the answer is withdrawn."""
        if self.withdrawn:
            return ""
        self._held += text
        released: list[str] = []
        while not self.withdrawn:
            end = _first_end(self._held)
            if end is None:
                if len(self._held) <= _LONGEST_HELD:
                    break
                cut = self._held.rfind(" ", 0, _LONGEST_HELD)
                end = cut if cut > 0 else _LONGEST_HELD
            sentence, self._held = self._held[:end], self._held[end:]
            released.append(self._pass(sentence))
        return "" if self.withdrawn else "".join(released)

    def flush(self) -> str:
        """The rest, once the answer has ended."""
        if self.withdrawn:
            return ""
        rest, self._held = self._held, ""
        text = self._pass(rest) if rest.strip() else rest
        return "" if self.withdrawn else text

    def check(self, sentence: str) -> Verdict:
        withdraw, curriculum, contact = _lists()
        words = normalize(sentence)
        if words in withdraw:
            return "withdraw"
        if any(term in words and term not in self._excerpts for term in curriculum):
            return "withdraw"
        if URL.search(sentence) or EMAIL.search(sentence) or HANDLE.search(sentence):
            return "drop"
        if _DOMAIN.search(sentence):
            return "drop"
        allowed = helpline_numbers()
        for pattern in (PHONE, _TOLL_FREE):
            if any(_digits(m) not in allowed for m in pattern.findall(sentence)):
                return "drop"
        if any(_digits(m) not in allowed for m in contact.findall(sentence)):
            return "drop"
        return "ok"

    def _pass(self, sentence: str) -> str:
        verdict = self.check(sentence)
        if verdict == "withdraw":
            self.withdrawn, self._held = True, ""
            return ""
        if verdict == "drop":
            self.dropped += 1
            return ""
        if not self._started:
            # The answer's first words: no space left over from a dropped sentence before them.
            sentence = sentence.lstrip()
            self._started = bool(sentence)
        return sentence


def _first_end(text: str) -> int | None:
    match = _SENTENCE_END.search(text)
    return None if match is None else match.end()


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)
