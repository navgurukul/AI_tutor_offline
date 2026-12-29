"""Regressions for the PR's tutor using dev's actual upload/retrieval index."""

import csv
import importlib
import json
import logging
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_rag_api import upload, wait_for_job

from ai_tutor.api.main import create_app
from ai_tutor.api.tests.test_turns import parse_events
from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.common.path_redaction import redact_path
from ai_tutor.common.profile import Profile
from ai_tutor.llm.providers.ollama import OllamaChatModel, OllamaSettings
from ai_tutor.composition.rag import RagComponents
from ai_tutor.ingestion.providers.textbook_ingest import TextbookIngestParser
from ai_tutor.ingestion.service import IngestionService
from ai_tutor.rag.config import RagSettings
from ai_tutor.rag.providers.sqlite_vec import SqliteVecKnowledgeBase
from ai_tutor.storage.providers.sqlite.jobs import SqliteJobRepository
from conftest import FakeEmbedding, parsed_document
from test_rag_api import upload, wait_for_job


def test_app_factory_retains_the_rag_branch_positional_settings_api(tmp_path: Path):
    settings = RagSettings(db_path=tmp_path / "library.db")
    assert create_app(settings).state.rag_settings is settings
    with pytest.raises(ValueError, match="either positionally or by keyword"):
        create_app(settings, rag_settings=settings)


def library_line(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> logging.LogRecord:
    def build(settings: RagSettings) -> RagComponents:
        kb = SqliteVecKnowledgeBase(settings.db_path, FakeEmbedding())
        kb.initialize()
        jobs = SqliteJobRepository(settings.db_path)
        return RagComponents(kb, jobs, IngestionService(TextbookIngestParser(10), kb, jobs))

    monkeypatch.setattr(importlib.import_module("ai_tutor.composition.build"), "build_rag", build)
    caplog.set_level(logging.INFO, logger="ai_tutor")
    profile = Profile("test-local", {
        "chat_model": {"provider": "fake", "reply": "ok"}, "knowledge_base": {"provider": "local"},
    })
    with TestClient(create_app(profile, rag_settings=RagSettings(db_path=db_path))):
        pass
    [line] = [r for r in caplog.records if getattr(r, "event", None) == "library.opened"]
    return line


def test_start_logs_which_library_it_searches_and_what_is_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
):
    db_path = tmp_path / "user-library.db"
    kb = SqliteVecKnowledgeBase(db_path, FakeEmbedding())
    kb.ingest_document(parsed_document(), "a", "Class 9 Science", 9, "science")
    kb.close()

    line = library_line(db_path, monkeypatch, caplog)

    assert line.levelno == logging.INFO
    assert line.fields == {
        "db_path": redact_path(db_path), "books": 1, "chunks": 1,
        "chunks_by_grade_subject": {"9/science": 1},
    }


def test_start_warns_when_the_library_is_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
):
    line = library_line(tmp_path / "user-library.db", monkeypatch, caplog)

    assert line.levelno == logging.WARNING
    assert (line.fields["books"], line.fields["chunks"]) == (0, 0)


def new_session(client: TestClient, grade: int = 10, subject: str = "science") -> str:
    """A fresh profile in `grade` with one session in `subject`; returns its turns URL."""
    profile = client.post("/api/v2/profiles", json={
        "name": f"Student {uuid4().hex[:8]}", "class": grade,
    })
    assert profile.status_code == 201
    sessions = f"/api/v2/profiles/{profile.json()['profile_id']}/sessions"
    response = client.post(sessions, json={"subject": subject})
    assert response.status_code == 201
    return f"{sessions}/{response.json()['session_id']}/turns"


def ask(
    client: TestClient,
    turns_url: str,
    *,
    stream: bool = False,
    question: str = "Explain photosynthesis.",
):
    return client.post(
        turns_url,
        json={"question": question, "input_mode": "text"},
        headers={"Accept": "text/event-stream" if stream else "application/json"},
    )


def test_uploaded_book_feeds_prompt_json_and_sse_then_disappears_when_deleted(client: TestClient):
    job = wait_for_job(client, upload(client).headers["Location"])
    assert job["status"] == "done"
    session_id = new_session(client)
    chat = client.app.state.services.chat_model
    response = ask(client, session_id)
    assert response.status_code == 200
    source = response.json()["sources"][0]
    assert source["book_id"] == job["book_id"]
    assert source["library"] == "student"
    assert source["grade"] == 10
    assert source["page_start"] == source["page_end"] == 1
    assert "photosynthesis" in "\n".join(m.content for m in chat.requests[-1].messages)
    events = parse_events(ask(client, session_id, stream=True).text)
    assert events[1][1] == "retrieval.completed"
    assert events[1][2]["sources"] == response.json()["sources"]
    assert events[-1][1] == "answer.completed"
    assert ask(client, new_session(client, grade=9)).json()["sources"] == []
    # No maths book: the subject filter falls back to the whole grade rather than answering blind.
    fallback = ask(client, new_session(client, subject="math")).json()["sources"]
    assert [s["book_id"] for s in fallback] == [job["book_id"]]
    assert client.delete(f"/api/v1/library/books/{job['book_id']}").status_code == 204
    requests_before_deleted_book_question = len(chat.requests)
    assert ask(client, session_id, question="What is chlorophyll?").json()["sources"] == []
    # With no passages left, the tutor answers from its no-context path and never reuses
    # the earlier request that contained the deleted book's excerpt.
    assert len(chat.requests) == requests_before_deleted_book_question


