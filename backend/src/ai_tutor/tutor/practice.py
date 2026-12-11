"""Your turn: the student answers the practice question an answer ends with.

A wrong verdict costs the app the student's trust, so there is no verdict unless code can prove
it, and never a negative one:

  right    only online, and only for a question with a short answer (a word, a number, a
           choice). DeepSeek writes the answer key from the turn's own textbook pages; the key
           is used only if its short answer is written in those pages and DeepSeek, asked again
           on its own, gives the same short answer. Code then finds that short answer in the
           student's reply; a reply that could say the opposite ("not the elephant", "cat or
           elephant") is not marked.
  none     everything else: open questions, no trusted key, a reply code cannot confirm, or
           offline. The student sees the right answer (the key's, or the tutor explains it in a
           turn of its own) and says themselves whether they had it.

No model marks a student's answer, and the laptop's model never writes a key. Keys are kept in
memory per turn; the student's attempts are stored (records.PracticeAttempt).
"""

import asyncio
import json
import logging
import re
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass

from ai_tutor.common.logs import log_event
from ai_tutor.guardrails import Redactor, computer_name, stated_names
from ai_tutor.llm import ChatMessage, ChatModel, ChatRequest, TextDelta
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.passages import _SENTENCE_END, _stems

logger = logging.getLogger(__name__)

_CALL_TIMEOUT_S = 15.0
_MAX_SHORT_ANSWER_WORDS = 4  # a key's short answer
_MAX_REPLY_WORDS = 6  # a student's reply code may mark right
# Words that can turn naming the answer into its opposite ("not the elephant"), name two
# choices at once ("cat or elephant"), or hedge: such a reply is never marked.
_UNSURE = re.compile(
    r"\b(?:not|no|never|nahi|nahin|isn't|isnt|doesn't|doesnt|don't|dont|or|neither|nor|"
    r"maybe|perhaps|both|but|except|than)\b",
    re.I,
)
# "Practice question:", "**Quick Practice Question:**" and the like, at the start of a line.
# Online, the question comes in the app block and code writes this heading itself, so the app
# finds it in the stored answer as before; the model writes one itself only offline.
_PRACTICE = re.compile(
    r"(?:^|\n)[ \t>*_#-]*(?:quick\s+)?practice\s+question\s*[:*_]*\s*:?[ \t*_]*", re.I
)
# What may stand before "Practice question" on its line.
_LINE_MARKS = re.compile(r"[ \t>*_#-]*")
# An answer a small model gives away after its question: "(Short answer: at rest)",
# "Answer: mass". Cut off, so the student never sees it.
_GIVEN_AWAY = re.compile(
    r"\s*[(\[]?\s*(?:short\s+|correct\s+|expected\s+)?answers?\s*[:=-].*$", re.I
)
# What a formula the answer was given away in leaves behind once it is cut: "\\[\\text{" of
# "\\[\\text{Answer:} \\text{Towards}\\]" (the 2B asked to quiz offline, 15 times in 45; #89).
_FORMULA_LEFT = re.compile(
    r"\s*(?:\\[\[(]|\${1,2})?\s*\\(?:text|textbf|mathrm)\s*\{\s*\**\s*$"
    r"|\s*(?:\\[\[(]|\${1,2})\s*\**\s*$"
)
# The app block an online answer ends with (deepseek-v2 app_block.txt): its marker, or, should
# the marker come out wrong, JSON that opens with one of its keys. Neither is ever in a sentence,
# so it is found wherever it is, and everything from it on is the app's, never the student's.
_APP_BLOCK = re.compile(
    r'<{2,}\s*APP\b|\{\s*"(?:practice_question|excerpts_used)"\s*:', re.IGNORECASE
)
# A code fence the model opened for the block: dropped with it.
_FENCE = re.compile(r"\s*`{3}[a-z]*\s*$", re.IGNORECASE)

_KEY = """You make the answer key for a practice question a tutor asked a Class {grade} student \
in India. Use only the textbook excerpts and the tutor's answer.

Reply with JSON only:
{{"answer": "the correct answer in one or two very simple sentences",
 "short_answer": "the one word, number or choice that answers it, written exactly as in the \
textbook excerpts, or null if the question needs an explanation",
 "hint": "one short hint that points to the idea to think about, without giving the answer"}}
If the excerpts and the tutor's answer cannot answer the question, reply {{"answer": null}}."""

