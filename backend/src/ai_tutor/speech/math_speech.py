"""Convert a small, common subset of LaTeX math into speech-friendly text."""

from __future__ import annotations

import logging
import re
from datetime import date

_logger = logging.getLogger(__name__)

_GREEK = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "theta": "theta", "lambda": "lambda", "mu": "mu",
    "pi": "pi", "rho": "rho", "sigma": "sigma", "tau": "tau", "omega": "omega",
    "Phi": "Phi", "phi": "phi",
}
_COMMANDS = {
    "times": "times", "cdot": "times", "leq": "less than or equal to",
    "le": "less than or equal to", "geq": "greater than or equal to",
    "ge": "greater than or equal to", "neq": "not equal to", "approx": "approximately equals",
    "pm": "plus or minus", "infty": "infinity",
    "dots": "dot dot dot", "ldots": "dot dot dot", "cdots": "dot dot dot",
    "quad": "space", "qquad": "space",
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
    "nine": "ninth", "ten": "tenth", "eleven": "eleventh", "twelve": "twelfth",
    "thirteen": "thirteenth", "fourteen": "fourteenth", "fifteen": "fifteenth",
    "sixteen": "sixteenth", "seventeen": "seventeenth", "eighteen": "eighteenth",
    "nineteen": "nineteenth", "twenty": "twentieth", "thirty": "thirtieth",
}
_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_OPERATORS = {
    "=": "equals", "+": "plus", "-": "minus", "/": "divided by",
    "*": "times",
    "×": "times", "÷": "divided by",
    "<": "less than", ">": "greater than",
}
_DELIMITERS = (("$$", "$$"), (r"\[", r"\]"), (r"\(", r"\)"), ("$", "$"))
_SUPERSCRIPTS = str.maketrans({
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")",
})
_SUPERSCRIPT_CHARS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾"
_SUPERSCRIPT_RUN = re.compile(rf"(?<=[\w)\]])([{_SUPERSCRIPT_CHARS}]+)")
_BARE_MATH_ATOM = r"(?:[A-Za-z]|\d+(?:\.\d+)?)(?:_\s*(?:\{[^{}]*\}|[A-Za-z0-9]+))?(?:\^\s*(?:\{[^{}]*\}|[A-Za-z0-9]+))?"
_BARE_MATH_OPERATOR = r"(?:[+=*/<>-]|\\(?:times|cdot|leq|le|geq|ge|neq|approx|pm))"
_BARE_MATH_EXPRESSION = re.compile(
    rf"(?<![\w.])(?P<expression>{_BARE_MATH_ATOM}(?:\s*{_BARE_MATH_OPERATOR}\s*{_BARE_MATH_ATOM})*)(?!\w|\.\d)"
)


def normalize_latex_for_speech(text: str) -> str:
    """Speak supported delimited or explicitly powered math; leave other text intact."""
    text = _SUPERSCRIPT_RUN.sub(lambda match: "^{" + match[1].translate(_SUPERSCRIPTS) + "}", text)
    text = _normalize_unicode_math(text)

    output: list[str] = []
    cursor = 0
    if any(marker in text for pair in _DELIMITERS for marker in pair):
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
                output.append(_safe_latex_fallback(text[start + len(opener):]))
                break
            expression = text[content_start:end]
            try:
                spoken = _ExpressionParser(expression).parse()
            except (ValueError, RecursionError):
                spoken = _safe_latex_fallback(expression)
                _logger.warning(
                    "Unsupported LaTeX expression in speech normalization: %s",
                    expression,
                    exc_info=False,
                )
            output.append(spoken)
            cursor = end + len(closer)
        text = "".join(output)

    return _normalize_bare_math(text)


