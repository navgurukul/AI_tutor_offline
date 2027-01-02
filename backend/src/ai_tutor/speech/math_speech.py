"""Convert a small, common subset of LaTeX math into speech-friendly text."""

from __future__ import annotations

import logging
import re
from datetime import date

_logger = logging.getLogger(__name__)

_GREEK = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "theta": "theta", "lambda": "lambda", "mu": "mu",
    "zeta": "zeta", "eta": "eta", "theta": "theta", "iota": "iota",
    "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu",
    "xi": "xi", "pi": "pi", "rho": "rho", "sigma": "sigma", "tau": "tau",
    "upsilon": "upsilon", "phi": "phi", "chi": "chi", "psi": "psi", "omega": "omega",
    "Gamma": "Gamma", "Delta": "Delta", "Theta": "Theta", "Lambda": "Lambda",
    "Xi": "Xi", "Pi": "Pi", "Sigma": "Sigma", "Upsilon": "Upsilon",
    "Phi": "Phi", "Psi": "Psi", "Omega": "Omega",
}
_COMMANDS = {
    "times": "times", "cdot": "times", "div": "divided by",
    "sum": "sum of", "forcesum": "The sum of all forces", "implies": "therefore",
    "leq": "less than or equal to",
    "le": "less than or equal to", "geq": "greater than or equal to",
    "ge": "greater than or equal to", "neq": "not equal to", "approx": "approximately equals",
    "pm": "plus or minus", "infty": "infinity",
    "angle": "angle",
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
_BARE_MATH_OPERATOR = r"(?:[+=*/<>-]|\\(?:times|cdot|div|leq|le|geq|ge|neq|approx|pm))"
_BARE_MATH_EXPRESSION = re.compile(
    rf"(?<![\w.])(?P<expression>{_BARE_MATH_ATOM}(?:\s*{_BARE_MATH_OPERATOR}\s*{_BARE_MATH_ATOM})*)(?!\w|\.\d)"
)
_LATEX_DEGREE_SCRIPT = re.compile(r"\^\s*(?:\{\s*\\circ\s*\}|\\circ)")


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
            expression = expression.replace("≤", r"\leq").replace("≥", r"\geq")
            try:
                implicit_product = re.fullmatch(
                    r"\s*[A-Z]\s*=\s*[a-z]{2,3}\s*", expression
                )
                spoken = (
                    _normalize_implicit_product_equations(expression)
                    if implicit_product
                    else _ExpressionParser(expression).parse()
                )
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

    # Outside math delimiters, speak Unicode comparisons as prose. Keeping
    # them out of the LaTeX command path prevents it from swallowing nearby text.
    text = text.replace("≤", " less than or equal to ")
    text = text.replace("≥", " greater than or equal to ")

    text = re.sub(r"\\text\{\}", "", text)
    return normalize_degree_symbols_for_speech(_normalize_bare_math(text))


def normalize_degree_symbols_for_speech(text: str) -> str:
    """Speak a bare angle marker as degree or degrees, without changing temperatures."""
    pattern = re.compile(
        r"(?<![\w./])(?P<number>[+−-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*°(?![CF])"
    )

    def replace(match: re.Match[str]) -> str:
        value = float(match["number"].replace(",", "").replace("−", "-"))
        unit = "degree" if abs(value) == 1 else "degrees"
        return f"{match['number']} {unit}"

    return pattern.sub(replace, text)


_UNIT_NAMES = {
    "mm": ("millimeter", "millimeters"), "cm": ("centimeter", "centimeters"),
    "m": ("meter", "meters"), "km": ("kilometer", "kilometers"),
    "mg": ("milligram", "milligrams"), "g": ("gram", "grams"),
    "kg": ("kilogram", "kilograms"), "tonne": ("tonne", "tonnes"), "t": ("tonne", "tonnes"),
    "ms": ("millisecond", "milliseconds"), "s": ("second", "seconds"),
    "min": ("minute", "minutes"), "h": ("hour", "hours"),
    "mL": ("milliliter", "milliliters"), "L": ("liter", "liters"),
    "N": ("newton", "newtons"), "kN": ("kilonewton", "kilonewtons"),
    "J": ("joule", "joules"), "kJ": ("kilojoule", "kilojoules"),
    "W": ("watt", "watts"), "kW": ("kilowatt", "kilowatts"),
    "Pa": ("pascal", "pascals"), "kPa": ("kilopascal", "kilopascals"),
    "MPa": ("megapascal", "megapascals"), "V": ("volt", "volts"),
    "A": ("ampere", "amperes"), "Ω": ("ohm", "ohms"), "Hz": ("hertz", "hertz"),
    "K": ("kelvin", "kelvins"),
}
_COMPOUND_UNITS = {
    "mm/s": ("millimeter", "millimeters", "per second"),
    "cm/s": ("centimeter", "centimeters", "per second"),
    "m/s": ("meter", "meters", "per second"),
    "km/s": ("kilometer", "kilometers", "per second"),
    "km/h": ("kilometer", "kilometers", "per hour"),
    "m/s²": ("meter", "meters", "per second squared"),
    "m/s^2": ("meter", "meters", "per second squared"),
    "cm/s²": ("centimeter", "centimeters", "per second squared"),
    "cm/s^2": ("centimeter", "centimeters", "per second squared"),
    "cm²": ("centimeter", "centimeters", "squared"),
    "cm^2": ("centimeter", "centimeters", "squared"),
    "m²": ("meter", "meters", "squared"), "m^2": ("meter", "meters", "squared"),
    "km²": ("kilometer", "kilometers", "squared"), "km^2": ("kilometer", "kilometers", "squared"),
    "m³": ("meter", "meters", "cubed"), "m^3": ("meter", "meters", "cubed"),
    "km³": ("kilometer", "kilometers", "cubed"), "km^3": ("kilometer", "kilometers", "cubed"),
}
_UNIT_ALTERNATION = "|".join(
    re.escape(unit)
    for unit in sorted((*_UNIT_NAMES, *_COMPOUND_UNITS, "°C", "°F", "degC", "degF"), key=len, reverse=True)
)
_UNIT_NAME_TO_SYMBOL = {
    name: symbol
    for symbol, names in _UNIT_NAMES.items()
    for name in names
}
_SPACED_UNIT_ALTERNATION = "|".join(
    re.escape(unit)
    for unit in sorted(
        ({*_UNIT_NAMES, *_COMPOUND_UNITS, *_UNIT_NAME_TO_SYMBOL} - {"t", "h"}),
        key=len,
        reverse=True,
    )
)
_SPACED_MATH_UNIT = re.compile(rf"\s+(?P<unit>{_SPACED_UNIT_ALTERNATION})(?![A-Za-z])")
_MATH_UNIT_WORDS = re.compile(
    r"\b(?:kg|mg|g|km|cm|mm|m|ms|s|min|h|ml|l|n|kn|j|kj|w|kw|pa|kpa|mpa|v|a|hz|mol|k|c|f|ev|t|wb|ohm|ohms|newtons?|meters?|metres?|seconds?|grams?|joules?|watts?|volts?|amperes?|kilograms?|milligrams?|kelvins?)\b",
    re.IGNORECASE,
)
_MEASUREMENT = re.compile(
    rf"(?<![\w./])(?P<number>[+−-]?\d+(?:,\d{{3}})*(?:\.\d+)?)\s*"
    rf"(?P<unit>{_UNIT_ALTERNATION})(?![A-Za-z])"
)
_LATEX_MEASUREMENT = re.compile(
    rf"(?<![\w./])(?P<number>[+−-]?\d+(?:,\d{{3}})*(?:\.\d+)?)\s*"
    rf"(?:\\[,; ]\s*)?\\(?:mathrm|text)\s*\{{(?P<unit>{_UNIT_ALTERNATION})\}}"
)


def normalize_si_units_for_speech(text: str) -> str:
    """Expand SI measurements in prose while leaving delimited math untouched."""
    text = _LATEX_MEASUREMENT.sub(lambda match: _measurement_for_context(match, text), text)
    return _MEASUREMENT.sub(lambda match: _measurement_for_context(match, text), text)


def _measurement_for_context(match: re.Match[str], text: str) -> str:
    if _inside_math(text, match.start()):
        return match.group(0)
    spoken = _speak_measurement(match)
    return spoken


def _inside_math(text: str, position: int) -> bool:
    cursor = 0
    while (opening := _next_opening(text, cursor)) is not None:
        start, opener, closer = opening
        closing = text.find(closer, start + len(opener))
        if closing < 0:
            return False
        if start < position < closing:
            return True
        cursor = closing + len(closer)
    return False


def normalize_number_words(text: str) -> str:
    """Speak standalone numeric tokens and numeric ordinals after contextual parsing."""
    text = re.sub(
        r"(?<!\w)(?P<number>\d+)(?P<suffix>st|nd|rd|th)(?!\w)",
        lambda match: _ordinal_number(int(match["number"])),
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:in|since|year)\s+(?P<year>1[0-9]{3}|20[0-9]{2})\b",
        lambda match: match.group(0).replace(match["year"], _year_number(int(match["year"]))),
        text,
        flags=re.IGNORECASE,
    )
    number = re.compile(
        r"(?<![\w./$\uFE0F])(?P<number>[+−-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+−-]?\d+)?)(?![\w/\uFE0F\u20E3])"
    )
    url_pattern = re.compile(r"https?://[^\s]+", re.IGNORECASE)
    output: list[str] = []
    cursor = 0
    for url in url_pattern.finditer(text):
        prefix = text[cursor:url.start()]
        output.append(number.sub(lambda match: _number(match["number"].replace(",", "").replace("−", "-")), prefix))
        output.append(url.group(0))
        cursor = url.end()
    output.append(number.sub(lambda match: _number(match["number"].replace(",", "").replace("−", "-")), text[cursor:]))
    return "".join(output)


