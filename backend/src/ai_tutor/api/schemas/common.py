# backend\src\ai_tutor\api\schemas\common.py
"""Types shared by the HTTP models (03 §1)."""

from typing import Annotated, Literal

from fastapi import Path, Query
from pydantic import BaseModel, Field

HEX_ID_PATTERN = r"^[0-9a-f]{32}$"

HexId = Annotated[str, Field(pattern=HEX_ID_PATTERN)]
HexIdPath = Annotated[str, Path(pattern=HEX_ID_PATTERN)]
Limit = Annotated[int, Query(ge=1, le=100)]
BOOK_ID_PATTERN = r"^(cbse-[0-9]{4}-g(8|9|10|11|12)-[a-z0-9-]+|s-[0-9a-f]{12})$"
BookId = Annotated[str, Field(pattern=BOOK_ID_PATTERN)]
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