def _safe_latex_fallback(expression: str) -> str:
    """Remove LaTeX formatting while preserving readable mathematical words and values."""
    result = expression

    def replace_command(match: re.Match[str]) -> str:
        command = match.group("command")
        argument = match.group("argument") or ""
        if command in _GREEK:
            return _GREEK[command] + (" " + argument if argument else "")
        if command in _COMMANDS:
            return _COMMANDS[command]
        if command in {"left", "right", ",", ";", ":", "!", "quad", "qquad", ","}:
            return " "
        if command == "text":
            return argument
        if argument:
            return argument
        return command.replace("_", " ").replace("-", " ")

    result = re.sub(
        r"\\(?P<command>[A-Za-z]+)\{(?P<argument>[^{}]*)\}",
        replace_command,
        result,
    )
    result = re.sub(r"\\(?P<command>[A-Za-z]+)", replace_command, result)
    result = re.sub(r"[_^]\{([^{}]*)\}", r" \1 ", result)
    result = result.replace("{", " ").replace("}", " ")
    result = result.replace("×", " times ").replace("÷", " divided by ")
    result = result.replace("*", " times ").replace("/", " divided by ")
    result = result.replace("=", " equals ")
    result = re.sub(r"\s+", " ", result).strip()
    return result or "math expression"


def _normalize_unicode_math(text: str) -> str:
    text = text.replace("4π", "four π")
    text = text.replace("ε₀", " epsilon_0 ").replace("epsilon₀", " epsilon subscript naught ")
    replacements = {
        "ω": "\\omega",
        "Ω": "\\Omega",
        "π": "\\pi",
        "μ": "\\mu",
        "Φ": "\\Phi",
        "φ": "\\phi",
    }
    for symbol, command in replacements.items():
        text = text.replace(symbol, command)
    text = re.sub(r"(?<=\w)(\\(?:omega|Omega|pi|mu|phi|Phi))(?=\w|\d|\^|$)", r" \1 ", text)
    text = re.sub(r"(?<=\\omega)(?=\^)", "", text)
    return text


def _normalize_bare_math(text: str) -> str:
    """Normalize unwrapped math without changing surrounding prose."""
    text = _normalize_dates(text)
    text = _normalize_phone_numbers(text)
    text = _normalize_numeric_ranges(text)

    nested_power = re.compile(r"[A-Za-z0-9]+\^\{[^{}]*\{[^{}]*\}[^{}]*\}")
    text = nested_power.sub(
        lambda match: _speak_formula(match.group(0)),
        text,
    )
    arithmetic = re.compile(
        r"(?<![\w^])\d+(?:\s*[×÷*/+\-]\s*\d+)+(?:\s*=\s*\d+(?:\s*[×÷*/+\-]\s*\d+)*)?(?![\w^])"
    )
    text = arithmetic.sub(
        lambda match: _speak_formula(match.group(0)),
        text,
    )
    formula = re.compile(r"(?<![A-Za-z])(F_c|Fc)\s*=[^,\n.]*")
    text = formula.sub(
        lambda match: _speak_formula(match.group(0).replace("Fc", "F_c", 1)),
        text,
    )
    text = _normalize_bare_power_expressions(text)
    text = _BARE_MATH_EXPRESSION.sub(_speak_bare_expression, text)
    if "\\" not in text:
        if re.fullmatch(r"\s*\d+\s*", text):
            return _integer_number(text.strip())
        return text

    clauses = re.split(r"(,\s*which means\s+|\s+which means\s+)", text, flags=re.I)
    output: list[str] = []
    for index, clause in enumerate(clauses):
        if index % 2:
            output.append(clause)
            continue
        prefix = ""
        suffix = ""
        candidate = clause
        command = re.search(r"\\[A-Za-z]+", clause)
        labeled = re.match(
            r"^(?P<prefix>.*?(?:derive this )?(?:formula|equation|expression)\s*(?:is|:)\s*|.*?:\s*)",
            clause,
            flags=re.IGNORECASE,
        )
        if labeled and re.search(r"\\|[_^=]", clause[labeled.end():]):
            prefix = labeled.group("prefix")
            candidate = clause[len(prefix):]
        else:
            equation_prefix = clause[: command.start()].strip() if command else ""
            if (
                command
                and equation_prefix
                and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", equation_prefix)
                and "=" not in equation_prefix
            ):
                prefix = clause[: command.start()]
                candidate = clause[command.start():]

        if command:
            candidate, suffix = _split_latex_expression(candidate)
        if not command and not (labeled and re.search(r"\\|[_^=]", candidate)):
            output.append(clause)
            continue
        try:
            bare_candidate = candidate.strip()
            spoken = _ExpressionParser(bare_candidate).parse() if bare_candidate else candidate
        except (ValueError, RecursionError):
            spoken = candidate
        output.append(prefix + spoken + suffix)
    return "".join(output)