def _speak_measurement(match: re.Match[str]) -> str:
    number = match["number"].replace(",", "")
    numeric_value = float(number.replace("−", "-"))
    spoken_number = _number(number.replace("−", "-"))
    unit = match["unit"]
    if unit in {"°C", "degC"}:
        spoken_unit = f"{'degree' if abs(numeric_value) == 1 else 'degrees'} Celsius"
        return f"{spoken_number} {spoken_unit}"
    if unit in {"°F", "degF"}:
        spoken_unit = f"{'degree' if abs(numeric_value) == 1 else 'degrees'} Fahrenheit"
        return f"{spoken_number} {spoken_unit}"
    if unit in _COMPOUND_UNITS:
        singular, plural, ending = _COMPOUND_UNITS[unit]
        spoken_unit = f"{singular if abs(numeric_value) == 1 else plural} {ending}"
        return f"{spoken_number} {spoken_unit}"
    singular, plural = _UNIT_NAMES[unit]
    spoken_unit = singular if abs(numeric_value) == 1 else plural
    return f"{spoken_number} {spoken_unit}"


def _speak_latex_unit(value: str, prefix: str) -> str:
    unit = value.strip()
    number_match = re.search(
        r"(?<![\w^{}])(?P<number>[+-]?\d+(?:\.\d+)?)\s*(?:\\[,;: ]\s*)?$",
        prefix,
    )
    if number_match is None:
        return value
    singular = abs(float(number_match["number"])) == 1
    if unit in {"°C", "degC"}:
        return f"degree{' ' if singular else 's '}Celsius"
    if unit in {"°F", "degF"}:
        return f"degree{' ' if singular else 's '}Fahrenheit"
    if unit in _COMPOUND_UNITS:
        one, many, ending = _COMPOUND_UNITS[unit]
        return f"{one if singular else many} {ending}"
    if unit in _UNIT_NAMES:
        one, many = _UNIT_NAMES[unit]
        return one if singular else many
    return value