_SOLVE = """Answer this practice question for a Class {grade} student in India, using only the \
textbook excerpts and the tutor's answer.

Reply with JSON only:
{{"short_answer": "the one word, number or choice that answers it, or null if it needs an \
explanation"}}"""


@dataclass(frozen=True)
class AnswerKey:
    answer: str  # the right answer, as the student is shown it
    short_answer: str | None  # set only when it is in the pages and was given twice
    hint: str | None = None  # never one that names the short answer


@dataclass(frozen=True)
class Hint:
    text: str
    passage: Passage | None  # the textbook page it is from; None: from the answer key


@dataclass(frozen=True)
class Marking:
    right: bool  # True only when code proved it; False is "no verdict", never "wrong"
    answer: str | None  # the right answer to show; None: the tutor explains it in a turn


def practice_question(answer: str) -> str | None:
    """The practice question an answer ends with, as the student reads it; None if it has none.

    It must be the answer's last paragraph, so a question quoted earlier is not taken for it.
    """
    found = list(_PRACTICE.finditer(answer))
    if not found:
        return None
    rest = answer[found[-1].end() :].strip()
    question = _GIVEN_AWAY.sub("", " ".join(rest.replace("*", "").split())).strip()
    if not question or "\n\n" in rest or len(question) > 400 or "?" not in question:
        return None
    return question


# How the history shows a practice question still waiting on the student's card. As the answer's
# last line, "Tell me more about this" was read as about it, and DeepSeek solved it (3 of 3,
# 1 Dec 2026: "11 + 12 = 23" while the card was open).
OPEN_PRACTICE = (
    "[On the student's practice card, not answered yet: {question} "
    "Do not answer it, explain it or hint at it.]"
)


def marked_open_practice(answer: str) -> str:
    """The answer as the history shows it while its practice question is still open: the
    question kept, so it is not asked again, but marked as the card's, not the lesson's."""
    question = practice_question(answer)
    if question is None:
        return answer
    start = list(_PRACTICE.finditer(answer))[-1].start()
    return f"{answer[:start].rstrip()}\n\n{OPEN_PRACTICE.format(question=question)}"


# A practice question that asks two things ("Which element is it, and what is its mass
# number?"): it has no one short answer, so the card could not take it. Two question marks, or a
# second question word joined on with "and" or "also".
_TWO_ASKS = re.compile(
    r"\?.*\?|\b(?:and|also)\s+(?:what|which|how|why|when|where|who|whose|name|state|give|"
    r"find|calculate|explain|write)\b",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class AppBlock:
    """What an online answer tells the app at its end, after the answer the student reads.
    Only what passed validation is here: a field the model left out or got wrong is empty."""

    practice_question: str | None = None  # as practice_question() would read it back
    excerpts_used: tuple[int, ...] = ()  # the excerpt numbers ([1], [2]) it says it used
    # Why a practice question it wrote was not kept, for the log: "two_asks".
    question_dropped: str | None = None
    # It gave excerpts_used as a list, so () means it used none, not that it did not say.
    excerpts_listed: bool = False


_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"[a-z]+")


def same_kind(question: str, previous: str) -> bool:
    """`question` is `previous` again with other numbers ("6 coulombs in 3 seconds", then "20
    coulombs in 5 seconds"): most of their words, numbers aside, are the same. DeepSeek did it
    3 of 3 times with the rule said and the earlier question in the history (1 Dec 2026). A
    real next step ("how much charge passes?") shares a third of its words or less."""
    words = [set(_WORD.findall(_NUMBER.sub("", text.lower()))) for text in (question, previous)]
    union = words[0] | words[1]
    return bool(union) and len(words[0] & words[1]) / len(union) >= 0.7


def read_app_block(text: str) -> AppBlock | None:
    """The app block from its marker on; None when it holds no JSON object. Never raises."""
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    asked = data.get("practice_question")
    # Read back the way the stored answer will be, so the app finds exactly this question.
    question = (
        practice_question(f"Practice question: {asked}") if isinstance(asked, str) else None
    )
    dropped = None
    if question is not None and _TWO_ASKS.search(question):
        question, dropped = None, "two_asks"
    used = data.get("excerpts_used")
    numbers = (
        {n for n in used if isinstance(n, int) and not isinstance(n, bool) and n > 0}
        if isinstance(used, list)
        else set()
    )
    return AppBlock(question, tuple(sorted(numbers)), dropped, isinstance(used, list))


