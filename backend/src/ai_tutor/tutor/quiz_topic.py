"""The topic a request to be quizzed names: "Quiz me on Ohm's law" → "ohm's law".

Offline, "Quiz me" gets a fixed line naming a topic (#89). Three outcomes:
- a topic the student named, as they wrote it: "acids, bases and salts", "newton's 2nd law";
- NO_TOPIC: they named none, or pointed at the lesson ("on this", "on the chapter"), so the
  reply may name the chat's last topic;
- UNREADABLE: they named something the line cannot repeat ("from the textbook", "chapter 5",
  a long clause), so the reply stays general and never names an older topic (#98).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

NO_TOPIC: Final = None
UNREADABLE: Final = ""

# Where the topic starts: after "on", "about", "from", "of" ("test my understanding of
# refraction") or "understood" ("check if I understood refraction of light"). The first one
# wins, so "on the laws of motion" keeps its "of".
_START = re.compile(
    r"\b(?:on|about|from|of|regarding|related\s+to|understood|understand|learnt|learned)\s+",
    re.IGNORECASE,
)
# The request itself: the topic comes after it, so "I'm tired of reading, quiz me on light" is
# read from "quiz".
_REQUEST = re.compile(
    r"\b(?:quiz|test|check|examine|ask|give|set|provide|send|share|make|create|prepare|another|"
    r"one\s+more)\b",
    re.IGNORECASE,
)
# Where it stops: the end of the sentence ("Quiz me on light. I have a test tomorrow."), not a
# decimal point ("9.3 refraction") or an apostrophe.
_SENTENCE_END = re.compile(r"[.?!](?=\s|$)|[?!]")
# A second clause: "on refraction, I have a test tomorrow", "on light and then explain it".
_CLAUSE = re.compile(
    r",\s*(?:i|i'm|im|i've|my|we|it|because|since|as|so|then|and\s+then|but|please|pls|plz|"
    r"is|are|can|could|will|would|ok|okay|right|thanks)\b"
    r"|\s+(?:and\s+then|because|since|so\s+that|but)\b"
    r"|\s+and\s+(?:then\s+)?(?:tell|give|explain|show|check|ask|correct|mark)\b",
    re.IGNORECASE,
)
# Words after the topic that are not part of it: "photosynthesis in detail please", and how
# well the student understood: "Check if I understood correctly" names no topic (#105).
_FILLER = re.compile(
    r"(?:\s+(?:in\s+detail|in\s+short|please|pls|plz|now|again|once\s+more|too|as\s+well|"
    r"correctly|properly|fully|clearly|completely|enough|"
    r"quickly|thanks|thank\s+you|for\s+me|for\s+(?:my|the|our)\s+(?:exams?|tests?|boards?)|"
    r"for\s+(?:the\s+)?(?:exams?|tests?|boards?)|for\s+class\s+\d+|class\s+\d+|"
    r"(?:from|in|of)\s+(?:the\s+|my\s+|our\s+)?(?:ncert\s+)?(?:text\s*book|book|chapter|lesson)"
    r"(?:\s+\d+)?))+\s*$",
    re.IGNORECASE,
)
# Not "enough": "Check if I understood refraction well enough".
_HOW_WELL = re.compile(r"\b(?:correctly|properly|fully|clearly|completely)\b", re.IGNORECASE)
# A book or chapter in front of the topic: "chapter 10 on light", "the whole chapter of
# light" → "light" (#105).
_BOOK = re.compile(
    r"^(?:the\s+|my\s+|our\s+)?(?:(?:whole|entire|full|complete)\s+)?(?:ncert\s+)?"
    r"(?:text\s*book|book|chapter|lesson|unit)"
    r"(?:\s+(?:no\.?\s*)?\d+)?(?:\s+(?:on|about|of|called|named))?\s*",
    re.IGNORECASE,
)
# "The topic of refraction", "the concept of inertia" → "refraction", "inertia".
_KIND = re.compile(
    r"^(?:the\s+)?(?:topic|concept|idea)\s+(?:of|on|about|called|named)\s+(?=\w)",
    re.IGNORECASE,
)
# The lesson already open: "on this", "on it", "about what we just read", "on the chapter".
_POINTS_AT_LESSON = re.compile(
    r"^(?:the\s+)?(?:(?:this|that|it|these|those|them|what|whatever|above|same|current|"
    r"today'?s|todays|whole|entire|full)\b.*"
    r"|(?:topic|chapter|lesson|concept|answer|explanation|one)s?)$",
    re.IGNORECASE,
)
# Named, but nothing the line can say "Ask me anything about …" of.
_NOT_NAMEABLE = re.compile(
    r"^(?:everything|anything|all|any|something|previous|last|earlier|old|other|"
    r"science|maths?|mathematics|syllabus|exams?|"
    r"tests?|portion|questions?|quiz|text\s*book|book|ncert|subject)\b",
    re.IGNORECASE,
)
# Besides letters in any script (with Hindi's vowel signs) and digits, what a topic's name uses:
# "Ohm's law", "acids, bases and salts", "carbon & its compounds", "light - reflection".
_TOPIC_MARKS = frozenset(" '’,&/()-")
_MAX_WORDS = 8
_MAX_CHARS = 60


# How students misspell the request's words when typing: "Can you Quizz me on that?" reached
# the 2B, which explained inertia again (manual test of #98).
_SPELLINGS = (
    (re.compile(r"\b(?:qu?i?u?z+e?s+|kwiz+e?s+)\b", re.IGNORECASE), "quizzes"),
    (re.compile(r"\b(?:qu?i?u?z+e?|kwiz+e?)\b", re.IGNORECASE), "quiz"),
    (re.compile(r"\b(?:chek|chk|chck|cheak|chec)\b", re.IGNORECASE), "check"),
    (re.compile(r"\b(?:tset|tets|tesst)\b", re.IGNORECASE), "test"),
)


def with_spelling_fixed(message: str) -> str:
    """`message` with the request's words spelt the usual way: "Quizz me" → "quiz me"."""
    for wrong, right in _SPELLINGS:
        message = wrong.sub(right, message)
    return message