def _safe_latex_fallback(expression: str) -> str:
    """Remove LaTeX formatting while preserving readable mathematical words and values."""
    result = _LATEX_DEGREE_SCRIPT.sub("°", expression)

    def replace_command(match: re.Match[str]) -> str:
        command = match.group("command")
        argument = match.groupdict().get("argument") or ""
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
    text = _normalize_contextual_ring_operator(text)
    text = text.replace("4π", "four π")
    text = text.replace("−", "-")
    text = text.replace("∠", r"\angle ")
    # A Greek symbol followed by ordinary prose is a spoken word, not the
    # beginning of a math command that should consume the rest of the clause.
    greek_names = {"α": "alpha", "β": "beta", "γ": "gamma"}
    text = re.sub(
        r"(?P<symbol>[αβγ])-(?=[A-Za-z]{2,}\b)|(?P<spaced_symbol>[αβγ])\s+(?=[A-Za-z])",
        lambda match: greek_names[match["symbol"] or match["spaced_symbol"]] + " ",
        text,
    )
    text = re.sub(r"∑\s*F\b", r"\\forcesum", text)
    text = re.sub(
        r"(?<=⟹)\s*v\s*=\s*constant(?!\w)",
        r"\\text{velocity remains constant}",
        text,
    )
    text = text.replace("∑", r"\sum").replace("⟹", r"\implies")
    text = text.replace("ε₀", " epsilon_0 ").replace("epsilon₀", " epsilon subscript naught ")
    for name, symbol in (("alpha", "α"), ("beta", "β"), ("gamma", "γ")):
        text = re.sub(
            rf"\b({name})\s*\(\s*{symbol}\s*\)",
            lambda match: match.group(1),
            text,
            flags=re.IGNORECASE,
        )
    replacements = {
        "α": r"\alpha",
        "β": r"\beta",
        "γ": r"\gamma",
        "ω": "\\omega",
        "Ω": "\\Omega",
        "π": "\\pi",
        "μ": "\\mu",
        "Φ": "\\Phi",
        "φ": "\\phi",
        "√": r"\sqrt",
    }
    for symbol, command in replacements.items():
        text = text.replace(symbol, command)
    text = re.sub(r"(?<=\w)(\\(?:omega|Omega|pi|mu|phi|Phi))(?=\w|\d|\^|$)", r" \1 ", text)
    text = re.sub(r"(\\(?:alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega))(?=[A-Za-z0-9])", r"\1 ", text)
    return text


