"""Hindi turns: the model stays in English, and translation sits on either side of it (ADR-0013).

The question goes into English before anything else reads it, so the search, the follow-up check
and the prompt all work as they do for an English question. The answer comes back into Hindi one
sentence at a time as the model writes it, so the student still sees it arrive. qwen3.5:2b writes
Hindi with wrong facts, but its English answers survive translation.

    Devanagari        goes to the Hindi-to-English model.
    Roman Hinglish    goes to the chat model, which handles it. The small models leave it as it is.
    English           goes straight through: the student chose Hindi for the answer, not the question.

The translation model takes science words in their everyday sense: "current" comes back as the
present time. hindi_glossary.json corrects its output, which works where putting the right word
in the English first does not: the model garbles the rest of the sentence around it.
"""

import json
import re
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ai_tutor.llm import ChatEvent, TextDelta
from ai_tutor.translation import Translator

HINDI: Final = "hi-IN"
NOT_IN_BOOKS_HI: Final = (
    "मुझे यह आपकी कक्षा {grade} की किताबों में नहीं मिला। "
    "इसे किसी और तरीके से पूछकर देखिए, या अपने शिक्षक से पूछिए।"
)

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Letters and vowel signs: the same block also holds the danda that ends a sentence, and digits.
_HINDI_LETTER = r"[\u0900-\u0963\u0971-\u097F]"
# Common Hindi words in Roman letters. A miss searches the books as asked; a false match costs one
# call to the model, which hands English back unchanged. So words English also uses are left out.
_ROMAN_HINDI = re.compile(
    r"\b(?:kya|kyu|kyun|kyon|kaise|kaisa|kaisi|kab|kaha|kahan|kaun|kis|kisi|kitna|kitne|kitni"
    r"|hai|hain|hota|hoti|hote|hua|hui|hue|tha|thi|ka|ki|ke|ko|mein|mei|aur|bhi|nahi|nahin|nhi"
    r"|mujhe|mera|meri|mere|hum|aap|iska|iski|iske|uska|uski|uske|yeh|woh|isme|usme"
    r"|batao|bataiye|bataye|samjhao|samjhaiye|samjha|samajh|matlab|farak|fark|antar|kaam"
    r"|karna|karte|karta|karti|milne|milta|milti|wala|wali|wale)\b",
    re.IGNORECASE,
)

