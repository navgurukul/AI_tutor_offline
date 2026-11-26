"""The rag component's ports (14 §3). Standard library only: engine types stay in providers.

This async retrieval port is adapted from the blocking library/ingestion port by the
local provider; sample retrieval is retained for model-free tests.
"""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Passage:
    """A piece of a textbook, and where it is in the book."""

    chunk_id: str  # stable, so a later turn can send a passage exactly as the last one did
    text: str
    book_id: str
    title: str
    grade: int
    subject: str
    chapter: str | None
    heading: str
    page_start: int
    page_end: int
    library: Literal["curated", "student"]
    distance: float  # lower is closer


@dataclass(frozen=True)
class RetrievalQuery:
    text: str  # the question
    grade: int
    subject: str | None


@dataclass(frozen=True)
class RetrievalResult:
    passages: tuple[Passage, ...]  # best first; empty when nothing was close enough
    retrieval_ms: int


class KnowledgeBase(Protocol):
    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult: ...

    async def curriculum_words(self, grade: int) -> frozenset[str]:
        """The curriculum words (guardrails/curriculum.py) some book of this class uses: an
        answer for a student of the class may use them."""
        ...