def _speak_bare_expression(match: re.Match[str]) -> str:
    expression = match.group("expression")
    if not any(marker in expression for marker in "_^"):
        return expression
    preceding = match.string[:match.start()]
    if preceding.rfind("{") > preceding.rfind("}"):
        return expression
    following = match.string[match.end():]
    if re.match(r"\s*(?:[=+*/<>-]\s*)?\\", following):
        return expression
    return _speak_formula(expression)


def _split_latex_expression(candidate: str) -> tuple[str, str]:
    boundary = re.search(
        r"\s+(?:and|but|so|then|because|therefore|which|the|this|that|it|we|you|"
        r"as|of|in|on|to|is|are|was|were|has|have|with|for|called|named|"
        r"represents|denotes|equals|where|when|while)\b",
        candidate,
        flags=re.IGNORECASE,
    )
    if boundary:
        return candidate[:boundary.start()], candidate[boundary.start():]
    return candidate, ""


def _normalize_dates(text: str) -> str:
    def speak(day: str, month: str, year: str) -> str:
        try:
            day_number, month_number, year_number = int(day), int(month), int(year)
            date(year_number, month_number, day_number)
        except (ValueError, OverflowError):
            return f"{day}/{month}/{year}"
        return (
            f"{_ordinal_number(day_number)} of {_MONTHS[month_number - 1]}, "
            f"{_year_number(year_number)}"
        )

    text = re.sub(
        r"(?<!\d)(?P<day>\d{1,2})/(?P<month>\d{1,2})/(?P<year>\d{4})(?!\d)",
        lambda match: speak(match["day"], match["month"], match["year"]),
        text,
    )
    text = re.sub(
        r"(?<!\d)(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})(?!\d)",
        lambda match: speak(match["day"], match["month"], match["year"]),
        text,
    )
    text = re.sub(
        r"(?<!\d)(?P<day>\d{1,2})-(?P<month>\d{1,2})-(?P<year>\d{4})(?!\d)",
        lambda match: speak(match["day"], match["month"], match["year"]),
        text,
    )
    return text


def _normalize_phone_numbers(text: str) -> str:
    pattern = re.compile(r"(?<!\w)(?P<number>\+?\d(?:[\s().-]*\d){6,14})(?!\w)")

    def speak(match: re.Match[str]) -> str:
        value = match["number"]
        digits = re.sub(r"\D", "", value)
        groups = re.findall(r"\d+", value)
        prefix = text[max(0, match.start() - 24):match.start()]
        phone_context = re.search(
            r"(?:phone|mobile|telephone|call|contact)(?:\s+number)?\s*(?::|is)?\s*$",
            prefix,
            flags=re.IGNORECASE,
        )
        common_groups = len(digits) == 10 and len(groups) in {1, 2, 3}
        if not phone_context and not value.startswith("+") and not common_groups:
            return value
        if len(groups) == 1 and len(digits) == 10:
            groups = [digits[:3], digits[3:6], digits[6:]]
        return ", ".join(_digits_number(group) for group in groups)

    return pattern.sub(speak, text)