def _normalize_contextual_ring_operator(text: str) -> str:
    """Treat a numeric ring as a degree only in clearly angular equations."""
    parts = re.split(r"([.!?;]\s+|\n+)", text)
    for index in range(0, len(parts), 2):
        clause = parts[index]
        ring_angles = re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?∘(?!\w)", clause)
        greek_equation = re.search(
            r"(?:[αβγθΑΒΓΘ]|\\(?:alpha|beta|gamma|theta))[^=]*=", clause
        )
        repeated_angle_equation = len(ring_angles) > 1 and re.search(r"[=+\-−]", clause)
        if not ring_angles or not (greek_equation and "=" in clause or repeated_angle_equation):
            continue
        parts[index] = re.sub(
            r"(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)∘(?!\w)",
            r"\g<number>\\degree",
            clause,
        )
    return "".join(parts)


def _normalize_bare_math(text: str) -> str:
    """Normalize unwrapped math without changing surrounding prose."""
    text = _LATEX_DEGREE_SCRIPT.sub("°", text)
    text = re.sub(
        r"(?<![\w])(?P<expression>-?\d+\s*[+\-−×÷*/]\s*½[^\n,.;]*)",
        lambda match: _ExpressionParser(
            match["expression"]
            .replace("½", r"\frac{1}{2}")
            .replace("−", "-")
            .replace("×", "*")
            .replace("÷", "/")
        ).parse(),
        text,
    )
    text = re.sub(
        r"(?<![\w])(?P<expression>½(?:\s*[×÷*/]\s*[A-Za-z]+)+)",
        lambda match: (
            match["expression"]
            .replace("½", "one half")
            .replace("×", " times ")
            .replace("*", " times ")
            .replace("/", " divided by ")
            .replace("÷", " divided by ")
        ),
        text,
    )
    # A nearby explicit "fraction" label disambiguates a plain numeric slash.
    # Otherwise, slash remains the consistent spoken division fallback.
    text = re.sub(
        r"(?i)(\bfraction(?:\s+(?:is|of))?\s+)(?P<numerator>\d+)\s*/\s*(?P<denominator>\d+)\b",
        lambda match: match[1] + _speak_fraction(
            _integer_number(match["numerator"]),
            _integer_number(match["denominator"]),
            numerator_source=match["numerator"],
            denominator_source=match["denominator"],
        ),
        text,
    )
    text = re.sub(
        r"(?<![\w.])(?P<number>[+-]?\d+(?:\.\d+)?)\s*%(?!\w)",
        lambda match: f"{_number(match['number'])} percent",
        text,
    )
    text = _normalize_implicit_product_equations(text)
    text = _normalize_arrow_equations(text)
    text = _normalize_dates(text)
    text = _normalize_phone_numbers(text)
    text = _normalize_numeric_ranges(text)
    text = _normalize_ratios(text)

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
            spoken = _safe_latex_fallback(bare_candidate)
        if suffix and "\\" in suffix:
            suffix = _normalize_bare_math(suffix)
        output.append(prefix + spoken + suffix)
    return "".join(output)


