# backend\src\ai_tutor\api\schemas\common.py
"""Types shared by the HTTP models (03 §1)."""

import re
from typing import Annotated, Literal

from fastapi import Path, Query
from pydantic import AliasChoices, BaseModel, BeforeValidator, Field, StringConstraints

from ai_tutor.tutor.records import (
    INTEREST_MAX_CHARS,
    MAX_CLASS,
    MAX_INTERESTS,
    MAX_NOTES,
    NOTE_MAX_CHARS,
    MIN_CLASS,
    TITLE_MAX_CHARS,
)

HEX_ID_PATTERN = r"^[0-9a-f]{32}$"

# Every patterned field has an example: otherwise Swagger UI makes up a random string matching it.
HexId = Annotated[str, Field(pattern=HEX_ID_PATTERN, examples=["01a1304d4b95740e91424ac7f7dbbd39"])]
HexIdPath = Annotated[str, Path(pattern=HEX_ID_PATTERN)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, description="How many items to skip, for paging.")]

# A student's CBSE class. Requests may send it as `class` too.
CLASS_DESCRIPTION = f"CBSE class, {MIN_CLASS} to {MAX_CLASS}."
ClassLevel = Annotated[int, Field(ge=MIN_CLASS, le=MAX_CLASS, description=CLASS_DESCRIPTION)]
CLASS_ALIASES = AliasChoices("class_level", "class")
ProfileName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=r"\S"),
    Field(examples=["Asha"]),
]
Avatar = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    Field(description="An avatar key the app knows, e.g. `owl`. Not an image.", examples=["owl"]),
]
Interest = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=INTEREST_MAX_CHARS),
    Field(examples=["cricket"]),
]
Interests = Annotated[
    list[Interest],
    Field(
        max_length=MAX_INTERESTS,
        description=f"The student's hobbies, at most {MAX_INTERESTS}, as they read: `cricket`. "
        "The online tutor may use them for an example when one fits.",
        examples=[["cricket", "cooking"]],
    ),
]
ExplainStyle = Literal["short", "steps"]
Note = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=NOTE_MAX_CHARS),
    Field(examples=["finds fractions hard"]),
]
Notes = Annotated[
    list[Note],
    Field(
        max_length=MAX_NOTES,
        description=f"Study notes the online tutor learned from the student's own words, at "
        f"most {MAX_NOTES}, oldest first: `finds fractions hard`.",
        examples=[["finds fractions hard", "preparing for board exams"]],
    ),
]

# The library's subject format: books are indexed under it, and retrieval matches it exactly.
SUBJECT_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
SUBJECT_MAX_CHARS = 80


def normalise_subject(value: object) -> object:
    """`" Social Science "` -> `social-science`; blank -> None (any subject)."""
    if not isinstance(value, str):
        return value
    return re.sub(r"[\s_-]+", "-", value.strip().lower()).strip("-") or None


# Optional everywhere: null, "" or leaving it out all mean any subject.
Subject = Annotated[
    Annotated[str, StringConstraints(max_length=SUBJECT_MAX_CHARS, pattern=SUBJECT_PATTERN)] | None,
    BeforeValidator(normalise_subject),
    Field(
        description="e.g. `science` or `social-science`; sent as `Social Science` it becomes "
        "`social-science`. null, \"\" or leaving it out: any subject.",
        examples=["science"],
    ),
]
Language = Annotated[
    str,
    Field(
        pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$",
        max_length=35,
        description="BCP 47 language tag, e.g. `en-IN`.",
        examples=["en-IN"],
    ),
]
Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_CHARS),
    Field(examples=["What is inertia?"]),
]
BOOK_ID_PATTERN = r"^(cbse-[0-9]{4}-g(8|9|10|11|12)-[a-z0-9-]+|s-[0-9a-f]{12})$"
BookId = Annotated[str, Field(pattern=BOOK_ID_PATTERN, examples=["cbse-2024-g9-science"])]
Grade = Annotated[int, Field(ge=8, le=12, description="CBSE class. v1 serves Classes 8 to 12.")]
InputMode = Literal["voice", "text"]
LibraryName = Literal["curated", "student"]


class Problem(BaseModel):
    """An error, as problem+json (03 §5). `code` is what clients branch on."""

    type: str
    title: str
    status: int
    code: str
    detail: str
    hint: str | None = None
    # Matches the request's lines in backend.log (15 §3.2); left out when there is none.
    request_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    errors: list[dict[str, str]] | None = None
