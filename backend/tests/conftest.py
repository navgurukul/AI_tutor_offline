import importlib
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.common.profile import Profile
from ai_tutor.composition.rag import RagComponents
from ai_tutor.ingestion.providers.textbook_ingest import TextbookIngestParser
from ai_tutor.ingestion.service import IngestionService
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.sqlite_vec import SqliteVecKnowledgeBase
from ai_tutor.storage.providers.sqlite.jobs import SqliteJobRepository


class FakeEmbedding:
    model_id = "test-e5"
    dimensions = 384

    @staticmethod
    def _encode(texts: list[str]) -> list[list[float]]:
        return [
            [float("photosynthesis" in text.lower()), float("photosynthesis" not in text.lower())]
            + [0.0] * 382 for text in texts
        ]

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts)


def make_pdf(text: str = "Plants use sunlight to make food by photosynthesis. Chlorophyll absorbs light.") -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 520, 720), text)
        return document.tobytes()


def parsed_document(text: str = "Photosynthesis uses sunlight.") -> dict[str, Any]:
    return {
        "page_count": 1, "warnings": [],
        "pages": [{
            "page_number": 1,
            "regions": [{"kind": "paragraph", "text": text, "order": 0}],
        }],
    }


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def build(settings: RagSettings) -> RagComponents:
        kb = SqliteVecKnowledgeBase(settings.db_path, FakeEmbedding())
        kb.initialize()
        jobs = SqliteJobRepository(settings.db_path)
        ingestion = IngestionService(TextbookIngestParser(settings.max_pages), kb, jobs)
        return RagComponents(kb, jobs, ingestion)

    monkeypatch.setattr(importlib.import_module("ai_tutor.composition.build"), "build_rag", build)
    profile = Profile("test-local", {
        "chat_model": {"provider": "fake", "reply": "Plants use sunlight to make food."},
        "knowledge_base": {"provider": "local"},
    })
    app = create_app(profile, rag_settings=RagSettings(db_path=tmp_path / "library.db"))
    with TestClient(app) as test_client:
        yield test_client
