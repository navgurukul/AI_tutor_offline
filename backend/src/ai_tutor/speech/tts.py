"""Provider-independent text-to-speech contracts and orchestration."""

from __future__ import annotations

import html
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import emoji

from ai_tutor.speech.math_speech import (
    _next_opening,
    contains_ordinary_math_prose,
    classify_dollar_span,
    find_currency_amount_end,
    normalize_latex_for_speech,
    normalize_number_words,
    normalize_si_units_for_speech,
)

_FENCED_BLOCK_PATTERN = re.compile(
    r"(?m)^[ \t]*```(?P<info>[^\r\n]*)\r?\n(?P<body>[\s\S]*?)^[ \t]*```[ \t]*$"
)
_MATH_SPAN_OPERATOR_PATTERN = re.compile(
    r"(?P<closing>\$\$|\$|\\\]|\\\))\s*"
    r"(?P<operator>[=+\-−×÷*/<>≤≥])\s*"
    r"(?P<opening>\$\$|\$|\\\[|\\\()"
)
_MATH_SPAN_OPERATOR_WORDS = {
    "=": "equals", "+": "plus", "-": "minus", "−": "minus",
    "×": "times", "*": "times", "÷": "divided by", "/": "divided by",
    "<": "less than", ">": "greater than",
    "≤": "less than or equal to", "≥": "greater than or equal to",
}
_EMPTY_SPEECH_SAMPLE_RATE = 22050
_EMPTY_SPEECH_DURATION_MS = 10


@dataclass(frozen=True, slots=True)
class AudioClip:
    """Raw PCM audio returned by a synthesis provider."""

    data: bytes
    sample_rate: int
    channels: int = 1
    sample_width_bytes: int = 2


@dataclass(frozen=True, slots=True)
class Voice:
    voice_id: str
    name: str
    language: str
    sample_rate: int
    default: bool = False


class SpeechUnavailable(RuntimeError):
    """Raised when the configured TTS provider cannot synthesize speech."""


class TextToSpeech(Protocol):
    """Synthesis capability, separate from the Sherpa speech recognition contract."""

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> AudioClip: ...

    def list_voices(self) -> tuple[Voice, ...]: ...


@dataclass(frozen=True, slots=True)
class SynthesisResult:
    audio: AudioClip
    started_at: float
    completed_at: float
    duration_ms: float


