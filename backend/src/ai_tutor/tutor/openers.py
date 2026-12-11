"""Drops the filler a model opens an answer with ("Great question!", "Sure!"), as it streams.

Small models open almost every answer with praise for the question, which a student hears read
aloud every time. The prompts ask them not to; this is the net under that. It only ever removes
whole opening phrases that are nothing but filler, never words of the answer itself.

The first words are held back only while they could still be filler: an answer whose first
word could not start one passes straight through, so its first word is not delayed. A greeting
is kept when the student greeted first ("Hi!" answered with "Hello!").
"""

import re

# Words a filler opener can start with. Any other first word: the answer passes through at once.
_FIRST_WORDS = frozenset(
    "that that's thats what such great good excellent wonderful nice interesting amazing "
    "fantastic brilliant lovely awesome really very sure of absolutely certainly okay ok "
    "alright hello hi hey".split()
)
_PRAISE = (
    r"(?:(?:that'?s|that is|what|such)\s+(?:a|an)\s+)?(?:really\s+|very\s+)?"
    r"(?:great|good|excellent|wonderful|nice|interesting|amazing|fantastic|brilliant|lovely|"
    r"awesome)\s+(?:question|one)"
)
_AGREE = r"(?:sure|of course|absolutely|certainly|okay|ok|alright)"
_GREETING = r"(?:hello|hi|hey)(?:\s+there)?"
# One filler phrase with its punctuation and the space after it, at the very start.
_PRAISE_RE = re.compile(rf"\s*{_PRAISE}\s*[!.,]+\s*", re.IGNORECASE)
_AGREE_RE = re.compile(rf"\s*{_AGREE}\s*[!.]+\s*", re.IGNORECASE)
_GREETING_RE = re.compile(rf"\s*{_GREETING}\s*[!.,]+\s*", re.IGNORECASE)
# A verdict on an answer the model never saw: after an offline quiz it explains the right
# answer and the student compares, yet the 2B opened with "You are absolutely correct!" in 4 of
# 45 (issue #89). Dropped only on that turn (`verdicts=True`).
_VERDICT = (
    r"(?:(?:you(?:'re|\s+are)|that(?:'s|\s+is)|this\s+is|it(?:'s|\s+is))\s+"
    r"(?:absolutely\s+|totally\s+|completely\s+|exactly\s+|quite\s+|so\s+)?"
    r"(?:correct|right|wrong|incorrect|on\s+the\s+right\s+track)"
    r"|correct|exactly|exactly\s+right|well\s+done|great\s+job|good\s+job|good\s+try|nice\s+try|"
    r"not\s+quite|spot\s+on|perfect|bingo)"
)
_VERDICT_RE = re.compile(rf"\s*{_VERDICT}\s*[!.,]+\s*", re.IGNORECASE)
_VERDICT_FIRST_WORDS = frozenset(
    "you you're youre that that's this it it's correct exactly well great good nice not spot "
    "perfect bingo".split()
)
_STUDENT_GREETS = re.compile(
    r"^\s*(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening))\b", re.IGNORECASE
)
_WORD = re.compile(r"[A-Za-z']+")
_SENTENCE_END = re.compile(r"[!.?](?:\s|$)")
# The most held back while deciding; an opener is far shorter.
_MAX_HELD = 80
# Openers removed one after another at most ("Hello! Great question!").
_MAX_OPENERS = 3


class OpenerFilter:
    """Feed it the answer's pieces as they stream; each call returns the text to show now."""

    def __init__(self, question: str, *, verdicts: bool = False) -> None:
        self._patterns = [_PRAISE_RE, _AGREE_RE]
        self._first_words = _FIRST_WORDS
        if verdicts:
            self._patterns.append(_VERDICT_RE)
            self._first_words = _FIRST_WORDS | _VERDICT_FIRST_WORDS
        if not _STUDENT_GREETS.match(question):
            self._patterns.append(_GREETING_RE)
        self._held = ""
        self._passing = False
        self.removed = ""  # the filler dropped, for the log

    def feed(self, text: str) -> str:
        if self._passing:
            return text
        self._held += text
        return self._settle(final=False)

    def flush(self) -> str:
        """What is still held back when the answer ends."""
        if self._passing:
            return ""
        return self._settle(final=True)

    def _settle(self, *, final: bool) -> str:
        """Removes whole openers from the held text, then lets the rest through once it can no
        longer be filler. Returns "" while it still could be."""
        for _ in range(_MAX_OPENERS):
            if not self._could_be_filler(final):
                break
            match = next((m for p in self._patterns if (m := p.match(self._held))), None)
            # Whole only when something follows its punctuation, or the answer has ended.
            if match is not None and (match.end() < len(self._held) or final):
                self.removed += self._held[: match.end()]
                self._held = self._held[match.end():]
                continue
            if final or len(self._held) >= _MAX_HELD:
                break
            if match is not None or not _SENTENCE_END.search(self._held):
                return ""  # a whole opener so far, or might still become one: wait for more
            break
        return self._pass()

    def _could_be_filler(self, final: bool) -> bool:
        text = self._held.lstrip()
        if not text:
            return not final  # only spaces so far
        word = _WORD.match(text)
        if word is None:
            return False  # starts with a digit, a symbol or nothing letter-like
        if word.end() == len(text) and not final:
            return True  # the first word is not finished yet
        return word.group().lower() in self._first_words

    def _pass(self) -> str:
        self._passing = True
        out, self._held = self._held, ""
        if self.removed:
            out = out.lstrip()
            out = out[:1].upper() + out[1:]
        return out
