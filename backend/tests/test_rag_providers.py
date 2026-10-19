import json
import logging
import shutil
import socket
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import sqlite_vec

from ai_tutor.common.errors import (
    EmbeddingModelUnavailable,
    IndexUnavailable,
    TutorError,
    UnreadableDocument,
)
from ai_tutor.ingestion.jobs import IngestionJob
from ai_tutor.ingestion.providers.textbook_ingest import TextbookIngestParser
from ai_tutor.rag.chunking import chunk_document
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.e5 import E5Embedding
from ai_tutor.rag.providers.sqlite_vec import SqliteVecKnowledgeBase
from ai_tutor.storage.providers.sqlite.jobs import SqliteJobRepository
from conftest import FakeEmbedding, make_pdf, parsed_document


def test_local_e5_real_embedding_without_network(monkeypatch: pytest.MonkeyPatch):
    def no_network(*args, **kwargs):
        raise AssertionError("An offline model attempted network access")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    embedding = E5Embedding(RagSettings.from_env().model_path)
    queries = np.array(embedding.embed_queries([
        "What is photosynthesis?",
        "\u092d\u093e\u0930\u0924 \u0915\u0940 \u0930\u093e\u091c\u0927\u093e\u0928\u0940 "
        "\u0915\u094d\u092f\u093e \u0939\u0948?",
    ]))
    model = embedding._model
    documents = np.array(embedding.embed_documents([
        "Plants use sunlight to make food by photosynthesis.",
        "New Delhi is the capital of India.",
    ]))
    assert embedding._model is model
    assert queries.shape == (2, 384)
    assert documents.shape == (2, 384)
    assert np.isfinite(queries).all() and np.isfinite(documents).all()
    assert np.allclose(np.linalg.norm(queries, axis=1), 1.0, atol=1e-5)
    assert np.allclose(np.linalg.norm(documents, axis=1), 1.0, atol=1e-5)
    similarities = queries @ documents.T
    assert similarities[0, 0] > similarities[0, 1]
    assert similarities[1, 1] > similarities[1, 0]


def test_missing_model_is_actionable(tmp_path: Path):
    with pytest.raises(EmbeddingModelUnavailable, match="AITUTOR_EMBEDDING_MODEL_PATH"):
        E5Embedding(tmp_path / "missing").embed_queries(["hello"])


def test_invalid_model_metadata(tmp_path: Path):
    source = RagSettings.from_env().model_path
    for name in (
        "config.json", "modules.json", "sentence_bert_config.json", "tokenizer_config.json",
        "special_tokens_map.json", "tokenizer.json", "sentencepiece.bpe.model", "1_Pooling/config.json",
    ):
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Only configuration is needed; the load must fail before reading these placeholders.
        destination.write_bytes((source / name).read_bytes() if name.endswith("config.json") else b"[]")
    (tmp_path / "model.safetensors").write_bytes(b"invalid")
    (tmp_path / ".download_complete").write_text(json.dumps({"repo": "different/model"}))
    with pytest.raises(EmbeddingModelUnavailable, match="original intfloat"):
        E5Embedding(tmp_path).embed_queries(["hello"])


def test_corrupt_model_weights_are_actionable(tmp_path: Path):
    source = RagSettings.from_env().model_path
    for file in source.rglob("*"):
        if file.is_file() and (
            file.parent == source or file.parent.name == "1_Pooling"
        ) and file.name != "model.safetensors":
            target = tmp_path / file.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    (tmp_path / "model.safetensors").write_bytes(b"not-valid-safetensors")
    with pytest.raises(EmbeddingModelUnavailable, match="Restore the model weights"):
        E5Embedding(tmp_path).embed_queries(["test"])