class TtsService:
    """Validates TTS input and delegates to its provider."""

    def __init__(self, provider: TextToSpeech) -> None:
        self._provider = provider

    def synthesize(
        self, text: str, *, voice_id: str | None = None, speed: float = 1.0
    ) -> SynthesisResult:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        if not text.strip():
            raise ValueError("text must not be empty")
        normalized = normalize_speech_text(text)
        if voice_id is not None and (not isinstance(voice_id, str) or not voice_id.strip()):
            raise ValueError("voice_id must be a non-empty string when provided")
        if not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2.0:
            raise ValueError("speed must be between 0.5 and 2.0")

        started_at = time.monotonic()
        if not normalized:
            # A chunk containing only removed formatting or emoji has no text to
            # synthesize. Return a tiny valid silent clip so it cannot fail the
            # ordered playback queue as an HTTP 500.
            audio = AudioClip(
                data=b"\x00\x00" * (_EMPTY_SPEECH_SAMPLE_RATE * _EMPTY_SPEECH_DURATION_MS // 1000),
                sample_rate=_EMPTY_SPEECH_SAMPLE_RATE,
            )
            completed_at = time.monotonic()
            return SynthesisResult(
                audio=audio,
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=max(0.0, (completed_at - started_at) * 1000),
            )
        try:
            audio = self._provider.synthesize(normalized, voice_id=voice_id, speed=float(speed))
        except SpeechUnavailable:
            raise
        except Exception as exc:
            raise SpeechUnavailable("speech synthesis failed") from exc
        completed_at = time.monotonic()
        return SynthesisResult(
            audio=audio,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=max(0.0, (completed_at - started_at) * 1000),
        )

    def list_voices(self) -> tuple[Voice, ...]:
        try:
            return self._provider.list_voices()
        except SpeechUnavailable:
            raise
        except Exception as exc:
            raise SpeechUnavailable("voice listing failed") from exc


_TABLE_DIVIDER_LINE_RE = re.compile(
    r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$|^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$",
    re.MULTILINE,
)
_TABLE_DIVIDER_INLINE_RE = re.compile(r"\|(?:\s*:?-{2,}:?\s*\|)+")
# Inline math as Markdown reads it: no space just inside the dollars, so prices in a table row
# ("| Pen | $5 | $6 |") are not one formula across the cell border (review of #55).
_MATH_SPAN_RE = re.compile(r"(\$\$[\s\S]*?\$\$|\$(?=\S)[^$\n]*?(?<=\S)\$)")


def _bounded_row(line: str) -> bool:
    """Pipes at both ends, and every pipe inside spaced alike on its two sides."""
    if len(line) < 3 or not (line.startswith("|") and line.endswith("|")):
        return False
    inner = line[1:-1]
    breaks = [i for i, char in enumerate(inner) if char == "|"]
    return bool(breaks) and all(
        (i > 0 and inner[i - 1] == " ") == (i + 1 < len(inner) and inner[i + 1] == " ")
        for i in breaks
    )


def _clean_markdown_tables(text: str) -> str:
    """Strip Markdown table pipes and divider rows, turning cell/row breaks into natural pauses."""
    if "|" not in text:
        return text

    # Preserve math spans (e.g. $|q_1 q_2|$) so absolute-value bars are not treated as table pipes.
    math_spans: list[str] = []

    def _mask_math(match: re.Match[str]) -> str:
        token = f"\x00MATH{len(math_spans)}\x00"
        math_spans.append(match.group(0))
        return token

    masked = _MATH_SPAN_RE.sub(_mask_math, text)
    if "|" not in masked:
        return text

    lines = masked.splitlines()
    dividers = {i for i, line in enumerate(lines) if _TABLE_DIVIDER_LINE_RE.fullmatch(line)}

    # A table row: next to a divider row, or pipes at both ends and cell breaks inside spaced
    # the same on both sides ("| A | B |", "|3|4|"). Not "the value |x| is 2", "A || B" (review
    # of #55) or a line of absolute values such as "|−5| = |5|" (review of bacccb3). Each line is
    # judged alone, so a row streamed without its divider is still a row.
    rows = {
        i
        for i, line in enumerate(lines)
        if i not in dividers
        and "|" in line
        and (i - 1 in dividers or i + 1 in dividers or _bounded_row(line.strip()))
    }
    cleaned_lines: list[str] = []
    for i, raw_line in enumerate(lines):
        if i in dividers:
            continue
        raw_line = _TABLE_DIVIDER_INLINE_RE.sub(" ", raw_line)
        if i not in rows:
            cleaned_lines.append(raw_line)
            continue

        # Handle space-collapsed table rows ("| A | B | | C | D |") as well as single rows.
        line = re.sub(
            r"([.?!,:;])?\s*\|\s+\|\s*",
            lambda m: f"{m.group(1) or '.'} ",
            raw_line,
        )
        had_trailing_pipe = bool(re.search(r"\|\s*$", line))
        line = re.sub(r"^\s*\|\s*|\s*\|\s*$", "", line)
        line = re.sub(r"\s*\|\s*", ", ", line).strip()
        line = re.sub(r"\s+,", ",", line)
        if line and had_trailing_pipe and line[-1] not in ".?!,:;":
            line += "."
        cleaned_lines.append(line)

    unmasked = "\n".join(cleaned_lines)
    for index, span in enumerate(math_spans):
        unmasked = unmasked.replace(f"\x00MATH{index}\x00", span)
    return unmasked


# |−5| on screen, "the absolute value of negative five" aloud: the speech engine says nothing for
# a bar, so "|−5| = 5" was heard as "negative five equals five" (manual test of #55). The bars
# hug what they hold, so "the bars | | mean" is not one. Table rows are already pauses by now; a
# bar left over ("A || B", "the bars | |") is dropped.
_ABSOLUTE_VALUE = re.compile(r"\|(?=\S)([^|\n]{1,60}?)(?<=\S)\|")


def _spoken_absolute_values(text: str) -> str:
    text = _ABSOLUTE_VALUE.sub(lambda m: f" the absolute value of {m.group(1)} ", text)
    return text.replace("|", " ")


def normalize_speech_text(text: str) -> str:
    """Remove Markdown and Unicode emoji from speech input, preserving readable text."""
    text = html.unescape(text)
    # Remove link destinations before protecting standalone URLs from math rules.
    text = re.sub(r"!?(?:\[([^\]]*)\]\([^)]*\))", r"\1", text)
    urls: dict[str, str] = {}

    def protect_url(match: re.Match[str]) -> str:
        marker = f"ZZURLTOKEN{len(urls)}ZZ"
        urls[marker] = match.group(0)
        return marker

    text = re.sub(r"https?://[^\s<>]+", protect_url, text, flags=re.IGNORECASE)
    fenced_code: dict[str, str] = {}

    def prepare_fenced_block(match: re.Match[str]) -> str:
        info = match["info"].strip().split(maxsplit=1)
        if info and info[0].lower() == "math":
            formula = match["body"].strip()
            if formula.startswith(("$", r"\[", r"\(")):
                return formula
            return f"$${formula}$$"
        marker = f"ZZFENCEDCODETOKEN{len(fenced_code)}ZZ"
        fenced_code[marker] = " ".join(match["body"].split())
        return marker

    text = _FENCED_BLOCK_PATTERN.sub(prepare_fenced_block, text)
    text = text.replace("\\\\", "\\")
    text = text.replace("&times;", "×").replace("&divide;", "÷")
    # Code spans and fences keep their enclosed text.
    text = re.sub(r"```[^\n]*\n?", "", text)
    text = text.replace("```", "")
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = text.replace("`", "")
    text = _clean_markdown_tables(text)
    # LaTeX absolute-value bars, so they are spoken like plain ones below.
    text = re.sub(r"\\(?:left\s*\||lvert\b)\s*", "|", text)
    text = re.sub(r"\s*\\(?:right\s*\||rvert\b)", "|", text)

    # Markdown block markers are syntax only. Preserve the words/numbers that follow.
    text = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*", "", text)
    text = re.sub(r"(?m)^[ \t]*(?:[*-]{1,3}[ \t]+)+", "", text)
    text = re.sub(r"(?m)^[ \t]*(?:\d+[.)])[ \t]+", "", text)
    text = re.sub(r"(?<!\S)#{1,6}(?=\s|$)", "", text)
    text = re.sub(r"(?<=\w)\s*\*\s*(?=\w)", " * ", text)
    text = re.sub(r"\bFc(?=\s*=)", "F_c", text)
    protected_math_markers: dict[str, str] = {}

    def protect_math_markers(match: re.Match[str]) -> str:
        span = match.group(0)
        for marker in ("**", "__"):
            if marker in span:
                token = f"ZZMATHMARKER{len(protected_math_markers)}ZZ"
                protected_math_markers[token] = marker
                span = span.replace(marker, token)
        return span

    text = re.sub(r"\$[^$\n]*\$", protect_math_markers, text)
    # Paired emphasis/strike delimiters, then any orphaned Markdown markers.
    text = re.sub(r"(?<!\w)(\*\*|__|~~|\*|_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    text = text.replace("**", "").replace("~~", "")
    # Expand explicit measurements before math parsing so a unit slash means "per",
    # while an ordinary numeric slash remains a division operator.
    text = normalize_si_units_for_speech(text)
    for token, marker in protected_math_markers.items():
        text = text.replace(token, marker)

    def format_currency_amount(raw_amount: str) -> str:
        amount = raw_amount.replace(",", "")
        if "." in amount:
            dollars, cents = amount.split(".", 1)
            if len(cents) in {1, 2}:
                cents_value = int(cents.ljust(2, "0"))
                dollar_value = int(dollars)
                parts = []
                if dollar_value or cents_value == 0:
                    dollar_unit = "dollar" if dollar_value == 1 else "dollars"
                    parts.append(f"{dollars} {dollar_unit}")
                if cents_value:
                    cent_unit = "cent" if cents_value == 1 else "cents"
                    parts.append(f"{cents_value} {cent_unit}")
                return " and ".join(parts)
            return f"{amount} dollars"
        dollars_value = int(amount)
        dollar_unit = "dollar" if dollars_value == 1 else "dollars"
        return f"{amount} {dollar_unit}"

    def currency(match: re.Match[str]) -> str:
        return format_currency_amount(match.group(1))

    # Two explicitly marked amounts around an operator are currency values,
    # not a single math expression with its closing dollar consumed by parsing.
    currency_operator_pair = re.compile(
        r"\$(?P<left>\d+(?:,\d{3})*(?:\.\d+)?)\s*"
        r"(?P<operator>[+\-−*])\s*"
        r"\$(?P<right>\d+(?:,\d{3})*(?:\.\d+)?)"
    )
    text = currency_operator_pair.sub(
        lambda match: (
            f"{format_currency_amount(match['left'])} "
            f"{'plus' if match['operator'] == '+' else 'times' if match['operator'] == '*' else 'minus'} "
            f"{format_currency_amount(match['right'])}"
        ),
        text,
    )
    math_span_operator_tokens: dict[str, str] = {}

    def protect_math_span_operator(match: re.Match[str]) -> str:
        token = chr(0xE000 + len(math_span_operator_tokens))
        math_span_operator_tokens[token] = _MATH_SPAN_OPERATOR_WORDS[match["operator"]]
        return f"{match['closing']} {token} {match['opening']}"

    text = _MATH_SPAN_OPERATOR_PATTERN.sub(protect_math_span_operator, text)
    # Consume paired dollar delimiters before the currency regex below. The
    # currency pass must only see dollar signs that remain as actual symbols.
    text = normalize_latex_for_speech(text)
    text = re.sub(r"(?<![\w])1\s*½", "one and a half", text)
    text = text.replace("½", "one half")
    for token, spoken_operator in math_span_operator_tokens.items():
        text = text.replace(token, spoken_operator)
    text = text.replace("×", " times ").replace("÷", " divided by ").replace("·", " times ")
    # Markdown chunks can arrive without their closing delimiter. Remove any formatting
    # stars that survived normalization; supported mathematical stars are normalized first.
    text = re.sub(r"(?<!\w)\*(?!\w)|(?<=\w)\*(?![\w\s])", "", text)
    text = text.replace("*", "")
    # Dollar signs used as math delimiters are omitted. Currency keeps its value and unit.
    # A math parser may leave a number-plus-unit expression intact (for example,
    # `$100 meters÷10 seconds$`). Do not treat its opening dollar delimiter as
    # currency when an operator or recognized unit follows the number.
    unit_suffixes = (
        "millimeters?", "millimetres?", "centimeters?", "centimetres?",
        "kilometers?", "kilometres?", "meters?", "metres?", "milligrams?",
        "grams?", "kilograms?", "tonnes?", "milliseconds?", "seconds?",
        "minutes?", "hours?", "milliliters?", "millilitres?", "liters?",
        "litres?", "newtons?", "kilonewtons?", "joules?", "kilojoules?",
        "watts?", "kilowatts?", "pascals?", "kilopascals?", "megapascals?",
        "volts?", "amperes?", "amps?", "ohms?", "hertz", "kelvins?",
        "degrees?\\s+(?:Celsius|Fahrenheit)",
    )
    unit_suffix_pattern = "|".join(sorted(unit_suffixes, key=len, reverse=True))
    currency_pattern = re.compile(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)")
    non_currency_suffix = re.compile(
        rf"(?:\s*[÷×+*/=^−-]|\s*\\(?:times|cdot|div)\b|\s+(?:{unit_suffix_pattern})(?![A-Za-z]))",
        flags=re.IGNORECASE,
    )

    def currency_or_math(match: re.Match[str]) -> str:
        if classify_dollar_span(text, match.start()) != "currency":
            return match.group(0)
        suffix = text[match.end():]
        next_dollar = suffix.find("$")
        prose_context = suffix[:next_dollar] if next_dollar >= 0 else suffix
        if contains_ordinary_math_prose(prose_context):
            return currency(match)
        if non_currency_suffix.match(suffix):
            return match.group(0)
        return currency(match)

    text = currency_pattern.sub(currency_or_math, text)
    text = re.sub(
        r"₹\s*(\d+(?:,\d{3})*(?:\.\d+)?)",
        lambda match: f"{match[1].replace(',', '')} rupees",
        text,
    )
    text = text.replace("$", "")
    text = normalize_number_words(text)
    text = text.replace("\\epsilon subscript zero", "epsilon naught")
    text = text.replace("epsilon subscript zero", "epsilon naught")
    text = re.sub(r"\\+[A-Za-z]+\{([^{}]*)\}", r"\1", text)
    text = text.replace("\\", "")
    text = _remove_emoji_sequences(text)
    text = _paragraph_breaks(text)
    text = re.sub(r"\n+", " ", text)
    text = _spoken_absolute_values(text)
    text = " ".join(text.split())
    for marker, code in fenced_code.items():
        text = text.replace(marker, code)
    for marker, url in urls.items():
        text = text.replace(marker, url)
    return text


def normalize_speech_segments(text: str) -> list[dict[str, str]]:
    """Split source math from surrounding text while preserving normalized SPICOR units."""
    formatted = text
    segments: list[dict[str, str]] = []
    cursor = 0

    def append_segment(kind: str, visible: str, source: str | None = None) -> None:
        operator = visible.strip()
        if kind == "text" and operator in _MATH_SPAN_OPERATOR_WORDS:
            normalized = _MATH_SPAN_OPERATOR_WORDS[operator]
            segments.append({"kind": kind, "visible": visible.strip(), "spoken": normalized})
            return
        normalized = normalize_speech_text(source if source is not None else visible)
        if normalized:
            segments.append({"kind": kind, "visible": visible.strip(), "spoken": normalized})

    while cursor < len(formatted):
        fence = _FENCED_BLOCK_PATTERN.search(formatted, cursor)
        opening = _next_opening(formatted, cursor)

        currency_start = -1
        currency_end = None
        search_from = cursor
        while True:
            candidate = formatted.find("$", search_from)
            if candidate < 0:
                break
            end = find_currency_amount_end(formatted, candidate)
            if end is not None:
                currency_start = candidate
                currency_end = end
                break
            search_from = candidate + 1

        candidates: list[tuple[int, str]] = []
        if fence is not None:
            candidates.append((fence.start(), "fence"))
        if opening is not None:
            candidates.append((opening[0], "opening"))
        if currency_start >= 0:
            candidates.append((currency_start, "currency"))
        if not candidates:
            append_segment("text", formatted[cursor:])
            break

        next_start, next_kind = min(candidates, key=lambda item: item[0])
        if next_kind == "fence":
            append_segment("text", formatted[cursor:fence.start()])
            source = fence.group(0)
            info = fence["info"].strip().split(maxsplit=1)
            is_math_fence = bool(info and info[0].lower() == "math")
            append_segment("formula" if is_math_fence else "text", source, source)
            cursor = fence.end()
            continue

        if next_kind == "currency":
            assert currency_end is not None
            append_segment("text", formatted[cursor:currency_start])
            visible = formatted[currency_start:currency_end]
            append_segment("text", visible, visible)
            cursor = currency_end
            continue

        start, opener, closer = opening
        append_segment("text", formatted[cursor:start])
        closing = formatted.find(closer, start + len(opener))
        if closing < 0:
            append_segment("text", formatted[start:])
            break
        end = closing + len(closer)
        source = formatted[start:end]
        append_segment("formula", source, source)
        cursor = end

    for index in range(1, len(segments) - 1):
        previous, segment, following = segments[index - 1:index + 2]
        operator = segment["visible"].strip()
        if (
            previous["kind"] == "formula"
            and segment["kind"] == "text"
            and following["kind"] == "formula"
            and operator in _MATH_SPAN_OPERATOR_WORDS
        ):
            segment["spoken"] = _MATH_SPAN_OPERATOR_WORDS[operator]
        elif (
            segment["kind"] == "text"
            and operator in _MATH_SPAN_OPERATOR_WORDS
            and re.fullmatch(r"\$\d+(?:,\d{3})*(?:\.\d+)?", previous["visible"].strip())
            and re.fullmatch(r"\$\d+(?:,\d{3})*(?:\.\d+)?", following["visible"].strip())
        ):
            segment["spoken"] = _MATH_SPAN_OPERATOR_WORDS[operator]
    return segments


def _paragraph_breaks(text: str) -> str:
    paragraphs = re.split(r"\n\s*\n", text)
    output: list[str] = []
    for paragraph in paragraphs:
        stripped = paragraph.strip()
        if not stripped:
            continue
        if output:
            previous = output[-1].rstrip()
            separator = "" if previous.endswith((".", "?", "!", ":")) else "."
            output[-1] = previous + separator
        output.append(stripped)
    return " ".join(output)


def _remove_emoji_sequences(text: str) -> str:
    """Remove Unicode emoji while preserving word boundaries and unrelated spacing."""
    # These have emoji presentation variants, but their bare forms are commonly
    # used as text symbols (copyright, registered mark, and trademark).
    text_symbols = {"©", "®", "™"}
    matches = [
        match
        for match in emoji.emoji_list(text)
        if match["emoji"] not in text_symbols
    ]
    if not matches:
        return text

    spans: list[tuple[int, int]] = []
    for match in matches:
        start = match["match_start"]
        end = match["match_end"]
        if spans and start == spans[-1][1]:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))

    pieces: list[str] = []
    cursor = 0
    punctuation = ",.;:!?"
    for start, end in spans:
        before = text[cursor:start]
        after = text[end:]
        next_char = after[:1]
        if next_char in punctuation:
            pieces.append(before.rstrip())
        else:
            pieces.append(before)
            if before and after and not before[-1].isspace() and not next_char.isspace():
                pieces.append(" ")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