def named_topic(request: str) -> str | None:
    """The topic `request` names, NO_TOPIC (None) or UNREADABLE ("")."""
    request = with_spelling_fixed(request)
    request_at = _REQUEST.search(request)
    start = _START.search(request, request_at.end() if request_at else 0)
    if start is None:
        return NO_TOPIC
    text = request[start.end():]
    if end := _SENTENCE_END.search(text):
        text = text[: end.start()]
    if clause := _CLAUSE.search(text):
        text = text[: clause.start()]
    text = " ".join(text.split()).strip(" ,;:-–")
    filler = _FILLER.search(f" {text}")
    text = _FILLER.sub("", f" {text}").strip(" ,;:-–")
    if re.match(r"under|learn", start.group(), re.IGNORECASE) and not (
        filler and _HOW_WELL.search(filler.group())
    ):
        # How well, only after "understood": "Check if I understood refraction well", not
        # "Quiz me on tube well", nor "Check if I learnt tube well properly" (review of #109).
        text = _FILLER.sub("", re.sub(r"(?:^|\s+)(?:well|right)$", "", text, flags=re.IGNORECASE))
        text = text.strip(" ,;:-–")
    book = _BOOK.match(text)
    if book and book.end():
        rest = text[book.end():].strip(" ,;:-–")
        if not rest:  # "from the textbook", "on chapter 5"
            bare = re.fullmatch(
                r"(?:the\s+)?(?:(?:whole|entire|full|complete)\s+)?(?:chapter|lesson)",
                text,
                re.IGNORECASE,
            )
            return NO_TOPIC if bare else UNREADABLE
        text = rest
    text = _KIND.sub("", text)
    if re.fullmatch(r"the|a|an", text, re.IGNORECASE):  # "on the well": "well" was cut
        return UNREADABLE
    if not text or _POINTS_AT_LESSON.match(text):
        return NO_TOPIC
    text = re.sub(r"^(?:the\s+|a\s+|an\s+|\d+(?:\.\d+)+\s+)", "", text, flags=re.IGNORECASE)
    if (
        _NOT_NAMEABLE.match(text)
        or not _readable(text)
        or len(text) > _MAX_CHARS
        or len(text.split()) > _MAX_WORDS
    ):
        return UNREADABLE
    return text.replace("’", "'").lower()


def _readable(text: str) -> bool:
    """Starts with a letter and holds only what a topic's name is written with."""
    return text[:1].isalpha() and all(
        ch.isalnum() or ch in _TOPIC_MARKS or unicodedata.category(ch).startswith("M")
        for ch in text
    )