def test_documented_ingestion_api_and_page_limit():
    parser = TextbookIngestParser()
    document = parser.parse(make_pdf(), "book.pdf", ["en"])
    assert document["page_count"] == 1
    assert "photosynthesis" in " ".join(
        region.get("text") or "" for page in document["pages"] for region in page["regions"]
    )
    with pytest.raises(UnreadableDocument, match="at most 0"):
        TextbookIngestParser(max_pages=0).parse(make_pdf(), "book.pdf", ["en"])
    with pytest.raises(UnreadableDocument):
        parser.parse(b"%PDF-not-a-real-file", "book.pdf", ["en"])


def test_chunk_boundaries_and_headers():
    document = {
        "page_count": 2, "pages": [
            {"page_number": 1, "regions": [
                {"kind": "heading", "heading_level": 1, "text": "First chapter", "order": 0},
                {"kind": "paragraph", "text": "old material " * 90, "order": 1},
                {"kind": "header", "text": "DO NOT INDEX", "order": 2},
            ]},
            {"page_number": 2, "regions": [
                {"kind": "heading", "heading_level": 1, "text": "Second chapter", "order": 0},
                {"kind": "paragraph", "text": "new material " * 90, "order": 1},
            ]},
        ],
    }
    chunks = chunk_document(document)
    assert all(len(chunk.text) <= 700 for chunk in chunks)
    assert all("DO NOT INDEX" not in chunk.text for chunk in chunks)
    assert all(chunk.chapter == "First chapter" for chunk in chunks if chunk.page_start == 1)
    assert all(chunk.chapter == "Second chapter" for chunk in chunks if chunk.page_start == 2)
    assert all("old material" not in chunk.text for chunk in chunks if chunk.page_start == 2)


def test_index_filters_reingestion_delete_and_persistence(tmp_path: Path):
    path = tmp_path / "library.db"
    kb = SqliteVecKnowledgeBase(path, FakeEmbedding())
    try:
        for book_id, grade, subject in [("a", 10, "science"), ("b", 9, "science"), ("c", 10, "math")]:
            kb.ingest_document(parsed_document(), book_id, book_id, grade, subject)
        assert [chunk.book_id for chunk in kb.retrieve("photosynthesis", 10, "science")] == ["a"]
        assert kb.retrieve("capital", 10, "science", max_distance=0.1) == []
        kb.ingest_document(parsed_document("Delhi is the capital."), "a", "Changed", 10, "science")
        with sqlite3.connect(path) as conn:
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
            assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 3
            assert conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0] == 3
        kb.delete_book("a")
        assert kb.retrieve("photosynthesis", 10, "science") == []
        with sqlite3.connect(path) as conn:
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
            assert conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0] == 2
    finally:
        kb.close()
    reopened = SqliteVecKnowledgeBase(path, FakeEmbedding())
    try:
        assert len(reopened.list_books()) == 2
    finally:
        reopened.close()


def test_search_logs_how_close_the_nearest_came_even_when_cut_off(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.INFO, logger="ai_tutor")
    kb = SqliteVecKnowledgeBase(tmp_path / "library.db", FakeEmbedding())
    try:
        kb.ingest_document(parsed_document(), "a", "a", 10, "science")
        assert len(kb.retrieve("photosynthesis", 10, "science", k=2, max_distance=0.1)) == 1
        assert kb.retrieve("capital", 10, "science", k=2, max_distance=0.1) == []
    finally:
        kb.close()
    found, cut_off = [r.fields for r in caplog.records if getattr(r, "event", None) == "rag.searched"]
    assert (found["distances"], found["chunks"]) == ([0.0], 1)
    assert (cut_off["distances"], cut_off["chunks"], cut_off["max_distance"]) == ([1.0], 0, 0.1)


