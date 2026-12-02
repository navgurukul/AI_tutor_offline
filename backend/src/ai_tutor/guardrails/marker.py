"""The support marker: a model's way to say the student may need help (Guardrails, 4.4).

The crisis lists (checks.py) only find the words they list, and a student can describe distress
in words no list has. So the online prompts ask DeepSeek to start its reply with SUPPORT_MARKER
when the student's message shows they may be unsafe or in deep distress (the laptop's 2B model
never wrote it, so poc-v1 doesn't ask). Code strips the marker from every model's text, wherever
it comes, so the student never sees or hears it, and shows the support card as soon as it is
read, above a reply that answers only how the student feels (no lesson then).

The two checks are independent, and either one shows the card. The model can add the card, never
hold it back: a listed phrase still gets the card with no model asked.
"""

import re

SUPPORT_MARKER = "<<<SUPPORT>>>"

# The marker as a model may write it: two or more "<", any case, spaces inside, bold or code
# marks around it, and the spaces and line break after it.
_MARKER = re.compile(r"[*_`]*<{2,}[ \t]*SUPPORT[ \t]*>*[*_`]*[ \t\r]*\n?", re.IGNORECASE)
# What, at the end of the text so far, could still become the marker as more arrives: "**",
# "<", "<<<SUP", or a whole marker that more ">" or its line break may still follow.
_PARTIAL = re.compile(
    r"[*_`]*(?:<+[ \t]*(?:S(?:U(?:P(?:P(?:O(?:R(?:T[ \t]*>*[*_`]*[ \t\r]*)?)?)?)?)?)?)?)?$",
    re.IGNORECASE,
)


class SupportMarker:
    """Feed it the model's text as it streams; each call returns the text without the marker.

    Only a possible marker at the end is held back, so an answer without one ("a < b") streams
    as it comes."""

    def __init__(self) -> None:
        self._held = ""
        self.found = False  # the model wrote the marker

    def feed(self, text: str) -> str:
        held = self._held + text
        released: list[str] = []
        # A marker that ends where the text ends is held: more of it may follow.
        while (marker := _MARKER.search(held)) and marker.end() < len(held):
            self.found = True
            released.append(held[: marker.start()])
            held = held[marker.end() :]
        partial = _PARTIAL.search(held)
        cut = partial.start() if partial else len(held)
        released.append(held[:cut])
        self._held = held[cut:]
        return "".join(released)

    def flush(self) -> str:
        """What is still held back when the answer ends."""
        held, self._held = self._held, ""
        text, markers = _MARKER.subn("", held)
        self.found = self.found or markers > 0
        return text
