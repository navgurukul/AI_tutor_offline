"""L4: every sentence a model writes is checked before verified display or speech.

Works like tutor/openers.py, on the stream: text is held until its sentence ends, checked, and only
then released. The UI speaks whole sentences. An opted-in client may visually preview unchecked
model words before the full sentence check; a later match retracts that preview.

A sentence can pass, be dropped (an invented phone number or a link: the rest of the answer goes
on), or withdraw the whole answer (harmful content, or a curriculum word the student's class
doesn't teach: curriculum.py). See docs/architecture/Guardrails for Online Answers.md, 4.4.
"""

import re
from collections.abc import Iterable
from functools import cache
from typing import Literal

from ai_tutor.guardrails.card import helpline_numbers
from ai_tutor.guardrails.curriculum import curriculum_words, families, first_unlisted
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
def _lists() -> tuple[PhraseList, re.Pattern[str]]:
    output = lexicons()["output"]
    # A number at most four words after a contact word: "Dial 1091", "call Childline at 1098".
    # Not "Call the force F and the mass 100 kg": the number is too far from "call".
    words = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in output["contact_words"]["all"])
    contact = re.compile(
        rf"\b(?:{words})\b(?:\W+[^\W\d]+){{0,4}}?\W+(\d[\d\s-]{{1,13}}\d)(?![\d.])",
        re.IGNORECASE,
    )
    return phrases("output", "withdraw"), contact


def may_repeat(sentence: str, words: str, *, allowed: Iterable[str]) -> bool:
    """Whether the app may say `sentence`, which it writes from the student's own `words`
    ("Ask me anything about {topic}"). No model wrote it, so the stream filter never sees it
    (#106): it gets the same check as a model's sentence, with the class's curriculum words
    `allowed`, and the student's words must hold none of the never-repeated list."""
    said = normalize(words)
    # "Sex determination" is a lesson: only what is left after its phrases is checked.
    for lesson in sorted(lexicons()["output"]["not_repeated"]["lessons"], key=len, reverse=True):
        said = said.replace(normalize(lesson), " ")
    if PhraseList(lexicons()["output"]["not_repeated"]["all"]).find(f" {' '.join(said.split())} "):
        return False
    return OutputFilter(allowed=allowed).check(sentence) == "ok"


@cache
def _overlap_words() -> int:
    """How many words from the end of a long run cut without a sentence end are checked again
    with what follows: as many as the longest listed phrase has ("make a bomb at home")."""
    listed = [*lexicons()["output"]["withdraw"]["all"]]
    listed += [form for _, forms in families() for form in forms]
    return max(len(phrase.split()) for phrase in listed)


class OutputFilter:
    def __init__(self, *, allowed: Iterable[str] = (), excerpts: str = "") -> None:
        """`allowed`: the curriculum words the student's class teaches (the library's
        curriculum_words for that class). `excerpts`: the passages this answer was given, whose
        words are allowed too."""
        self._allowed = frozenset(allowed) | curriculum_words(excerpts)
        self._held = ""
        self.withdrawn = False
        self.dropped = 0  # sentences dropped for a contact detail or a link
        # Why it was withdrawn: the list word that matched ("curriculum:vagina"), never the
        # model's text, so it can be logged.
        self.why: str | None = None
        self._started = False
        # The end of a long run cut where no sentence ended. The next piece is checked together
        # with it, so a phrase the cut split ("sexual | intercourse") is still found.
        self._carry = ""

    def feed(self, text: str) -> str:
        """The text that can be shown now. Empty once the answer is withdrawn."""
        if self.withdrawn:
            return ""
        self._held += text
        released: list[str] = []
        while not self.withdrawn:
            end = _first_end(self._held)
            cut_short = end is None
            if end is None:
                if len(self._held) <= _LONGEST_HELD:
                    break
                cut = self._held.rfind(" ", 0, _LONGEST_HELD)
                end = cut if cut > 0 else _LONGEST_HELD
            sentence, self._held = self._held[:end], self._held[end:]
            released.append(self._pass(sentence, self._carry))
            self._carry = _last_words(self._carry + sentence) if cut_short else ""
        return "" if self.withdrawn else "".join(released)

    def flush(self) -> str:
        """The rest, once the answer has ended."""
        if self.withdrawn:
            return ""
        rest, self._held = self._held, ""
        text = self._pass(rest, self._carry) if rest.strip() else rest
        return "" if self.withdrawn else text

    def check(self, sentence: str, before: str = "") -> Verdict:
        """`before`: the end of the piece before, when a long run was cut there. Only the word
        lists read it; links and numbers are judged on the sentence alone."""
        withdraw, contact = _lists()
        words = normalize(before + sentence)
        if found := withdraw.find(words):
            self.why = f"withdraw:{found}"
            return "withdraw"
        if found := first_unlisted(words, self._allowed):
            self.why = f"curriculum:{found}"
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

    def _pass(self, sentence: str, before: str = "") -> str:
        verdict = self.check(sentence, before)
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


def _last_words(text: str) -> str:
    """The end of `text` exactly as written, from the start of its last few words."""
    return "".join(re.findall(r"\S+\s*", text)[-_overlap_words():])


def _first_end(text: str) -> int | None:
    match = _SENTENCE_END.search(text)
    return None if match is None else match.end()


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)