def test_a_killed_backend_leaves_no_log_to_replay_over_a_copied_library(tmp_path: Path):
    """The target laptop: a backend that is killed, not stopped, leaves its -wal file behind. A
    user-library.db copied in by hand was then read through that stale log, as an empty one."""
    built = tmp_path / "built" / "user-library.db"
    source = SqliteVecKnowledgeBase(built, FakeEmbedding())
    source.ingest_document(parsed_document(), "a", "Class 9 Science", 9, "science")
    source.close()
    running = tmp_path / "running" / "user-library.db"
    kb = SqliteVecKnowledgeBase(running, FakeEmbedding())
    kb.initialize()
    jobs = SqliteJobRepository(running)
    try:
        jobs.add(IngestionJob(
            "job", "s-" + "b" * 12, "book.pdf", "Other", 9, "science", datetime.now(UTC).isoformat(),
        ), b"%PDF", "sha")
        kb.ingest_document(parsed_document("Delhi is the capital."), "b", "Other", 9, "science")
        kb.delete_book("b")
        laptop = tmp_path / "laptop"
        laptop.mkdir()
        # The killed backend's -wal file as it is now, beside the library copied over its .db.
        shutil.copy(running.with_name("user-library.db-wal"), laptop)
        shutil.copy(built, laptop)
        copied = SqliteVecKnowledgeBase(laptop / "user-library.db", FakeEmbedding())
        try:
            assert [book["title"] for book in copied.list_books()] == ["Class 9 Science"]
            assert len(copied.retrieve("photosynthesis", 9, "science")) == 1
        finally:
            copied.close()
    finally:
        jobs.close()
        kb.close()


def test_failed_reingestion_is_atomic(tmp_path: Path):
    path = tmp_path / "library.db"
    kb = SqliteVecKnowledgeBase(path, FakeEmbedding())
    kb.ingest_document(parsed_document(), "a", "Original", 10, "science")
    with sqlite3.connect(path) as conn:
        conn.execute("""
            CREATE TRIGGER fail_chunk BEFORE INSERT ON chunks
            BEGIN SELECT RAISE(ABORT, 'test vector transaction failure'); END
        """)
    try:
        with pytest.raises(IndexUnavailable, match="rolled back"):
            kb.ingest_document(parsed_document("Delhi is the capital."), "a", "Changed", 10, "science")
        chunks = kb.retrieve("photosynthesis", 10, "science")
        assert chunks[0].title == "Original"
        assert "Photosynthesis" in chunks[0].text
    finally:
        kb.close()


def test_cancellation_during_indexing_rolls_back(tmp_path: Path):
    from ai_tutor.common.errors import IngestionCancelled

    kb = SqliteVecKnowledgeBase(tmp_path / "library.db", FakeEmbedding())
    kb.ingest_document(parsed_document(), "a", "Original", 10, "science")
    checks = 0

    def cancelled() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 4

    try:
        with pytest.raises(IngestionCancelled):
            kb.ingest_document(
                parsed_document("New material " * 150), "a", "Replacement", 10, "science",
                cancelled=cancelled,
            )
        assert kb.retrieve("photosynthesis", 10, "science")[0].title == "Original"
        assert kb.list_books()[0]["chunk_count"] == 1
    finally:
        kb.close()

def test_model_mismatch_and_no_plain_sqlite_fallback(tmp_path: Path):
    path = tmp_path / "library.db"
    kb = SqliteVecKnowledgeBase(path, FakeEmbedding())
    kb.initialize()
    kb.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE meta SET value='different' WHERE key='embedding_model'")
    mismatch = SqliteVecKnowledgeBase(path, FakeEmbedding())
    with pytest.raises(TutorError, match="different model"):
        mismatch.initialize()
    other_path = tmp_path / "fallback.db"
    with sqlite3.connect(other_path) as conn:
        conn.execute("CREATE TABLE chunk_vectors(chunk_id INTEGER PRIMARY KEY, embedding BLOB)")
    with pytest.raises(IndexUnavailable, match="plain fallback"):
        SqliteVecKnowledgeBase(other_path, FakeEmbedding()).initialize()


def test_configuration_is_independent_of_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("AITUTOR_EMBEDDING_MODEL_PATH", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AITUTOR_DB_PATH", "data/test.db")
    settings = RagSettings.from_env()
    assert settings.model_path.is_absolute()
    assert settings.model_path == RagSettings().model_path
    assert settings.db_path.parent.parent.name == "backend"