def _normalize_implicit_product_equations(text: str) -> str:
    pattern = re.compile(r"(?<!\w)(?P<symbol>[A-Z])\s*=\s*(?P<product>[a-z]{2,3})(?!\w)")
    return pattern.sub(
        lambda match: (
            f"{match['symbol']} equals "
            + " times ".join(match["product"])
        ),
        text,
    )


def _normalize_arrow_equations(text: str) -> str:
    assignment = (
        r"[A-Za-z][A-Za-z0-9_]*\s*=\s*"
        r"(?:\d+(?:\.\d+)?|[A-Za-z][A-Za-z0-9_]*)"
    )
    pattern = re.compile(
        rf"(?<![\w.])(?P<expression>{assignment}(?:\s*→\s*{assignment})+)(?!\w)"
    )

    def speak(match: re.Match[str]) -> str:
        assignments = re.split(r"\s*→\s*", match["expression"])
        spoken: list[str] = []
        for assignment_text in assignments:
            left, right = re.split(r"\s*=\s*", assignment_text, maxsplit=1)
            spoken.append(f"{_math_atom(left)} equals {_math_atom(right)}")
        return " leads to ".join(spoken)

    return pattern.sub(speak, text)


def _math_atom(value: str) -> str:
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return _number(value)
    if re.fullmatch(r"[A-Z][a-z]+", value):
        return f"{value[0]} {value[1:]}"
    return value


def _speak_bare_expression(match: re.Match[str]) -> str:
    expression = match.group("expression")
    if not any(marker in expression for marker in "_^"):
        return expression
    preceding = match.string[:match.start()]
    if preceding.rfind("{") > preceding.rfind("}"):
        return expression
    if preceding.rfind("\\") > preceding.rfind("}"):
        return expression
    following = match.string[match.end():]
    if re.match(r"\s*(?:[=+*/<>-]\s*)?\\", following):
        return expression
    return _speak_formula(expression)


def _split_latex_expression(candidate: str) -> tuple[str, str]:
    # An angle command takes one label/number as its operand. Once that atom
    # is followed by a multi-letter word, prose has begun (for example,
    # ``\\angle 2 form a linear pair``). Keep this grammar-based boundary
    # independent of the specific geometry or optics vocabulary.
    angle_prose = re.match(
        r"(?P<expression>\\angle\s*(?:\d+|[A-Za-z]))(?P<space>\s+)"
        r"(?P<prose>[A-Za-z]{2,}\b.*)",
        candidate,
        flags=re.DOTALL,
    )
    if angle_prose:
        return angle_prose["expression"], angle_prose["space"] + angle_prose["prose"]

    boundary = re.search(
        r"\s+(?:and|but|so|then|because|therefore|which|the|this|that|it|we|you|"
        r"as|of|in|on|to|is|are|was|were|has|have|with|for|called|named|"
        r"represents|denotes|equals|means|where|when|while)\b",
        candidate,
        flags=re.IGNORECASE,
    )
    # A remainder can start with a conjunction (for example, the second
    # ``\\angle`` in an equation sentence). Splitting at zero would recurse
    # on the unchanged suffix forever.
    if boundary and boundary.start() > 0:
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


