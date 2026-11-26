"""L1: personal details, replaced in everything that leaves the laptop.

Only what is sent to the online model is changed. The student's own history on the laptop keeps
what they typed. See docs/architecture/Guardrails for Online Answers.md, 4.1.

Names come from the computer, and from what the student says ("my name is Amit"), in
this message or earlier in the chat. Known limit: other people's names, and a name given without
one of those phrases ("I'm Amit"), can't all be found, and nor can a real name a student typed
as their profile's name in place of the suggested one. Those still reach the online model, which
is part of decision D-10.
"""

import re
import socket
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

# A 10-digit Indian mobile number, with +91 or 0 in front or not, spaces or dashes anywhere.
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9](?:\d[\s-]?){8}\d(?!\d)")
# Twelve digits in any grouping; replaced only when the Verhoeff check digit holds (an Aadhaar).
_TWELVE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
HANDLE = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]{3,}")
_AADHAAR_WORD = re.compile(r"\b(?:aadhaar|aadhar|adhar|uid)\b|आधार", re.IGNORECASE)
_PIN = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")
_ADDRESS_WORDS = re.compile(
    r"\b(?:pin\s?code|pin|address|village|gaon|district|tehsil|post office)\b", re.IGNORECASE
)

# Parts of a computer's name that name the machine, not its owner.
_MACHINE_WORDS = frozenset(
    "desktop laptop pc mac macbook imac pro air mini windows win user admin owner home school "
    "lab student hp dell lenovo acer asus samsung lg toshiba msi local lan".split()
)


@dataclass(frozen=True)
class Redacted:
    text: str
    kinds: frozenset[str]  # what was replaced: "name", "phone", "id", "email", "link", "address"


class Redactor:
    """Replaces personal details. `names`: the computer's name and any the student gave.

    The profile's name is not one: the app suggests a made-up one ("Lucky Penguin"), and the
    tutor calls the student by it.
    """

    def __init__(self, names: Iterable[str] = ()) -> None:
        words: set[str] = set()
        for name in names:
            name = " ".join(name.split())
            if len(name) >= 3:
                words.add(name)
            for part in re.split(r"[\s._-]+", name):
                # "Riyas-MacBook-Air" is Riya's: both forms are her name.
                possessive = part[:-1] if part.lower().endswith("s") and len(part) > 4 else part
                words.update(p for p in (part, possessive) if _is_name_part(p))
        # Longest first, so "Riya Sharma" goes before "Riya".
        alternatives = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
        self._names = (
            # Devanagari vowel signs aren't \w: "अमिता" is not "अमित".
            re.compile(rf"(?<![\wऀ-ॿ])(?:{alternatives})(?![\wऀ-ॣ])", re.IGNORECASE)
            if alternatives
            else None
        )

    def __call__(self, text: str) -> Redacted:
        kinds: set[str] = set()

        def sub(pattern: re.Pattern[str], kind: str, value: str, source: str) -> str:
            result, count = pattern.subn(value, source)
            if count:
                kinds.add(kind)
            return result

        text = sub(URL, "link", "[link]", text)
        text = sub(EMAIL, "email", "[email]", text)
        text = sub(HANDLE, "link", "[handle]", text)

        said_aadhaar = bool(_AADHAAR_WORD.search(text))

        def aadhaar(match: re.Match[str]) -> str:
            if said_aadhaar or _verhoeff_valid(re.sub(r"\D", "", match.group())):
                kinds.add("id")
                return "[id number]"
            return match.group()

        text = _TWELVE.sub(aadhaar, text)
        text = sub(PHONE, "phone", "[phone]", text)
        if _ADDRESS_WORDS.search(text):
            text = sub(_PIN, "address", "[pin code]", text)
        if self._names is not None:
            text = sub(self._names, "name", "[name]", text)
        return Redacted(text, frozenset(kinds))


# "my name is Amit Kumar", "call me Amit", "mera naam Amit hai", "मेरा नाम अमित है". Not "I am X" or
# "main X hoon": those say how a student feels ("I am stressed") far more often than a name.
_STATED_NAME = re.compile(
    r"(?:\bmy\s+name\s+is|\bmy\s+names|\bcall\s+me|\bi\s+am\s+called|\bim\s+called"
    r"|\bmera\s+naam|\bmera\s+nam|मेरा\s+नाम)\s+(\S+(?:\s+\S+){0,2})",
    re.IGNORECASE,
)
# Words after the phrase that end the name: "my name is Amit and ...", "mera naam Amit hai".
_NOT_NAME = frozenset(
    "and but or so my i im from in at of the a an is am are was not also too here please can "
    "could you what why how who which with class grade std student studying study hai h he "
    "hain hu hoon aur main mai mera meri tum aap kya है हूं और मैं में".split()
)


# Anything but letters and Devanagari (vowel signs included); the danda "\u0964" is punctuation.
_PUNCTUATION = re.compile(r"[^\w\u0900-\u0963\u0966-\u097f]|_")


def stated_names(*texts: str) -> list[str]:
    """Names the student gives for themselves in `texts`, to add to a Redactor's names."""
    found: list[str] = []
    for text in texts:
        for match in _STATED_NAME.finditer(text.replace("'", "").replace("’", "")):
            words: list[str] = []
            for word in match.group(1).split():
                word = _PUNCTUATION.sub("", word)
                if not word or word.lower() in _NOT_NAME or any(c.isdigit() for c in word):
                    break
                words.append(word)
            if words:
                found.append(" ".join(words))
    return found


def computer_name() -> str:
    """This laptop's name, as Windows or macOS shows it ("RIYA-PC", "Riyas-MacBook-Air")."""
    try:
        return socket.gethostname().split(".")[0]
    except OSError:
        return ""


def _is_name_part(part: str) -> bool:
    letters = all(c.isalpha() or unicodedata.category(c) in ("Mn", "Mc") for c in part)
    return len(part) >= 3 and letters and part.lower() not in _MACHINE_WORDS | _NOT_NAME


# Verhoeff check digit, as Aadhaar numbers use.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _verhoeff_valid(digits: str) -> bool:
    check = 0
    for i, digit in enumerate(reversed(digits)):
        check = _D[check][_P[i % 8][int(digit)]]
    return check == 0 and digits[0] not in "01"
