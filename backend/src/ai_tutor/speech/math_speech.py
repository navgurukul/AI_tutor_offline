"""Convert a small, common subset of LaTeX math into speech-friendly text."""

from __future__ import annotations

import re

_GREEK = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "theta": "theta", "lambda": "lambda", "mu": "mu",
    "pi": "pi", "rho": "rho", "sigma": "sigma", "tau": "tau", "omega": "omega",
}
_COMMANDS = {
    "times": "times", "cdot": "times", "leq": "less than or equal to",
    "le": "less than or equal to", "geq": "greater than or equal to",
    "ge": "greater than or equal to", "neq": "not equal to", "approx": "approximately equals",
    "pm": "plus or minus", "infty": "infinity",
}
_DIGITS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
}
_SMALL_NUMBERS = {
    10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen",
    15: "fifteen", 16: "sixteen", 17: "seventeen", 18: "eighteen", 19: "nineteen",
    20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty",
    70: "seventy", 80: "eighty", 90: "ninety",
}
_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "four": "fourth",
    "five": "fifth", "six": "sixth", "seven": "seventh", "eight": "eighth",
    "nine": "ninth", "ten": "tenth",
}
_OPERATORS = {
    "=": "equals", "+": "plus", "-": "minus", "/": "divided by",
    "<": "less than", ">": "greater than",
}
_DELIMITERS = (("$$", "$$"), (r"\[", r"\]"), (r"\(", r"\)"), ("$", "$"))


def normalize_latex_for_speech(text: str) -> str:
    """Speak supported delimited math naturally; leave an unsupported formula intact."""
    if not any(marker in text for pair in _DELIMITERS for marker in pair):
        return text

    output: list[str] = []
    cursor = 0
    while cursor < len(text):
        opening = _next_opening(text, cursor)
        if opening is None:
            output.append(text[cursor:])
            break
        start, opener, closer = opening
        output.append(text[cursor:start])
        content_start = start + len(opener)
        end = text.find(closer, content_start)
        if end < 0:
            output.append(text[start:])
            break
        source = text[start:end + len(closer)]
        expression = text[content_start:end]
        try:
            spoken = _ExpressionParser(expression).parse()
        except (ValueError, RecursionError):
            spoken = None
        if spoken:
            output.append(spoken)
        else:
            output.append(source)
        cursor = end + len(closer)
    return "".join(output)


def _next_opening(text: str, start: int) -> tuple[int, str, str] | None:
    candidates: list[tuple[int, int, str, str]] = []
    for opener, closer in _DELIMITERS:
        position = text.find(opener, start)
        while position >= 0:
            # A currency value such as $12.50 is not inline math.
            if opener == "$" and re.match(r"\$\d+(?:,\d{3})*(?:\.\d+)?(?![\d$])", text[position:]):
                position = text.find(opener, position + 1)
                continue
            if text.find(closer, position + len(opener)) >= 0:
                candidates.append((position, -len(opener), opener, closer))
            break
    if not candidates:
        return None
    position, _, opener, closer = min(candidates)
    return position, opener, closer


class _ExpressionParser:
    """Recursive scanner for basic operators, groups, fractions, roots and powers."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.index = 0

    def parse(self, stop: str | None = None) -> str:
        parts: list[str] = []
        while self.index < len(self.source):
            char = self.source[self.index]
            if stop and char == stop:
                break
            if char.isspace():
                self.index += 1
                continue
            if char == "\\":
                parts.append(self._command())
            elif char in "^_":
                parts.append(self._script(char))
            elif char == "{":
                parts.append(self._group())
            elif char in _OPERATORS:
                parts.append(_OPERATORS[char])
                self.index += 1
            elif char.isdigit():
                parts.append(_number(self._read_number()))
            elif char.isalpha():
                parts.append(char)
                self.index += 1
            elif char in "()[],:;.!?":
                parts.append(char)
                self.index += 1
            else:
                raise ValueError(f"unsupported math character: {char}")
        return _join(parts)

    def _command(self) -> str:
        start = self.index
        self.index += 1
        if self.index >= len(self.source):
            raise ValueError("incomplete LaTeX command")
        if not self.source[self.index].isalpha():
            symbol = self.source[self.index]
            self.index += 1
            if symbol in ",;:! ":
                return " "
            raise ValueError(f"unsupported LaTeX symbol: {symbol}")
        command_start = self.index
        while self.index < len(self.source) and self.source[self.index].isalpha():
            self.index += 1
        command = self.source[command_start:self.index]
        if command in _GREEK:
            return _GREEK[command]
        if command in _COMMANDS:
            return _COMMANDS[command]
        if command in {"left", "right"}:
            return ""
        if command == "frac":
            numerator = self._argument()
            denominator = self._argument()
            if numerator == "one" and denominator == "two":
                return "one half"
            return _join([numerator, "divided by", denominator])
        if command == "sqrt":
            degree = self._optional_brackets()
            radicand = self._argument()
            if degree:
                ordinal = _ORDINALS.get(degree, f"{degree}th")
                return _join([ordinal, "root of", radicand])
            return _join(["square root of", radicand])
        # Leave unknown commands intact by making the whole delimited expression fall back.
        self.index = start
        raise ValueError(f"unsupported LaTeX command: {command}")

    def _script(self, marker: str) -> str:
        base = self.source[:self.index].rstrip()
        self.index += 1
        value = self._argument()
        if marker == "_":
            if value == "0" or value == "zero":
                return "naught" if base.endswith(r"\mu") else "subscript zero"
            return _join(["subscript", value])
        if value == "two":
            return "squared"
        if value == "three":
            return "cubed"
        return _join(["to the power of", value])

    def _argument(self) -> str:
        while self.index < len(self.source) and self.source[self.index].isspace():
            self.index += 1
        if self.index >= len(self.source):
            raise ValueError("missing LaTeX argument")
        if self.source[self.index] == "{":
            return self._group()
        if self.source[self.index] == "\\":
            return self._command()
        if self.source[self.index].isdigit():
            return _number(self._read_number())
        value = self.source[self.index]
        self.index += 1
        return value

    def _group(self) -> str:
        if self.source[self.index] != "{":
            raise ValueError("expected a group")
        self.index += 1
        value = self.parse(stop="}")
        if self.index >= len(self.source):
            raise ValueError("unclosed LaTeX group")
        self.index += 1
        return value

    def _optional_brackets(self) -> str | None:
        while self.index < len(self.source) and self.source[self.index].isspace():
            self.index += 1
        if self.index >= len(self.source) or self.source[self.index] != "[":
            return None
        self.index += 1
        value = self.parse(stop="]")
        if self.index >= len(self.source):
            raise ValueError("unclosed root degree")
        self.index += 1
        return value

    def _read_number(self) -> str:
        start = self.index
        while self.index < len(self.source) and self.source[self.index].isdigit():
            self.index += 1
        return self.source[start:self.index]


def _number(value: str) -> str:
    number = int(value)
    if number < 10:
        return _DIGITS[value]
    if number in _SMALL_NUMBERS:
        return _SMALL_NUMBERS[number]
    if number < 100 and number % 10:
        tens, ones = divmod(number, 10)
        return f"{_SMALL_NUMBERS[tens * 10]} {_DIGITS[str(ones)]}"
    return " ".join(_DIGITS[digit] for digit in value)


def _join(parts: list[str]) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())