def _up_to_question(held: str) -> tuple[str, str]:
    """A question the model wrote under its own heading, up to the line it ends on, and what
    it wrote after: the answer, given away ("Answer: towards the normal") or explained ("Here
    is why: …"; issue #89, 5 times in 45 when asked to quiz offline). A question with no "?"
    is kept whole."""
    lines = held.split("\n")
    for i, line in enumerate(lines):
        if "?" in line:
            return "\n".join(lines[: i + 1]), "\n".join(lines[i + 1 :])
    return held, ""


# In a reply that quizzes the student offline, the lines that give an answer away or offer
# options: "Answer: towards", "\\[ \\text{Answer: Towards} \\]", a formula line on its own, "B) It
# appears higher." (issue #89: 10 and 12 of 45 replies; MCQs are not asked, 19 Nov 2026).
_QUIZ_GIVEAWAY = re.compile(
    r"\banswers?\b\s*\**\s*[:=]"
    r"|^\s*(?:\\[\[(]|\${1,2})"
    r"|^\s*[-*>]*\s*\**\(?[A-Da-d][).:]\**\s",
    re.IGNORECASE,
)


_QUESTION_END = re.compile(r"\?[\s*_)\]]*$")
_LAST_QUESTION = re.compile(r"\?\**(?=[^?]*$)", re.DOTALL)


class QuizFilter:
    """What the student sees of a reply that quizzes them offline: each question as it comes,
    and nothing after the last one ("Think about it before you choose!", its answer). Lines
    between two questions stay, but for an answer given away or an option (A) … D)). A reply
    with no "?" at all is let through whole. Off (`on=False`): everything passes."""

    def __init__(self, *, on: bool) -> None:
        self._on = on
        self._newline = False  # the newline after the last question shown, not yet sent
        self._line = ""  # the line being written
        self._held: list[str] = []  # whole lines since the last question line
        self._asked = False
        self.removed: list[str] = []

    def feed(self, text: str) -> str:
        if not self._on:
            return text
        self._line += text
        *lines, self._line = self._line.split("\n")
        return "".join(self._take(line) for line in lines)

    def flush(self) -> str:
        if not self._on:
            return ""
        out = self._take(self._line) if self._line else ""
        self._line = ""
        if not self._asked:
            # No question line found ("Which of these is right:" then options): nothing to cut
            # it back to, but an answer or an option still goes ("(Answer: C)"; issue #89).
            kept = [line for line in self._held if not _QUIZ_GIVEAWAY.search(line)]
            self.removed += [line for line in self._held if _QUIZ_GIVEAWAY.search(line)]
            text = "\n".join(kept).rstrip()
            # A question with a hint after it on its line ("…free state? *(Iron and gold…)*"):
            # the reply ends on its last "?".
            if (end := _LAST_QUESTION.search(text)) is not None:
                self.removed.append(text[end.end() :].strip())
                text = text[: end.end()]
            out, self._held = out + text, []
        self.removed += [line for line in self._held if line.strip()]
        self._held = []
        return out

    def _take(self, line: str) -> str:
        # The answer on the question's own line ("…from the normal? Answer: towards"): the line
        # is cut after the "?" and kept as the question. Dropped whole, the reply was empty.
        if (found := _QUIZ_GIVEAWAY.search(line)) and (end := line.rfind("?", 0, found.start())) >= 0:
            closing = re.match(r"[*_]*", line[end + 1 :]).group(0)
            self.removed.append(line[end + 1 + len(closing) :].strip())
            line = line[: end + 1] + closing
        # A question line ends on its "?" ("Why? Because light slows down." explains).
        if not _QUESTION_END.search(line) or _QUIZ_GIVEAWAY.search(line):
            self._held.append(line)
            return ""
        kept = [held for held in self._held if not _QUIZ_GIVEAWAY.search(held)]
        self.removed += [held for held in self._held if _QUIZ_GIVEAWAY.search(held)]
        self._held = []
        out = ("\n" if self._newline else "") + "".join(f"{held}\n" for held in kept) + line
        self._asked = self._newline = True
        return out