class TextChunker:
    """Accumulates streamed text and emits complete, reasonably sized chunks."""

    MIN_CHUNK_CHARS = 16
    MAX_CHUNK_CHARS = 180

    def __init__(
        self, *, min_chunk_chars: int = MIN_CHUNK_CHARS, max_chunk_chars: int = MAX_CHUNK_CHARS
    ) -> None:
        if min_chunk_chars < 1 or max_chunk_chars < min_chunk_chars:
            raise ValueError("chunk limits must satisfy 1 <= min_chunk_chars <= max_chunk_chars")
        self.min_chunk_chars = min_chunk_chars
        self.max_chunk_chars = max_chunk_chars
        self._pending = ""

    def feed(self, fragment: str) -> list[str]:
        if not isinstance(fragment, str):
            raise TypeError("fragment must be a string")
        self._pending = _normalize_chunk_whitespace(self._pending + fragment)
        return self._drain(final=False)

    def flush(self) -> list[str]:
        return self._drain(final=True)

    def consume(self, fragments: Iterable[str]) -> list[str]:
        chunks: list[str] = []
        for fragment in fragments:
            chunks.extend(self.feed(fragment))
        chunks.extend(self.flush())
        return chunks

    def _drain(self, *, final: bool) -> list[str]:
        chunks: list[str] = []
        while self._pending:
            boundary = _first_speakable_boundary(
                self._pending, self.min_chunk_chars, self.max_chunk_chars
            )
            if boundary is None:
                break
            chunks.append(self._pending[:boundary].strip())
            self._pending = _normalize_chunk_whitespace(self._pending[boundary:])
        if final and self._pending:
            chunks.append(self._pending.strip())
            self._pending = ""
        return [chunk for chunk in chunks if chunk]


def _first_speakable_boundary(text: str, minimum: int, maximum: int) -> int | None:
    for index, char in enumerate(text[:maximum]):
        end = index + 1
        if char in ".?!" and end >= minimum and (end == len(text) or text[end].isspace()):
            prefix = text[:end]
            if prefix.count("$") % 2 != 0 or prefix.count("{") != prefix.count("}"):
                continue
            return end
    if len(text) < maximum:
        return None
    eligible = [
        index + 1
        for index, char in enumerate(text[:maximum])
        if char in ",;:" and index + 1 >= minimum
    ]
    if eligible:
        return eligible[0]
    space = max(text.rfind(" ", 0, maximum + 1), text.rfind("\n", 0, maximum + 1))
    return space if space >= minimum else None


def _normalize_chunk_whitespace(text: str) -> str:
    normalized_newlines = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[^\S\n]+", " ", normalized_newlines)
