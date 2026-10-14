"""The local adapter preserves index metadata and moves blocking retrieval off the loop."""

import asyncio
import threading
from pathlib import Path

import pytest

from ai_tutor.common.profile import ProfileError
from ai_tutor.rag import RetrievalQuery
from ai_tutor.rag.providers.local import LocalKnowledgeBase, LocalSettings
from ai_tutor.rag.providers.sqlite_vec import SqliteVecKnowledgeBase
from conftest import FakeEmbedding, parsed_document


async def test_local_adapter_preserves_filters_limits_and_both_library_labels(tmp_path: Path):
    kb = SqliteVecKnowledgeBase(tmp_path / "library.db", FakeEmbedding())
    try:
        kb.ingest_document(parsed_document(), "s-aaaaaaaaaaaa", "Student Science", 9, "science")
        kb.ingest_document(parsed_document(), "cbse-2026-g9-math", "Math", 9, "math")
        kb.ingest_document(parsed_document(), "s-bbbbbbbbbbbb", "Class 10", 10, "science")
        adapter = LocalKnowledgeBase(kb, LocalSettings(k=10, max_distance=0.1))
        found = await adapter.retrieve(RetrievalQuery("photosynthesis", 9, "science"))
        assert [p.book_id for p in found.passages] == ["s-aaaaaaaaaaaa"]
        assert found.passages[0].library == "student"
        assert isinstance(found.passages[0].chunk_id, str)
        assert found.retrieval_ms >= 0
        assert (await adapter.retrieve(RetrievalQuery("capital", 9, "science"))).passages == ()
        found = await adapter.retrieve(RetrievalQuery("photosynthesis", 9, None))
        assert {p.library for p in found.passages} == {"curated", "student"}
        assert len((await LocalKnowledgeBase(kb, LocalSettings(k=1)).retrieve(
            RetrievalQuery("photosynthesis", 9, None),
        )).passages) == 1
    finally:
        kb.close()


async def test_a_subject_with_nothing_close_falls_back_to_the_whole_class(tmp_path: Path):
    kb = SqliteVecKnowledgeBase(tmp_path / "library.db", FakeEmbedding())
    try:
        kb.ingest_document(parsed_document(), "s-aaaaaaaaaaaa", "Student Science", 9, "science")
        adapter = LocalKnowledgeBase(kb, LocalSettings(k=10, max_distance=0.1))
        found = await adapter.retrieve(RetrievalQuery("photosynthesis", 9, "social-science"))
        assert [p.book_id for p in found.passages] == ["s-aaaaaaaaaaaa"]
    finally:
        kb.close()


async def test_retrieval_does_not_block_the_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kb = SqliteVecKnowledgeBase(tmp_path / "library.db", FakeEmbedding())
    entered, release = threading.Event(), threading.Event()

    def retrieve(*args):
        entered.set()
        if not release.wait(timeout=5):
            raise AssertionError("The event loop could not release retrieval.")
        return []

    monkeypatch.setattr(kb, "retrieve", retrieve)
    pending = asyncio.create_task(LocalKnowledgeBase(kb, LocalSettings()).retrieve(
        RetrievalQuery("photosynthesis", 9, "science"),
    ))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        assert not pending.done()
    finally:
        release.set()
        await pending
        kb.close()


@pytest.mark.parametrize("settings", [
    {"k": 0}, {"k": 101}, {"max_distance": -0.1}, {"max_distance": 2.1},
])
def test_invalid_local_settings_are_explicit(settings):
    with pytest.raises(ProfileError, match="knowledge_base"):
        LocalSettings(**settings)