class PracticeFilter:
    """What the student sees of an answer, as it streams.

    Online, an answer with a practice question ends with an app block ("<<<APP" and JSON): it
    is never shown, it is read at the end (`block`), and its practice question, when one is
    wanted and on topic, is added under a "Practice question:" heading code writes. Offline, a
    practice question the model wrote itself is held back until the answer ends, then let
    through without an answer it gave away after it ("(Short answer: at rest)"), or dropped.
    Everything else streams as it comes, a few words behind."""

    # Held back in case "Practice question:" or the app block starts across two chunks.
    _LOOKBEHIND = 40

    def __init__(
        self, *, cut: bool = True, about: frozenset[str] = frozenset(),
        previous: str | None = None, repeat_offer: str | None = None,
        quiz_about: frozenset[str] = frozenset(),
    ) -> None:
        # The chat's last practice question: one that only changes its numbers is dropped, and
        # the reply then ends with `repeat_offer` instead, when one is given.
        self._previous = previous
        self._repeat_offer = repeat_offer
        # Off for the turn that explains a practice question's answer: there the answer is the
        # point, and it must not be cut. The app block is still never shown.
        self._cut = cut
        # The topic's words (as passages._stems cuts them): a practice question with none of
        # them is about something else, and is dropped. Empty: every question is kept.
        self._about = about
        # For a question kept in the reply offline (`flush(inline=True)`): the words of the pages
        # too. A quiz has no explanation before its question to share a word with.
        self._quiz_about = quiz_about
        self._pending = ""
        self._tail: str | None = None  # the app block, from its marker on, once it starts
        # `_pending` starts where a line starts (the answer's start or just after a newline). The
        # filter streams all but its last 40 characters, so it usually starts mid-sentence, and
        # there `^` in _PRACTICE must not count: "…try the practice question?" is no heading.
        self._line_start = True
        self._said = ""  # what streamed before the question: the explanation it should test
        self._holding = False
        self.block: AppBlock | None = None  # the app block, read at the end; None: none valid
        self.had_block = False  # the answer had an app block, valid or not
        self.removed = ""  # what was cut, for the log
        self.dropped = False  # the practice question was not about the turn, or not wanted
        self.offline = False  # it was dropped because it was not wanted (offline, a follow-up)

    def feed(self, text: str) -> str:
        if self._tail is not None:
            self._tail += text
            return ""
        self._pending += text
        if self._holding:
            return ""  # the app block in held text is split off at the end
        if found := _APP_BLOCK.search(self._pending):
            self._pending, self._tail = (
                self._pending[: found.start()], self._pending[found.start() :]
            )
        found = _PRACTICE.search(self._pending) if self._cut else None
        at_line_start = self._line_start or self._pending.startswith("\n")
        if found and found.start() == 0 and not at_line_start:
            # Matched only at the buffer's start, which is mid-line: look on, where `^` cannot.
            found = _PRACTICE.search(self._pending, 1)
        if found:
            self._holding = True
            out, self._pending = self._pending[: found.start()], self._pending[found.start() :]
        else:
            cut = max(0, len(self._pending) - self._LOOKBEHIND)
            out, self._pending = self._pending[:cut], self._pending[cut:]
            if out:
                # Still at a line start if only a heading's marks ("**", "> ") follow the newline.
                was = self._line_start or "\n" in out
                line = out.rsplit("\n", 1)[-1]
                self._line_start = was and _LINE_MARKS.fullmatch(line) is not None
        self._said += out
        return out

    def flush(self, *, keep_question: bool = True, inline: bool = False) -> str:
        """The rest of the answer. `keep_question=False` drops its practice question, as when
        it is not wanted: offline, or in a follow-up. `inline`: offline, a student who asked to
        be quizzed gets the question in the reply itself, without its heading, so no card is
        shown and no answer is checked (issue #89)."""
        text, self._pending = self._pending, ""
        tail, self._tail = self._tail, None
        if tail is None and (found := _APP_BLOCK.search(text)):
            text, tail = text[: found.start()], text[found.start() :]
        if tail is not None:
            self.had_block = True
            self.block = read_app_block(tail)
            text = _FENCE.sub("", text).rstrip()
        if not self._cut:
            return text
        if not self._holding:
            self._said += text
        asked = self.block.practice_question if self.block else None
        if asked is None:
            if inline:
                return self._inline_question(text)
            return self._held_question(text, keep_question)
        if self._holding:
            # A question the model wrote in the answer as well: the app block's is the one.
            self.removed, text = text.strip(), ""
        if not keep_question:
            self.dropped = self.offline = True
            self.removed = (self.removed + " " + asked).strip()
            return text
        if not self._on_topic(asked) or self._repeats(asked):
            self.dropped, self.removed = True, (self.removed + " " + asked).strip()
            if self._repeat_offer and self._repeats(asked) and not text.rstrip().endswith("?"):
                # The reply was written to end on the card: without it, it stops dead.
                text = text.rstrip()
                end = text or self._said
                gap = "\n" * max(0, 2 - (len(end) - len(end.rstrip("\n"))))
                return f"{text}{gap}{self._repeat_offer}"
            return text
        # Its own paragraph, as the app reads it, counting the newlines already streamed.
        text = text.rstrip()
        end = text or self._said
        gap = "\n" * max(0, 2 - (len(end) - len(end.rstrip("\n"))))
        return f"{text}{gap}Practice question: {asked}"

    def _held_question(self, text: str, keep_question: bool) -> str:
        """The rest of an answer with no question in an app block: a practice question the
        model wrote under its own heading, if it did, cleaned, or dropped."""
        if not self._holding:
            return text
        cleaned = _GIVEN_AWAY.sub("", text).rstrip()
        self.removed = text[len(cleaned) :].strip()
        question = practice_question(cleaned)
        if not keep_question:
            self.dropped = self.offline = True
            self.removed = cleaned.strip()
            return ""
        if question is not None and (not self._on_topic(question) or self._repeats(question)):
            # Not about what the student asked: better no question than an unrelated one.
            self.dropped, self.removed = True, cleaned.strip()
            return ""
        return cleaned

    def _inline_question(self, text: str) -> str:
        """The rest of an answer that quizzes the student offline. A question the model wrote
        under its own heading stays, up to the line it ends on, without the heading: in the
        reply, not on a card. What came after it, its answer, is cut; an unrelated question goes.
        """
        if not self._holding:
            return text
        question_part, after = _up_to_question(text)
        cleaned = _FORMULA_LEFT.sub("", _GIVEN_AWAY.sub("", question_part)).rstrip()
        self.removed = (question_part[len(cleaned) :] + "\n" + after).strip()
        question = practice_question(cleaned)
        about = self._about | self._quiz_about
        if question is not None and (not self._on_topic(question, about) or self._repeats(question)):
            self.dropped, self.removed = True, (cleaned + "\n" + after).strip()
            return ""
        # The heading goes, and with it its own line's marks ("**", "### "), the newline before
        # it kept: "\n\n**Practice question:**\nWhy …?" reads "\n\nWhy …?".
        return _PRACTICE.sub(lambda m: "\n" if m.group(0).startswith("\n") else "", cleaned, 1)

    def _on_topic(self, question: str, about: frozenset[str] | None = None) -> bool:
        """It shares a word with what was asked, the pages' headings, or the explanation just
        given ("its state at the top" after "a state of rest or motion")."""
        about = self._about if about is None else about
        return not about or bool(_stems(question) & (about | _stems(self._said)))

    def _repeats(self, question: str) -> bool:
        return self._previous is not None and same_kind(question, self._previous)


