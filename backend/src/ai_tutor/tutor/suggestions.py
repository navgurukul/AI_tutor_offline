"""What to ask next: one or two short questions under an answer, which the student can tap.

After "What is force?" the app shows, say, "What are the types of force?" and "What is
friction?"; a tap sends it as the next question. They are written online only, by DeepSeek, in a
short call of their own once the answer is done, so the answer's prompt, its spoken text and its
practice question are untouched. Offline there are none: the laptop's model is never asked.

Every one is about the textbook: DeepSeek is asked for ideas the turn's pages cover, and code
then searches the books for each, as a turn would, in the student's class and subject. Only a
question that finds a textbook page is shown, so a tap never ends in "not in your books".
Made once per turn and kept in memory, as the practice answer keys are (tutor/practice.py).
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Sequence

from ai_tutor.common.logs import log_event
from ai_tutor.guardrails import Redactor, computer_name, stated_names
from ai_tutor.llm import ChatModel
from ai_tutor.rag.ports import KnowledgeBase, Passage, RetrievalQuery
from ai_tutor.tutor.passages import _stems
from ai_tutor.tutor.practice import _ask_json, _text

logger = logging.getLogger(__name__)

MAX_SUGGESTIONS = 2
# Asked for more than are shown, so two are left once those the books do not cover are out.
_CANDIDATES = 4
_MAX_WORDS = 12
_MAX_PAGE_CHARS = 1500

_SUGGEST = """You suggest what a Class {grade} student in India could ask their tutor next, \
after the question and answer below. Follow the CBSE / NCERT syllabus for that class.

Write {count} short questions the student might tap to keep learning:
- each one the natural next step from this answer: a closely related idea, a type or part of \
it, or where it is used ("What are the types of force?", "What is friction?");
- only about ideas the textbook excerpts name or explain, so the textbook can answer it; never \
one the excerpts do not cover;
- in the student's own voice, in simple words, at most {words} words, ending with "?";
- not the question already asked, not a practice question, and not about something the answer \
did not lead to;
- different from each other.

If the student's message is about their feelings, worries or life rather than a school topic \
(being nervous about a test, feeling alone), suggest nothing: reply {{"questions": []}}.

Reply with JSON only, best first: {{"questions": ["...", "..."]}}"""


class SuggestionService:
    def __init__(
        self, chat: ChatModel, knowledge: KnowledgeBase, *, cached_turns: int = 200
    ) -> None:
        self._chat = chat
        self._knowledge = knowledge
        self._cached_turns = cached_turns
        self._made: OrderedDict[str, asyncio.Task[tuple[str, ...] | None]] = OrderedDict()
        # Replaced, with any name the student gives, in everything sent to the online model.
        self._computer_name = computer_name()

    async def suggest(
        self,
        turn_id: str,
        question: str,
        answer: str,
        passages: Sequence[Passage],
        class_level: int,
        subject: str | None,
        asked: Sequence[str] = (),
    ) -> tuple[str, ...]:
        """Up to two questions to ask next; () offline or when none came back usable. A call
        that fails, or is made offline, is tried again the next time the app asks. `asked`: the
        chat's questions up to this one, for any name the student gave in them."""
        task = self._made.get(turn_id)
        if task is None:
            task = asyncio.ensure_future(
                self._make(question, answer, passages, class_level, subject, asked)
            )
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
        self,
        question: str,
        answer: str,
        passages: Sequence[Passage],
        class_level: int,
        subject: str | None,
        asked: Sequence[str],
    ) -> tuple[str, ...] | None:
        """The questions; None when they may come next time (offline, or the call failed)."""
        online = getattr(self._chat, "online_model", None)
        model = await online() if online is not None else None
        if model is None:
            return None
        system = _SUGGEST.format(grade=class_level, count=_CANDIDATES, words=_MAX_WORDS)
        # L1, as in the answer's own prompt: the question is sent with personal details replaced,
        # and so is the answer, which the laptop's model may have written from the question as
        # typed. Names: the laptop's, and any the student gave in this chat ("my name is Amit").
        redact = Redactor([self._computer_name, *stated_names(*asked)])
        context = _context(redact(question).text, redact(answer).text, passages)
        try:
            reply = await _ask_json(model, system, context, 120)
        except Exception as error:
            log_event(
                logger, "suggestions.failed", reason=type(error).__name__, level=logging.WARNING
            )
            return None
        written = usable(reply.get("questions") if reply else None, question, _CANDIDATES)
        covered = await asyncio.gather(
            *(self._in_books(text, class_level, subject) for text in written)
        )
        made = tuple(text for text, ok in zip(written, covered, strict=True) if ok)
        log_event(
            logger, "suggestions.made", count=len(made[:MAX_SUGGESTIONS]),
            written=len(written), not_in_books=len(written) - len(made),
        )
        return made[:MAX_SUGGESTIONS]

    async def _in_books(self, text: str, class_level: int, subject: str | None) -> bool:
        """The question finds a textbook page, searched as a turn would search it."""
        try:
            found = await self._knowledge.retrieve(RetrievalQuery(text, class_level, subject))
        except Exception as error:
            log_event(
                logger, "suggestions.search_failed", reason=type(error).__name__,
                level=logging.WARNING,
            )
            return False
        return bool(found.passages)


def usable(value: object, asked: str, limit: int = MAX_SUGGESTIONS) -> tuple[str, ...]:
    """The questions worth showing, at most `limit`: short, asking something, and neither the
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
        if len(kept) == limit:
            break
    return tuple(kept)


def _context(question: str, answer: str, passages: Sequence[Passage]) -> str:
    pages = "\n\n".join(p.text for p in passages)[:_MAX_PAGE_CHARS]
    return (
        f"Textbook excerpts:\n{pages or '(none)'}\n\nThe student asked:\n{question}"
        f"\n\nThe tutor answered:\n{answer}"
    )