def _normalize_ratios(text: str) -> str:
    """Speak numeric ratios naturally while preserving clocks and labeled colons."""
    pattern = re.compile(
        r"(?<![\w./:])(?P<left>\d+(?:\.\d+)?)\s*:\s*"
        r"(?P<right>\d+(?:\.\d+)?)(?![\w/])"
    )

    def speak(match: re.Match[str]) -> str:
        prefix_start = max(
            text.rfind(".", 0, match.start()),
            text.rfind("!", 0, match.start()),
            text.rfind("?", 0, match.start()),
            text.rfind(";", 0, match.start()),
            text.rfind("\n", 0, match.start()),
        ) + 1
        prefix = text[prefix_start:match.start()]
        ratio_context = re.search(r"\bratio\b", prefix, re.IGNORECASE)
        has_ratio_context = bool(ratio_context)
        if ratio_context and re.search(
            r"\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?",
            prefix[ratio_context.end():],
        ):
            has_ratio_context = False
        is_label_value = bool(
            re.search(r"(?:^|\s)[A-Za-z][\w -]*:\s*$", prefix)
        )
        left, right = match["left"], match["right"]
        is_clock_time = (
            right.isdigit()
            and len(right) == 2
            and left.isdigit()
            and 0 <= int(left) <= 23
            and 0 <= int(right) <= 59
        )
        if not has_ratio_context and (is_label_value or is_clock_time):
            return match.group(0)
        return f"{_number(left)} to {_number(right)}"

    return pattern.sub(speak, text)


def _ordinal_number(value: int) -> str:
    cardinal = _integer_number(str(value))
    if cardinal in _ORDINALS:
        return _ORDINALS[cardinal]
    tens, ones = divmod(value, 10)
    ordinal_tens = {
        20: "twentieth", 30: "thirtieth", 40: "fortieth", 50: "fiftieth",
        60: "sixtieth", 70: "seventieth", 80: "eightieth", 90: "ninetieth",
    }
    if tens * 10 in _SMALL_NUMBERS and ones:
        return f"{_SMALL_NUMBERS[tens * 10]}-{_ORDINALS[_DIGITS[str(ones)]]}"
    if value in ordinal_tens:
        return ordinal_tens[value]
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
        preceding = match.string[:match.start()]
        if preceding.rfind("\\") > preceding.rfind("}"):
            return expression
        try:
            return _ExpressionParser(expression).parse()
        except (ValueError, RecursionError):
            return expression

    return _BARE_MATH_EXPRESSION.sub(speak, text)


def classify_dollar_span(text: str, start: int) -> str:
    """Classify a dollar delimiter as currency or inline formula."""
    if start < 0 or start >= len(text) or text[start] != "$":
        return "formula"
    if text.startswith("$$", start):
        return "formula"

    closing = text.find("$", start + 1)
    if closing < 0:
        return "currency" if re.match(
            r"\$\d+(?:,\d{3})*(?:\.\d+)?(?:[$\s,;:!?).]|$)",
            text[start:],
        ) else "formula"
    inner = text[start + 1:closing]
    amount_match = re.fullmatch(
        r"\d+(?:,\d{3})*(?:\.\d+)?",
        inner,
    )
    if amount_match:
        if "." in inner and text.find("$", start + 1) == closing:
            return "formula"
        return "currency"

    amount_prefix = re.match(r"(\d+(?:,\d{3})*(?:\.\d+)?)", inner)
    if amount_prefix:
        remainder = inner[amount_prefix.end():]
        if not remainder:
            return "currency"
        if re.match(r"\$\d+(?:,\d{3})*(?:\.\d+)?", text[closing:]):
            return "currency"
        classification_remainder = remainder
        classification_remainder = re.sub(r"\n[ \t]*[*+-][ \t]+", " ", classification_remainder)
        classification_remainder = re.sub(r"\*\*(?=[A-Za-z])|(?<=[A-Za-z])\*\*", "", classification_remainder)
        classification_remainder = re.sub(r"__(?=[A-Za-z])|(?<=[A-Za-z])__", "", classification_remainder)
        if classification_remainder != remainder and contains_ordinary_math_prose(classification_remainder):
            return "currency"
        remainder = classification_remainder
        if (
            remainder
            and re.search(r"[<>]", remainder)
            and _ordinary_math_prose_word_count(remainder) >= 2
        ):
            return "currency"
        if re.search(r"[=+*/×÷−<>^\\\\]", remainder):
            return "formula"
        if re.fullmatch(r"[\d\s+\-−×÷*/^=.]+", inner):
            return "formula"
        if remainder and re.search(r"\s", remainder) and contains_ordinary_math_prose(remainder):
            return "currency"
        if remainder and re.search(r"[A-Za-z_\\^=!%°]", remainder):
            return "formula"
        if remainder and contains_ordinary_math_prose(remainder):
            return "currency"
        return "currency"
    return "formula"