def asked_in(question: str, answer: str) -> bool:
    """`question` is the practice question of `answer` (spaces, case and stars aside)."""
    asked = practice_question(answer)
    return asked is not None and _plain(asked) == _plain(question)


def proves_right(
    reply: str, short_answer: str, question: str = "", accept: Sequence[str] = ()
) -> bool:
    """The reply names the short answer (or an accepted way of saying it) and cannot be read
    any other way. For a choice ("forward or backward?"), a reply that also names another
    choice is not marked: "forward and backward" names the answer too."""
    if len(reply.split()) > _MAX_REPLY_WORDS or _UNSURE.search(reply):
        return False
    answers = [short_answer, *accept]
    if not any(_mentions(reply, answer) for answer in answers):
        return False
    return not any(
        _mentions(reply, other) and not any(_mentions(answer, other) for answer in answers)
        for other in _choices(question)
    )


def _choices(question: str) -> list[str]:
    """The choices a question offers, by their last word: "a cat or an elephant?" gives
    ["cat", "elephant"]; "keep moving or stop?" gives ["moving", "stop"]."""
    found = re.search(r"([a-z -]+?)\s+or\s+([a-z -]+?)\s*\?", question.lower())
    if not found:
        return []
    return [side.split()[-1] for side in found.groups() if side.split()]


