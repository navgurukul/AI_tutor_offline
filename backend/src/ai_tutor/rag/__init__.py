"""RAG component: ports and shared types.

KnowledgeBase is the async tutor retrieval port. LibraryKnowledgeBase is the blocking
index/ingestion port; the local provider adapts it without blocking the API event loop.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ai_tutor.rag.ports import KnowledgeBase, Passage, RetrievalQuery, RetrievalResult


@dataclass
class Chunk:
    """A single retrieved passage, ready to be shown or injected into a prompt."""

    chunk_id: int
    book_id: str
    title: str
    grade: int
    subject: str
    chapter: str
    heading: str
    page_start: int
    page_end: int
    text: str
    distance: float = 0.0


@dataclass
class IngestedBook:
    book_id: str
    title: str
    grade: int
    subject: str
    page_count: int
    chunk_count: int
    warnings: list[str] = field(default_factory=list)


class EmbeddingModel(Protocol):
    model_id: str
    dimensions: int

    def embed_queries(self, texts: list[str]) -> list[list[float]]: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class LibraryKnowledgeBase(Protocol):
    """Port that the composed RAG provider (and any swap) must satisfy."""

    def retrieve(
        self,
        query: str,
        grade: int,
        subject: str | None,
        k: int = 4,
        max_distance: float = 0.9,
    ) -> list[Chunk]:
        """Embed *query* and return up to *k* chunks from matching books."""
        ...

    def ingest_document(
        self,
        parsed_doc: dict[str, Any],
        book_id: str,
        title: str,
        grade: int,
        subject: str,
        *,
        cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> IngestedBook:
        """Chunk, embed, and index a document already parsed by textbook_ingest.

        *parsed_doc* is the ``output_format="json"`` dict from textbook_ingest.
        """
        ...

    def curriculum_words(self, grade: int) -> frozenset[str]:
        """The curriculum words (guardrails/curriculum.py) some active book of this class uses."""
        ...

    def delete_book(self, book_id: str) -> None:
        """Remove a book and all its chunks from the index."""
        ...

    def list_books(self) -> list[dict[str, Any]]:
        """Return lightweight metadata for every indexed book."""
        ...

    def close(self) -> None:
        """Release owned index resources after application work has stopped."""
        ...


# ── tiny serialisation helper used by sqlite-vec providers ────────────────────

def pack_f32(arr: Sequence[float]) -> bytes:
    """Pack a float list/array into the little-endian float32 blob sqlite-vec expects."""
    return struct.pack(f"<{len(arr)}f", *arr)