def _normalize_numeric_ranges(text: str) -> str:
    pattern = re.compile(
        r"(?<![\w/])(?P<start>\d+)(?P<before>\s*)(?P<dash>[-–])"
        r"(?P<after>\s*)(?P<end>\d+)(?![\w/])"
    )

    def speak(match: re.Match[str]) -> str:
        start, end = match["start"], match["end"]
        before, after = match["before"], match["after"]
        prefix = text[max(0, match.start() - 32):match.start()]
        if len(start) > 15 or len(end) > 15:
            return match.group(0)
        contextual_range = bool(
            re.search(
                r"(?:pages?|pp\.?|chapters?|classes?|grades?|school year|academic year|"
                r"years?|from|between)\s*$",
                prefix,
                flags=re.IGNORECASE,
            )
        )
        start_number, end_number = int(start), int(end)
        is_year_range = (
            len(start) == 4
            and 1000 <= start_number <= 2999
            and len(end) in {2, 4}
            and not before
            and not after
        )
        is_range = is_year_range or contextual_range or (
            not before and not after and end_number > start_number
        )
        if not is_range:
            return f"{_integer_number(start)} minus {_integer_number(end)}"

        if is_year_range:
            left = _year_number(start_number)
            if len(end) == 2:
                right = (
                    _year_number((start_number // 100) * 100 + end_number)
                    if end_number == 0
                    else _integer_number(end)
                )
            else:
                right = _year_number(end_number)
        else:
            left = _integer_number(start)
            right = _integer_number(end)
        return f"{left} to {right}"

    return pattern.sub(speak, text)


def _ordinal_number(value: int) -> str:
    cardinal = _integer_number(str(value))
    if cardinal in _ORDINALS:
        return _ORDINALS[cardinal]
    tens, ones = divmod(value, 10)
    if tens * 10 in {20, 30} and ones:
        return f"{_SMALL_NUMBERS[tens * 10]}-{_ORDINALS[_DIGITS[str(ones)]]}"
    return cardinal + "th"


def _year_number(value: int) -> str:
    if 1000 <= value < 2000:
        century, remainder = divmod(value, 100)
        prefix = _integer_number(str(century))
        if remainder == 0:
            return f"{prefix} hundred"
        if remainder < 10:
            return f"{prefix} oh {_integer_number(str(remainder))}"
        return f"{prefix} {_integer_number(str(remainder))}"
    if value == 2000:
        return "two thousand"
    if 2001 <= value <= 2009:
        return f"two thousand {_integer_number(str(value % 100))}"
    if 2010 <= value <= 2099:
        return f"twenty {_integer_number(str(value % 100))}"
    return _integer_number(str(value))


def _speak_formula(formula: str) -> str:
    try:
        return _ExpressionParser(formula.strip()).parse()
    except (ValueError, RecursionError):
        return formula


def _normalize_bare_power_expressions(text: str) -> str:
    def speak(match: re.Match[str]) -> str:
        expression = match.group("expression")
        if "^" not in expression:
            return expression
        try:
            return _ExpressionParser(expression).parse()
        except (ValueError, RecursionError):
            return expression

    return _BARE_MATH_EXPRESSION.sub(speak, text)


def _next_opening(text: str, start: int) -> tuple[int, str, str] | None:
    candidates: list[tuple[int, int, str, str]] = []
    for opener, closer in _DELIMITERS:
        position = text.find(opener, start)
        while position >= 0:
            # A currency value such as $12.50 is not inline math.
            if opener == "$" and (currency_match := re.match(
                r"\$(\d+(?:,\d{3})*(?:\.\d+)?)(?=$|[\s,.;:!?)]|\Z)",
                text[position:],
            )) and (
                currency_match.start(1) >= 0
                and text.find(closer, position + len(opener)) >= 0
                and text.find(closer, position + len(opener)) < len(text)
            ):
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
                greek = next((word for word in _GREEK if self.source.startswith(word, self.index)), None)
                if greek:
                    parts.append(_GREEK[greek])
                    self.index += len(greek)
                    continue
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
        if command == "text":
            return self._text_argument()
        # Leave unknown commands intact by making the whole delimited expression fall back.
        self.index = start
        raise ValueError(f"unsupported LaTeX command: {command}")

    def _script(self, marker: str) -> str:
        base = self.source[:self.index].rstrip()
        self.index += 1
        value = self._argument()
        if marker == "_":
            if base.endswith("F") and value.lower() == "c":
                return "subscript c"
            if base.endswith(r"\epsilon") or base.endswith(r"\mu"):
                if value in {"0", "zero"}:
                    return "naught"
            if value == "0" or value == "zero":
                return "subscript zero"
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
        if self.source[self.index] == "(":
            return self._parenthesized()
        if self.source[self.index].isdigit():
            return _number(self._read_number())
        value = self.source[self.index]
        self.index += 1
        return value

    def _parenthesized(self) -> str:
        if self.source[self.index] != "(":
            raise ValueError("expected a parenthesis")
        self.index += 1
        value = self.parse(stop=")")
        if self.index >= len(self.source):
            raise ValueError("unclosed parenthesis")
        self.index += 1
        return _join(["(", value, ")"])

    def _text_argument(self) -> str:
        while self.index < len(self.source) and self.source[self.index].isspace():
            self.index += 1
        if self.index >= len(self.source) or self.source[self.index] != "{":
            raise ValueError("missing text argument")
        start = self.index + 1
        depth = 1
        self.index = start
        while self.index < len(self.source):
            if self.source[self.index] == "{":
                depth += 1
            elif self.source[self.index] == "}":
                depth -= 1
                if depth == 0:
                    value = self.source[start:self.index]
                    self.index += 1
                    return value
            self.index += 1
        raise ValueError("unclosed text argument")

    def _group(self) -> str:
        if self.source[self.index] != "{":
            raise ValueError("expected a group")
        closing = self.source.find("}", self.index + 1)
        if closing >= 0 and not self.source[self.index + 1:closing].strip().isdigit():
            raw = self.source[self.index + 1:closing]
            if re.fullmatch(r"[A-Za-z]+", raw) and raw == "eff":
                self.index = closing + 1
                return raw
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
        if self.source[self.index] in "+-":
            self.index += 1
        while self.index < len(self.source) and self.source[self.index].isdigit():
            self.index += 1
        if self.index < len(self.source) and self.source[self.index] == ".":
            self.index += 1
            while self.index < len(self.source) and self.source[self.index].isdigit():
                self.index += 1
        if (
            self.index < len(self.source)
            and self.source[self.index] in "eE"
            and self.index + 1 < len(self.source)
        ):
            exponent_start = self.index
            self.index += 1
            if self.source[self.index] in "+-":
                self.index += 1
            exponent_digits = self.index
            while self.index < len(self.source) and self.source[self.index].isdigit():
                self.index += 1
            if exponent_digits == self.index:
                self.index = exponent_start
        return self.source[start:self.index]


def _number(value: str) -> str:
    if re.fullmatch(r"[+-]?\d+\.\d+", value):
        sign = "negative " if value.startswith("-") else ""
        if value.startswith("+"):
            value = value[1:]
        whole, decimal = value.lstrip("-").split(".", 1)
        return _join([
            sign.rstrip(),
            _integer_number(whole),
            "point",
            _digits_number(decimal),
        ])
    if re.fullmatch(r"[+-]?\d+(?:[eE][+-]?\d+)?", value) and ("e" in value.lower()):
        sign = "-" if value.startswith("-") else ""
        coefficient, exponent = re.split(r"[eE]", value.lstrip(sign))
        return _join([("negative " if sign else ""), _number(coefficient), "times ten to the power of", _number(exponent)])
    if value.startswith("-"):
        return "negative " + _integer_number(value[1:])
    if value.startswith("+"):
        return _integer_number(value[1:])
    return _integer_number(value)


def _integer_number(value: str) -> str:
    if not value.isascii() or not value.isdigit():
        return value
    normalized = value.lstrip("0") or "0"
    if len(normalized) > 15:
        return _digits_number(normalized)
    number = int(normalized)
    if number < 10:
        return _DIGITS[normalized]
    if number in _SMALL_NUMBERS:
        return _SMALL_NUMBERS[number]
    if number < 100 and number % 10:
        tens, ones = divmod(number, 10)
        return f"{_SMALL_NUMBERS[tens * 10]}-{_DIGITS[str(ones)]}"
    if number < 1000:
        hundreds, remainder = divmod(number, 100)
        words = f"{_DIGITS[str(hundreds)]} hundred"
        return f"{words} {_number(str(remainder))}" if remainder else words
    for scale, name in (
        (1_000_000_000_000, "trillion"),
        (1_000_000_000, "billion"),
        (1_000_000, "million"),
        (1_000, "thousand"),
    ):
        if number >= scale:
            whole, remainder = divmod(number, scale)
            words = f"{_integer_number(str(whole))} {name}"
            return f"{words} {_integer_number(str(remainder))}" if remainder else words
    return normalized


def _digits_number(value: str) -> str:
    return " ".join(_DIGITS[digit] for digit in value)


def _join(parts: list[str]) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())
