"""Composition root for local RAG providers and asynchronous ingestion."""

from dataclasses import dataclass

from ai_tutor.ingestion.service import IngestionService
from ai_tutor.rag import KnowledgeBase
from ai_tutor.rag.config import RagSettings
from ai_tutor.storage import JobRepository


@dataclass
class RagComponents:
    knowledge_base: KnowledgeBase
    jobs: JobRepository
    ingestion: IngestionService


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
