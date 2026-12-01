"""Drops a label the model puts before its real case ("A real case: in a copper wire…"), as
the answer streams.

The prompt asks for the real case written naturally, "never under a label such as 'A real
case:'", and DeepSeek still wrote one (30 Nov and 1 Dec 2026). Only the label goes; the sentence
after it stays, with its first letter made a capital.

A label can only start a paragraph, so only the text after the last line break is held back,
and only while it is short enough to still become one; everything else streams at once.
"""

import re

_LABEL = re.compile(
    r"(?P<start>^|\n)(?P<indent>[ \t]*)[*_]*(?:an?\s+)?real(?:[- ]life|[- ]world)?\s+"
    r"(?:case|example)[*_]*\s*:[*_]*[ \t]*(?P<first>[^\s*_])",
    re.IGNORECASE,
)
# A label is shorter than this; a paragraph start this long without one is let through.
_HOLD = 32


_STARTS = ("a real", "an real", "real")


def _could_be_label(tail: str, at_line_start: bool) -> bool:
    """`tail`, a paragraph's start so far, could still become a label."""
    if not at_line_start:
        return False
    start = re.sub(r"^[ \t*_]+", "", tail).lower()
    return any(s.startswith(start) or start.startswith(s) for s in _STARTS)


class LabelFilter:
    """Feed it the answer's pieces as they stream; each call returns the text to show now."""

    def __init__(self) -> None:
        self._held = ""
        self._line_start = True  # the held text starts a paragraph
        self.removed = ""  # the labels dropped, for the log

    def feed(self, text: str) -> str:
        self._held = self._strip(self._held + text)
        line = self._held.rfind("\n")
        tail = self._held[line + 1 :]
        if len(tail) >= _HOLD or not _could_be_label(tail, self._line_start or line >= 0):
            out, self._held = self._held, ""
            self._line_start = False  # what comes next continues this line
        else:
            out, self._held = self._held[: line + 1], tail
            self._line_start = self._line_start if line < 0 else True
        return out

    def flush(self) -> str:
        out, self._held = self._strip(self._held), ""
        return out

    def _strip(self, text: str) -> str:
        def drop(found: re.Match[str]) -> str:
            if found.start() == 0 and not found.group("start") and not self._line_start:
                return found.group(0)  # mid-line: "…the real case: …" is no label
            self.removed += found.group(0)[: -1].strip() + " "
            return found.group("start") + found.group("indent") + found.group("first").upper()

        return _LABEL.sub(drop, text)
