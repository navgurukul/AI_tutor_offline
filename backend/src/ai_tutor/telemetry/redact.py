"""Stack traces for lines tied to a turn: where it failed and the exception's class, never its message.

An exception message can hold the text that caused it (a validation error quoting the input, a
JSON error quoting the model's answer). On a turn that text is the student's, so it must not reach a
log file. The frames (file, line, function, source line of our own code) are kept.
"""

import traceback
from types import TracebackType

ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None]


def format_without_messages(exc_info: ExcInfo | tuple[None, None, None] | BaseException) -> str:
    exc = exc_info if isinstance(exc_info, BaseException) else exc_info[1]
    if exc is None:
        return ""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    parts = []
    for item in reversed(chain):  # the root cause first, as Python prints it
        frames = "".join(traceback.format_list(traceback.extract_tb(item.__traceback__)))
        parts.append(f"Traceback (most recent call last):\n{frames}{type(item).__qualname__}")
    return "\n\nThe above exception led to:\n\n".join(parts)