class _TryAgain(Exception):
    """No key this time (offline, or a call failed), but one may be made later."""


class PracticeService:
    def __init__(self, chat: ChatModel, *, cached_turns: int = 200) -> None:
        self._chat = chat
        self._cached_turns = cached_turns
        self._keys: OrderedDict[str, asyncio.Task[AnswerKey | None]] = OrderedDict()
        # Replaced, with any name the student gives, in everything sent to the online model.
        self._computer_name = computer_name()

    async def prepare(
        self,
        turn_id: str,
        question: str,
        tutor_answer: str,
        passages: Sequence[Passage],
        class_level: int,
        asked: Sequence[str] = (),
    ) -> AnswerKey | None:
        """The turn's answer key, made once: None offline, or when the pages cannot answer it.
        The app asks for it as the question appears, so the reply is marked at once. `asked`:
        the chat's questions up to this turn, for any name the student gave in them."""
        task = self._keys.get(turn_id)
        if task is None:
            task = asyncio.ensure_future(
                self._make_key(question, tutor_answer, passages, class_level, asked)
            )
            self._keys[turn_id] = task
            while len(self._keys) > self._cached_turns:
                self._keys.popitem(last=False)
        self._keys.move_to_end(turn_id)
        try:
            return await asyncio.shield(task)
        except _TryAgain:
            # Offline, or DeepSeek failed this time: made again for the next reply. A key that
            # could not be made from the pages is kept as None, so it is not paid for again.
            if self._keys.get(turn_id) is task:
                del self._keys[turn_id]
            return None

    async def mark(
        self,
        turn_id: str,
        question: str,
        tutor_answer: str,
        passages: Sequence[Passage],
        class_level: int,
        reply: str,
        asked: Sequence[str] = (),
    ) -> Marking:
        """The right answer to compare with, never a verdict: the student is not told right or
        wrong, they compare and say themselves whether they had it."""
        key = await self.prepare(turn_id, question, tutor_answer, passages, class_level, asked)
        if key is None:
            return Marking(right=False, answer=None)
        log_event(logger, "practice.marked", right=False, short=key.short_answer is not None)
        return Marking(right=False, answer=key.answer)

    async def hint(
        self,
        turn_id: str,
        question: str,
        tutor_answer: str,
        passages: Sequence[Passage],
        class_level: int,
        asked: Sequence[str] = (),
    ) -> Hint | None:
        """A hint that is right and on topic: the checked answer key's, online; otherwise the
        sentence of the turn's own textbook pages closest to the question."""
        key = await self.prepare(turn_id, question, tutor_answer, passages, class_level, asked)
        if key is not None and key.hint:
            return Hint(key.hint, None)
        found = book_hint(question, passages)
        return None if found is None else Hint(*found)

    async def _make_key(
        self,
        question: str,
        tutor_answer: str,
        passages: Sequence[Passage],
        class_level: int,
        asked: Sequence[str],
    ) -> AnswerKey | None:
        online = getattr(self._chat, "online_model", None)
        model = await online() if online is not None else None
        if model is None:
            raise _TryAgain
        # L1, as in the answer's own prompt: the laptop's model may have written the answer from
        # the question as typed, and repeated a name or a link from it. Names: the laptop's, and
        # any the student gave in this chat ("my name is Amit").
        redact = Redactor([self._computer_name, *stated_names(*asked)])
        context = _context(redact(question).text, redact(tutor_answer).text, passages)
        try:
            written, solved = await asyncio.gather(
                _ask_json(model, _KEY.format(grade=class_level), context, 250),
                _ask_json(model, _SOLVE.format(grade=class_level), context, 60),
            )
        except Exception as error:
            log_event(
                logger, "practice.key_failed", reason=type(error).__name__,
                level=logging.WARNING,
            )
            raise _TryAgain from error
        answer = _text(written.get("answer")) if written else None
        if not answer or answer.lower() in {"null", "none"}:
            log_event(logger, "practice.key_refused", reason="NO_ANSWER")
            return None
        short = _short(written.get("short_answer")) if written else None
        if short is not None:
            reason = None
            if not any(_mentions(p.text, short) for p in passages):
                reason = "SHORT_ANSWER_NOT_IN_PAGES"
            elif not _same_phrase(short, _short(solved.get("short_answer") if solved else None)):
                reason = "ANSWERED_DIFFERENTLY"
            if reason:
                # The right answer is still shown, but nothing is marked right.
                log_event(logger, "practice.short_answer_dropped", reason=reason)
                short = None
        hint = _text(written.get("hint")) if written else None
        if hint and short and _mentions(hint, short):
            log_event(logger, "practice.hint_dropped", reason="GIVES_THE_ANSWER")
            hint = None
        log_event(logger, "practice.key_made", short=short is not None, hint=hint is not None)
        return AnswerKey(answer, short, hint)