# A full stop that does not end a sentence: a list number, an initial, a short form.
_NOT_AN_END = re.compile(
    r"(?:^|[\s(.])(?:\d+|(?-i:[A-Z])|e\.g|i\.e|etc|fig|figs|vs|dr|mr|mrs|ms|no|st)\.$", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+|\s*\n\s*")
_MARKER = re.compile(r"(\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)?)(.*)", re.DOTALL)
_ONLY_MATH = re.compile(r"\$\$.*\$\$|\$[^$]*\$|\\\[.*\\\]", re.DOTALL)
_MATH_MARKS = re.compile(r"\$\$?|\\[\[\]]")
_LATEX = (("\\rightarrow", "→"), ("\\to", "→"), ("\\times", "×"), ("\\div", "÷"), ("\\cdot", "·"))
_WORD = re.compile(r"[^\W\d_]{3,}")
_LOWERCASE_WORD = re.compile(r"\b[a-z]{3,}\b")
_OPERATOR = re.compile(r"[=+→×÷]")


def is_hindi(language: str) -> bool:
    return language.split("-")[0].lower() == "hi"


def has_devanagari(text: str) -> bool:
    return _DEVANAGARI.search(text) is not None


def sounds_hindi(text: str) -> bool:
    """Whether text in Roman letters holds Hindi words, as Hinglish does."""
    return _ROMAN_HINDI.search(text) is not None


@dataclass(frozen=True)
class Sentence:
    text: str  # one sentence or line, as the model wrote it
    after: str  # the space or line breaks that followed it, which the translation keeps


class SentenceSplitter:
    """Cuts a streamed answer into sentences, keeping what lies between them."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, text: str) -> list[Sentence]:
        self._pending += text
        sentences: list[Sentence] = []
        start = 0
        for match in _SENTENCE_END.finditer(self._pending):
            # More space may follow, and the next letter may show the sentence goes on.
            if match.end() == len(self._pending):
                break
            sentence = self._pending[start : match.start()]
            if "\n" not in match.group() and (
                _NOT_AN_END.search(sentence) or self._pending[match.end()].islower()
            ):
                continue
            sentences.append(Sentence(sentence, match.group()))
            start = match.end()
        self._pending = self._pending[start:]
        return sentences

    def flush(self) -> list[Sentence]:
        text, self._pending = self._pending, ""
        stripped = text.rstrip()
        return [Sentence(stripped, text[len(stripped) :])] if text else []


@dataclass(frozen=True)
class _GlossaryRule:
    english: re.Pattern[str]  # the word in the sentence that was translated
    context: re.Pattern[str] | None  # what the answer must be about, for a word with two senses
    corrections: tuple[tuple[re.Pattern[str], str], ...]


class Glossary:
    """School Hindi for science words, where the translation model's own choice is wrong."""

    def __init__(self, rules: Sequence[_GlossaryRule]) -> None:
        self._rules = tuple(rules)

    @classmethod
    def load(cls, path: Path | None = None) -> "Glossary":
        source = path or Path(__file__).with_name("hindi_glossary.json")
        listed = json.loads(source.read_text(encoding="utf-8"))
        return cls(
            [
                _GlossaryRule(
                    re.compile(rf"\b(?:{entry['en']})\b", re.IGNORECASE),
                    re.compile(entry["when"], re.IGNORECASE) if entry.get("when") else None,
                    tuple(
                        (_devanagari_word(wrong), right)
                        # The longest first: "विद्युत वर्तमान" before "वर्तमान".
                        for wrong, right in sorted(
                            entry["hi"].items(), key=lambda pair: -len(pair[0])
                        )
                    ),
                )
                for entry in listed
            ]
        )

    def correct(self, english: str, hindi: str, about: str) -> str:
        """`hindi` with its wrong words replaced. `about` is what the answer is about so far."""
        for rule in self._rules:
            if not rule.english.search(english):
                continue
            if rule.context is not None and not rule.context.search(about):
                continue
            for wrong, right in rule.corrections:
                hindi = wrong.sub(right, hindi)
        return hindi


def _plain_math(text: str) -> str:
    """The screen shows LaTeX as it is, and the translation model garbles it."""
    for command, sign in _LATEX:
        text = text.replace(command, sign)
    return _MATH_MARKS.sub("", text)


def _is_formula(text: str) -> bool:
    """Nothing here to translate: "$$F = ma$$", "V = I × R", "HCl + NaOH → NaCl + H2O"."""
    if _ONLY_MATH.fullmatch(text) or not _WORD.search(_plain_math(text)):
        return True
    plain = _plain_math(text)
    return _OPERATOR.search(plain) is not None and _LOWERCASE_WORD.search(plain) is None


def _devanagari_word(word: str) -> re.Pattern[str]:
    """`\\b` would match inside a word: Python does not count Hindi's vowel signs as letters."""
    return re.compile(rf"(?<!{_HINDI_LETTER}){re.escape(word)}(?!{_HINDI_LETTER})")


class HindiAnswer:
    """One answer on its way into Hindi, as the model writes it."""

    def __init__(self, translator: Translator, glossary: Glossary, question: str) -> None:
        self._translator = translator
        self._glossary = glossary
        self._question = question
        self._written: list[str] = []
        self.translate_ms = 0

    @property
    def english(self) -> str:
        """What the model has written so far."""
        return "".join(self._written)

    async def translate(
        self, events: AsyncGenerator[ChatEvent, None]
    ) -> AsyncGenerator[ChatEvent, None]:
        """`events` with the text in Hindi. Closing this closes the model's stream too."""
        splitter = SentenceSplitter()
        async with aclosing(events) as stream:
            async for event in stream:
                if isinstance(event, TextDelta):
                    self._written.append(event.text)
                    for sentence in splitter.feed(event.text):
                        yield TextDelta(await self._in_hindi(sentence))
                else:
                    for sentence in splitter.flush():
                        yield TextDelta(await self._in_hindi(sentence))
                    yield event

    async def _in_hindi(self, sentence: Sentence) -> str:
        match = _MARKER.fullmatch(sentence.text)
        marker, body = (match.group(1), match.group(2)) if match else ("", sentence.text)
        # The model would translate the stars into a word of their own.
        body = body.replace("**", "").strip()
        if _is_formula(body):
            return f"{marker}{_plain_math(body)}{sentence.after}"
        english = _plain_math(body)
        started = time.perf_counter()
        hindi = await self._translator.to_hindi(english)
        self.translate_ms += round((time.perf_counter() - started) * 1000)
        about = f"{self._question} {self.english}"
        return f"{marker}{self._glossary.correct(english, hindi, about)}{sentence.after}"
