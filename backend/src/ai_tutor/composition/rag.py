"""Composition root for local RAG providers and asynchronous ingestion."""

import asyncio
from dataclasses import dataclass, field

from ai_tutor.ingestion.service import IngestionService
from ai_tutor.rag import LibraryKnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.local import LocalSettings
from ai_tutor.storage import JobRepository


@dataclass
class RagComponents:
    knowledge_base: LibraryKnowledgeBase
    jobs: JobRepository
    ingestion: IngestionService
    # The profile's k/max_distance, so /rag/retrieve defaults match what the tutor uses.
    retrieval: LocalSettings = field(default_factory=LocalSettings)

    async def aclose(self) -> None:
        try:
            await self.ingestion.close()
        finally:
            try:
                await asyncio.to_thread(self.jobs.close)
            finally:
                await asyncio.to_thread(self.knowledge_base.close)


def build_rag(settings: RagSettings) -> RagComponents:
    from ai_tutor.ingestion.providers.textbook_ingest import TextbookIngestParser
    from ai_tutor.rag.providers.e5 import E5Embedding
    from ai_tutor.rag.providers.sqlite_vec import SqliteVecKnowledgeBase
    from ai_tutor.storage.providers.sqlite.jobs import SqliteJobRepository

    embedding = E5Embedding(settings.model_path)
    kb = SqliteVecKnowledgeBase(settings.db_path, embedding)
    kb.initialize()
    try:
        jobs = SqliteJobRepository(settings.db_path)
    except Exception:
        kb.close()
        raise
    ingestion = IngestionService(TextbookIngestParser(settings.max_pages), kb, jobs)
    return RagComponents(kb, jobs, ingestion)