def test_embedding_and_llm_failures_keep_distinct_codes_and_request_ids(client: TestClient):
    session_id = new_session(client)
    chat = client.app.state.services.chat_model
    chat.available = False
    response = ask(client, session_id)
    assert response.status_code == 503
    assert response.json()["code"] == "LLM_UNAVAILABLE"
    assert response.json()["request_id"] == response.headers["x-request-id"]
    chat.available = True

    def unavailable(texts):
        raise EmbeddingModelUnavailable("Restore local E5 weights.")

    client.app.state.rag.knowledge_base.embedding.embed_queries = unavailable
    for stream in (False, True):
        response = ask(client, session_id, stream=stream)
        problem = parse_events(response.text)[-1][2] if stream else response.json()
        assert response.status_code == (200 if stream else 503)
        assert problem["code"] == "EMBEDDING_MODEL_UNAVAILABLE"
        assert problem["status"] == 503
        assert problem["request_id"] == response.headers["x-request-id"]
    assert chat.requests == []


def test_library_errors_preserve_status_and_problem_request_id(client: TestClient):
    response = client.get("/api/v1/library/books/s-aaaaaaaaaaaa")
    assert response.status_code == 404
    assert response.json()["status"] == 404
    assert response.json()["code"] == "BOOK_NOT_FOUND"
    assert response.json()["request_id"] == response.headers["x-request-id"]
    response = upload(client, b"not a PDF")
    assert response.status_code == 415
    assert response.json()["code"] == "BOOK_FORMAT_UNSUPPORTED"
    assert response.json()["request_id"] == response.headers["x-request-id"]


def test_local_retrieval_reaches_ollama_wire_and_writes_telemetry(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    job = wait_for_job(client, upload(client).headers["Location"])
    rag = client.app.state.rag
    monkeypatch.setenv("AITUTOR_LOG_DIR", str(tmp_path))
    sent = []

    def ollama(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "test-model"}]})
        body = json.loads(request.content)
        if not body["messages"]:
            return httpx.Response(200, json={"done": True})
        sent.append(body)
        chunks = [
            {"message": {"content": "Plants use sunlight."}, "done": False},
            {"message": {"content": ""}, "done": True, "done_reason": "stop",
             "prompt_eval_count": 40, "eval_count": 4},
        ]
        return httpx.Response(200, content="".join(json.dumps(c) + "\n" for c in chunks))

    composition = importlib.import_module("ai_tutor.composition.build")
    create = composition._create

    def factory(profile, section, component, name):
        if section == "chat_model":
            return OllamaChatModel(
                OllamaSettings(model="test-model"), transport=httpx.MockTransport(ollama),
            )
        return create(profile, section, component, name)

    # Reopen the same database with a separate owner, as a real backend restart does.
    app = create_app(
        Profile("integration", {
            "chat_model": {"provider": "ollama", "model": "test-model"},
            "knowledge_base": {"provider": "local"},
            "logging": {"console": "off", "file": True, "turn_csv": True},
        }),
        rag_settings=client.app.state.rag_settings,
    )
    embedding = rag.knowledge_base.embedding
    monkeypatch.setattr("ai_tutor.rag.providers.e5.E5Embedding", lambda _: embedding)
    monkeypatch.setattr(composition, "_create", factory)
    with TestClient(app) as restarted:
        response = ask(restarted, new_session(restarted), stream=True)
        assert response.status_code == 200
        events = parse_events(response.text)
        assert events[1][2]["sources"][0]["book_id"] == job["book_id"]
        assert events[-1][2]["answer"] == "Plants use sunlight."
    assert len(sent) == 1
    assert "photosynthesis" in "\n".join(m["content"] for m in sent[0]["messages"])
    with (tmp_path / "turns-backend.csv").open(encoding="utf-8-sig", newline="") as file:
        [record] = list(csv.DictReader(file))
    assert record["status"] == "completed"
    assert record["sources"] == "1"
    assert record["prompt_tokens"] == "40"
    logs = [json.loads(line) for line in (tmp_path / "backend.log").read_text().splitlines()]
    assert any(line.get("request_id") == response.headers["x-request-id"] for line in logs)