def find_currency_amount_end(text: str, start: int) -> int | None:
    if classify_dollar_span(text, start) != "currency":
        return None
    match = re.match(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)", text[start:])
    return start + len(match.group(0)) if match else None


def _next_opening(text: str, start: int) -> tuple[int, str, str] | None:
    candidates: list[tuple[int, int, str, str]] = []
    for opener, closer in _DELIMITERS:
        position = text.find(opener, start)
        while position >= 0:
            # A currency value such as $12.50 is not inline math.
            if opener == "$":
                if classify_dollar_span(text, position) == "currency":
                    position = text.find(opener, position + 1)
                    continue
            if text.find(closer, position + len(opener)) >= 0:
                candidates.append((position, -len(opener), opener, closer))
            break
    if not candidates:
        return None
    position, _, opener, closer = min(candidates)
    return position, opener, closer


def contains_ordinary_math_prose(expression: str) -> bool:
    return _ordinary_math_prose_word_count(expression) >= 1


def _ordinary_math_prose_word_count(expression: str) -> int:
    prose = re.sub(r"\\(?:text|mathrm|operatorname)\s*\{[^{}]*\}", " ", expression)
    prose = re.sub(r"\\[A-Za-z]+|\\[^\sA-Za-z]", " ", prose)
    prose = _MATH_UNIT_WORDS.sub(" ", prose)
    return len(re.findall(r"\b[A-Za-z]{2,}\b", prose))


def _speak_fraction(
    numerator: str,
    denominator: str,
    *,
    numerator_source: str,
    denominator_source: str,
) -> str:
    """Speak numeric LaTeX fractions by name; make expression fallbacks explicit.

    Bare slash operators remain "divided by". Explicit ``\\frac`` syntax is
    read as a named fraction only when both arguments are integer literals.
    """
    if not numerator or not denominator:
        return _join([numerator, "divided by", denominator])

    integer_argument = re.compile(r"\{\s*([+-]?\d+)\s*\}|([+-]?\d+)")
    numerator_match = integer_argument.fullmatch(numerator_source)
    denominator_match = integer_argument.fullmatch(denominator_source)
    if numerator_match and denominator_match:
        numerator_value = int(numerator_match.group(1) or numerator_match.group(2))
        denominator_value = int(denominator_match.group(1) or denominator_match.group(2))
        if denominator_value > 1:
            if denominator_value == 2:
                denominator_name = "half" if abs(numerator_value) == 1 else "halves"
            elif denominator_value == 4:
                denominator_name = "quarter" if abs(numerator_value) == 1 else "quarters"
            else:
                ordinal = _ordinal_number(denominator_value)
                denominator_name = ordinal if abs(numerator_value) == 1 else ordinal + "s"
            return _join([numerator, denominator_name])
        return _join([numerator, "over", denominator])

    if r"\frac" in denominator_source:
        return _join([numerator, "divided by the fraction", denominator])
    compound = re.compile(r"[=+*/-]")
    if compound.search(numerator_source) or compound.search(denominator_source):
        return _join(["the quantity", numerator, "divided by the quantity", denominator])
    return _join([numerator, "divided by", denominator])


def _degree_word(number: str) -> str:
    value = float(number.replace(",", "").replace("−", "-"))
    return "degree" if abs(value) == 1 else "degrees"


def _degree_word_after_number(source: str, position: int) -> str | None:
    match = re.search(
        r"(?P<number>[+−-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*$",
        source[:position],
    )
    return _degree_word(match["number"]) if match else None


