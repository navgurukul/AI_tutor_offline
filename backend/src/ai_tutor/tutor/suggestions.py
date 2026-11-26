"""What to ask next: one or two short questions under an answer, which the student can tap.

After "What is force?" the app shows, say, "What are the types of force?" and "What is
friction?"; a tap sends it as the next question. They are written online only, by DeepSeek, in a
short call of their own once the answer is done, so the answer's prompt, its spoken text and its
practice question are untouched. Offline there are none: the laptop's model is never asked.
Made once per turn and kept in memory, as the practice answer keys are (tutor/practice.py).
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Sequence

from ai_tutor.common.logs import log_event
from ai_tutor.llm import ChatModel
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.passages import _stems
from ai_tutor.tutor.practice import _ask_json, _text

logger = logging.getLogger(__name__)

MAX_SUGGESTIONS = 2
_MAX_WORDS = 12
_MAX_PAGE_CHARS = 1500

_SUGGEST = """You suggest what a Class {grade} student in India could ask their tutor next, \
after the question and answer below. Follow the CBSE / NCERT syllabus for that class.

Write {count} short questions the student might tap to keep learning:
- each one the natural next step from this answer: a closely related idea, a type or part of \
it, or where it is used ("What are the types of force?", "What is friction?");
- in the student's own voice, in simple words, at most {words} words, ending with "?";
- not the question already asked, not a practice question, and not about something the answer \
did not lead to;
- different from each other.

Reply with JSON only: {{"questions": ["...", "..."]}}"""


class SuggestionService:
    def __init__(self, chat: ChatModel, *, cached_turns: int = 200) -> None:
        self._chat = chat
        self._cached_turns = cached_turns
        self._made: OrderedDict[str, asyncio.Task[tuple[str, ...] | None]] = OrderedDict()

    async def suggest(
        self,
        turn_id: str,
        question: str,
        answer: str,
        passages: Sequence[Passage],
        class_level: int,
    ) -> tuple[str, ...]:
        """Up to two questions to ask next; () offline or when none came back usable. A call
        that fails, or is made offline, is tried again the next time the app asks."""
        task = self._made.get(turn_id)
        if task is None:
            task = asyncio.ensure_future(self._make(question, answer, passages, class_level))
            self._made[turn_id] = task
            while len(self._made) > self._cached_turns:
                self._made.popitem(last=False)
        self._made.move_to_end(turn_id)
        made = await asyncio.shield(task)
        if made is None:
            if self._made.get(turn_id) is task:
                del self._made[turn_id]
            return ()
        return made

    async def _make(
        self, question: str, answer: str, passages: Sequence[Passage], class_level: int
    ) -> tuple[str, ...] | None:
        """The questions; None when they may come next time (offline, or the call failed)."""
        online = getattr(self._chat, "online_model", None)
        model = await online() if online is not None else None
        if model is None:
            return None
        system = _SUGGEST.format(grade=class_level, count=MAX_SUGGESTIONS, words=_MAX_WORDS)
        try:
            reply = await _ask_json(model, system, _context(question, answer, passages), 120)
        except Exception as error:
            log_event(
                logger, "suggestions.failed", reason=type(error).__name__, level=logging.WARNING
            )
            return None
        made = usable(reply.get("questions") if reply else None, question)
        log_event(logger, "suggestions.made", count=len(made))
        return made


def usable(value: object, asked: str) -> tuple[str, ...]:
    """The questions worth showing, at most two: short, asking something, and neither the
    question already asked nor a repeat of the one before."""
    if not isinstance(value, list):
        return ()
    asked_words = _stems(asked)
    kept: list[str] = []
    seen: list[frozenset[str]] = []
    for item in value:
        text = _text(item)
        if not text:
            continue
        text = text.strip(" \"'*-")
        if not text.endswith("?") or not 1 < len(text.split()) <= _MAX_WORDS:
            continue
        words = frozenset(_stems(text))
        if not words or words == asked_words or words in seen:
            continue
        kept.append(text)
        seen.append(words)
        if len(kept) == MAX_SUGGESTIONS:
            break
    return tuple(kept)


def _context(question: str, answer: str, passages: Sequence[Passage]) -> str:
    pages = "\n\n".join(p.text for p in passages)[:_MAX_PAGE_CHARS]
    return (
        f"Textbook excerpts:\n{pages or '(none)'}\n\nThe student asked:\n{question}"
        f"\n\nThe tutor answered:\n{answer}"
    )
