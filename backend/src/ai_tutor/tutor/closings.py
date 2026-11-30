"""Drops a closing offer that repeats the previous reply's, as the answer streams.

The prompt says never to end with the same offer or question as the previous reply, and DeepSeek
still did: two follow-ups in a row ended "Would you like to see how one derived unit, like the
newton, is built from the base units?" and "Would you like to try building one derived unit,
like the newton, from the base units?" (30 Nov 2026). This is the net under that rule.

Only a last sentence that starts like an offer or a check-in ("Would you like", "Can you",
"Shall we") is held back, from its first words to the end of the answer; any other sentence
streams a few words behind. Text that follows it means it was not the last, and it goes on.
"""

import re

from ai_tutor.tutor.passages import _stems

# How an offer or a check-in question starts.
_STARTERS = (
    "would you", "do you want", "shall we", "shall i", "should we", "should i", "want me",
    "want to", "can you", "could you", "how about", "are you ready", "ready to", "ready for",
    "let me know", "tell me if",
)
_STARTER = re.compile(
    r"(?:" + "|".join(s.replace(" ", r"\s+") for s in _STARTERS) + r")\b", re.IGNORECASE
)
# Where a sentence ends and the next starts: after . ! ? (and a closing quote or bracket), or
# at a new line. Only when more text follows, so the answer's trailing spaces stay with it.
_BOUNDARY = re.compile(r"(?:[.!?][\"'”’)\]]*[ \t]+|\n\s*)(?=\S)")
# The last sentence of a whole answer.
_LAST_SENTENCE = re.compile(r"(?:^|[.!?][\"'”’)\]]*\s+|\n)([^\n]*?\?)\s*$")
# Words two offers must share, and the share of the shorter one's words, to be the same offer.
_MIN_SHARED = 2
_SAME = 0.6


def closing_question(answer: str) -> str | None:
    """The offer or check-in question an answer ends with; None when it ends otherwise."""
    found = _LAST_SENTENCE.search(answer.strip())
    if found is None:
        return None
    sentence = found.group(1).strip()
    return sentence if _STARTER.match(sentence) else None


# The words of asking, which every offer shares: only what is offered is compared.
_ASKING = _stems(
    " ".join(_STARTERS) + " like try see another next more some show build make"
)


def same_offer(one: str, other: str) -> bool:
    """Whether two closing questions offer the same thing, in other words or the same."""
    if " ".join(one.lower().split()) == " ".join(other.lower().split()):
        return True
    a, b = _stems(one) - _ASKING, _stems(other) - _ASKING
    shared = len(a & b)
    return shared >= _MIN_SHARED and shared >= _SAME * min(len(a), len(b))


class ClosingFilter:
    """Feed it the answer's pieces as they stream; each call returns the text to show now."""

    def __init__(self, previous_answer: str | None) -> None:
        self._previous = closing_question(previous_answer) if previous_answer else None
        self._held = ""
        self._mid_sentence = False  # the text shown so far stops inside a sentence
        self.removed = ""  # the repeated offer dropped, for the log

    def feed(self, text: str) -> str:
        if self._previous is None:
            return text
        self._held += text
        return self._settle()

    def flush(self) -> str:
        """What is still held back when the answer ends: the last sentence, unless it repeats
        the previous reply's closing offer."""
        if self._previous is None:
            return ""
        held, self._held = self._held, ""
        last = held.strip()
        if last.endswith("?") and _STARTER.match(last) and same_offer(last, self._previous):
            self.removed = last
            return ""
        return held

    def _settle(self) -> str:
        out = ""
        boundaries = list(_BOUNDARY.finditer(self._held))
        if boundaries:
            # Every sentence before the last one is not the closing: it goes on.
            # The space before it stays held with it, so a dropped offer leaves no blank line.
            cut = boundaries[-1].end()
            out = self._held[:cut].rstrip()
            self._held = self._held[len(out):]
            self._mid_sentence = False
        if self._mid_sentence:
            # Its trailing space stays held: a closing offer may come next.
            shown = self._held.rstrip()
            out, self._held = out + shown, self._held[len(shown):]
            return out
        start = self._held.lstrip().lower()
        if not start or _STARTER.match(start) or _could_start(start):
            return out  # it may be the closing offer: wait for more
        self._mid_sentence = True
        out, self._held = out + self._held, ""
        return out


def _could_start(text: str) -> bool:
    """The sentence's first words so far could still become an offer's start."""
    words = " ".join(text.split())
    return any(starter.startswith(words) for starter in _STARTERS)