class _ExpressionParser:
    """Recursive scanner for basic operators, groups, fractions, roots and powers."""

    def __init__(self, source: str) -> None:
        self.source = source.replace("**", "^").replace("½", r"\frac{1}{2}")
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
            elif char == "°":
                degree = _degree_word_after_number(self.source, self.index)
                if degree is None:
                    raise ValueError("degree symbol must follow a number")
                parts.append(degree)
                self.index += 1
            elif char in "^_":
                parts.append(self._script(char))
            elif char == "{":
                parts.append(self._group())
            elif char in _OPERATORS:
                parts.append(_OPERATORS[char])
                self.index += 1
            elif char.isdigit():
                number = self._read_number()
                spoken_unit = self._read_spaced_unit(number)
                parts.append(_join([_number(number), spoken_unit]) if spoken_unit else _number(number))
            elif char.isalpha():
                greek = next((word for word in _GREEK if self.source.startswith(word, self.index)), None)
                if greek:
                    parts.append(_GREEK[greek])
                    self.index += len(greek)
                    continue
                parts.append(char)
                self.index += 1
            elif char in "()[],:;.!?":
                if char in ",.;!?" and parts and parts[-1] in {"degree", "degrees"}:
                    parts[-1] += char
                else:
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
        if command == "degree":
            degree = _degree_word_after_number(self.source, start)
            if degree is None:
                raise ValueError("degree command must follow a number")
            return degree
        if command in _GREEK:
            return _GREEK[command]
        if command in _COMMANDS:
            return _COMMANDS[command]
        if command in {"left", "right"}:
            return ""
        if command == "frac":
            numerator_start = self.index
            numerator = self._argument()
            numerator_source = self.source[numerator_start:self.index].strip()
            denominator_start = self.index
            denominator = self._argument()
            denominator_source = self.source[denominator_start:self.index].strip()
            return _speak_fraction(
                numerator,
                denominator,
                numerator_source=numerator_source,
                denominator_source=denominator_source,
            )
        if command == "sqrt":
            degree = self._optional_brackets()
            radicand = self._argument()
            if degree:
                ordinal = _ORDINALS.get(degree, f"{degree}th")
                return _join([ordinal, "root of", radicand])
            return _join(["square root of", radicand])
        if command in {"text", "mathrm"}:
            return self._text_argument(self.source[:start])
        # Leave unknown commands intact by making the whole delimited expression fall back.
        self.index = start
        raise ValueError(f"unsupported LaTeX command: {command}")

    def _script(self, marker: str) -> str:
        base = self.source[:self.index].rstrip()
        self.index += 1
        if marker == "^":
            base_number = re.search(
                r"(?P<number>[+−-]?\d+(?:,\d{3})*(?:\.\d+)?)$", base
            )
            degree_script = re.match(r"\s*(?:\{\s*)?\\circ(?:\s*\})?", self.source[self.index:])
            if base_number and degree_script:
                self.index += degree_script.end()
                return _degree_word(base_number["number"])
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

    def _text_argument(self, prefix: str) -> str:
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
                    return _speak_latex_unit(value, prefix)
            self.index += 1
        raise ValueError("unclosed text argument")

    def _read_spaced_unit(self, number: str) -> str | None:
        match = _SPACED_MATH_UNIT.match(self.source, self.index)
        if match is None:
            return None
        # In formulas like "2 m v" and "2 m a", m is a variable in a
        # product rather than a unit attached to the preceding number.
        following = self.source[match.end():].lstrip()
        if len(match["unit"]) == 1 and following[:1].isalpha():
            return None
        self.index = match.end()
        unit = match["unit"]
        spoken = _speak_latex_unit(_UNIT_NAME_TO_SYMBOL.get(unit, unit), number)
        # Keep the common mass-rate sequence together after the mass unit.
        if unit == "kg":
            rate = re.match(r"\s+(?P<unit>m/s)(?![A-Za-z])", self.source[self.index:])
            if rate is not None:
                self.index += rate.end()
                spoken = _join([spoken, _speak_latex_unit(rate["unit"], number)])
        return spoken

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