_HINT_MIN_CHARS = 30
_HINT_MAX_CHARS = 220


def book_hint(question: str, passages: Sequence[Passage]) -> tuple[str, Passage] | None:
    """The sentence of the pages that shares most words with the question, as the book wrote
    it; None if none shares any. Right by construction, and about the question."""
    wanted = _stems(question)
    best: tuple[int, int, str, Passage] | None = None
    for passage in passages:
        for sentence in _SENTENCE_END.split(" ".join(passage.text.split())):
            sentence = sentence.strip()
            if (
                not _HINT_MIN_CHARS <= len(sentence) <= _HINT_MAX_CHARS
                or "?" in sentence
                or "…" in sentence
                or not sentence[:1].isupper()
            ):
                continue
            shared = len(_stems(sentence) & wanted)
            # Most shared words first, then the shorter sentence.
            if shared and (best is None or (shared, -len(sentence)) > (best[0], best[1])):
                best = (shared, -len(sentence), sentence, passage)
    return None if best is None else (best[2], best[3])


def _context(question: str, tutor_answer: str, passages: Sequence[Passage]) -> str:
    excerpts = "\n\n".join(f"[{i}] {p.text}" for i, p in enumerate(passages, 1))
    return (
        f"Textbook excerpts:\n{excerpts or '(none)'}\n\nThe tutor's answer:\n{tutor_answer}"
        f"\n\nPractice question: {question}"
    )


async def _ask_json(
    model: ChatModel, system: str, user: str, max_tokens: int
) -> dict[str, object] | None:
    request = ChatRequest(
        [ChatMessage("system", system), ChatMessage("user", user)],
        temperature=0.0,
        max_tokens=max_tokens,
    )
    parts = []
    async with asyncio.timeout(_CALL_TIMEOUT_S):
        async for event in model.stream(request):
            if isinstance(event, TextDelta):
                parts.append(event.text)
    return _first_json_object("".join(parts))


def _first_json_object(text: str) -> dict[str, object] | None:
    decoder = json.JSONDecoder()
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            data, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _text(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return None
    text = " ".join(str(value).split())
    return text or None


def _short(value: object) -> str | None:
    text = _text(value)
    if not text or text.lower() in {"null", "none", "unknown"}:
        return None
    text = text.strip(".,;:!?\"'")
    return text if 0 < len(text.split()) <= _MAX_SHORT_ANSWER_WORDS else None


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[*_`]", "", text).lower().split())


def _forms(word: str) -> set[str]:
    """The word and every singular it could be ("leaves": leave, leaf...)."""
    word = re.sub(r"[^a-z0-9.]", "", word.lower())
    found = {word}
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        found.add(word[:-1])
    if len(word) > 4 and word.endswith("es"):
        found.add(word[:-2])
    if len(word) > 4 and word.endswith("ies"):
        found.add(word[:-3] + "y")
    if len(word) > 4 and word.endswith("ves"):
        found |= {word[:-3] + "f", word[:-3] + "fe"}
    return found


def same_word(a: str, b: str) -> bool:
    """The same word, ignoring case and a plural. Spelling must match: a slip is not proof."""
    return bool(_forms(a) & _forms(b))


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())


def _same_phrase(a: str, b: str | None) -> bool:
    """Two short answers say the same: "the elephant" and "Elephant"."""
    return b is not None and (_mentions(a, b) and _mentions(b, a))


def _mentions(text: str, answer: str) -> bool:
    """`text` uses `answer` (or its singular or plural) as a whole word or phrase."""
    words = _words(text)
    wanted = [w for w in _words(answer) if w not in {"a", "an", "the"}]
    if not wanted:
        return False
    size = len(wanted)
    return any(
        all(same_word(words[i + j], wanted[j]) for j in range(size))
        for i in range(len(words) - size + 1)
    )
