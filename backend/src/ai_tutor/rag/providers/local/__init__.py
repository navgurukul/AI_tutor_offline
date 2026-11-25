"""Async tutor retrieval over the same local index used by ingestion and the RAG API."""

import asyncio
import logging
import time
from dataclasses import dataclass

from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import ProfileError
from ai_tutor.rag import Chunk, LibraryKnowledgeBase
from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LocalSettings:
    k: int = 2
    max_distance: float = 0.17

    def __post_init__(self) -> None:
        if not 1 <= self.k <= 100:
            raise ProfileError("knowledge_base.k: expected a value from 1 to 100")
        if not 0 <= self.max_distance <= 2:
            raise ProfileError("knowledge_base.max_distance: expected a value from 0 to 2")


class LocalKnowledgeBase:
    def __init__(self, library: LibraryKnowledgeBase, settings: LocalSettings) -> None:
        self._library = library
        self._settings = settings

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        started = time.perf_counter()
        ran: list[float] = []

        def search(subject: str | None) -> list[Chunk]:
            ran.append(time.perf_counter())
            return self._library.retrieve(
                query.text, query.grade, subject, self._settings.k, self._settings.max_distance,
            )

        chunks = await asyncio.to_thread(search, query.subject)
        # Nothing close in that subject (or no books in it yet): search the whole class instead.
        subject_fallback = query.subject is not None and not chunks
        if subject_fallback:
            chunks = await asyncio.to_thread(search, None)
        passages = tuple(
            Passage(
                chunk_id=str(chunk.chunk_id), text=chunk.text, book_id=chunk.book_id,
                title=chunk.title, grade=chunk.grade, subject=chunk.subject,
                chapter=chunk.chapter or None, heading=chunk.heading,
                page_start=chunk.page_start, page_end=chunk.page_end,
                library="curated" if chunk.book_id.startswith("cbse-") else "student",
                distance=chunk.distance,
            )
            for chunk in chunks
        )
        retrieval_ms = round((time.perf_counter() - started) * 1000)
        log_event(
            logger,
            "rag.retrieved",
            # Time spent waiting for a worker thread before the search started.
            thread_wait_ms=round((ran[0] - started) * 1000),
            retrieval_ms=retrieval_ms,
            passages=len(passages),
            subject=query.subject,
            subject_fallback=subject_fallback,
        )
        return RetrievalResult(passages, retrieval_ms)

    async def curriculum_words(self, grade: int) -> frozenset[str]:
        return await asyncio.to_thread(self._library.curriculum_words, grade)
