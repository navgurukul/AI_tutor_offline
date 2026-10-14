import time
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.common.errors import EmbeddingModelUnavailable
from ai_tutor.common.profile import Profile
from ai_tutor.rag.config import RagSettings
from conftest import make_pdf


def upload(client: TestClient, data: bytes | None = None, title: str = "Science"):
    return client.post(
        "/api/v1/library/books",
        files={"file": ("book.pdf", data if data is not None else make_pdf(), "application/pdf")},
        data={"grade": "10", "subject": "science", "title": title},
    )


def wait_for_job(client: TestClient, location: str, timeout: float = 30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(location)
        assert response.status_code == 200
        job = response.json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        time.sleep(0.02)
    pytest.fail("Ingestion did not reach a terminal state")


def test_upload_poll_retrieve_delete(client: TestClient):
    data = make_pdf()
    response = upload(client, data)
    assert response.status_code == 202
    initial = response.json()["job"]
    assert initial["status"] == "queued"
    job = wait_for_job(client, response.headers["Location"])
    assert job["status"] == "done", job
    assert job["chunks_done"] == job["chunks_total"] > 0
    assert job["pages"] == 1
    books = client.get("/api/v1/library/books").json()["books"]
    assert books[0]["status"] == "active"
    assert books[0]["library"] == "student"
    assert client.get("/api/v1/library/books?grade=9").json()["books"] == []
    assert client.get("/api/v1/library/books?library=curated").json()["books"] == []
    result = client.post("/api/v1/rag/retrieve", json={
        "query": "What is photosynthesis?", "grade": 10, "subject": "science",
    })
    assert result.status_code == 200, result.text
    chunk = result.json()["chunks"][0]
    assert chunk["book_id"] == job["book_id"]
    assert chunk["page_start"] == chunk["page_end"] == 1
    assert "photosynthesis" in chunk["text"]
    assert client.get("/api/v1/library/jobs?status=finished").json()["jobs"][0]["status"] == "done"
    events = client.get(response.headers["Location"] + "/events")
    assert events.status_code == 200 and "event: job.completed" in events.text
    assert upload(client, data).status_code == 409
    assert client.delete("/api/v1/library/books/" + job["book_id"]).status_code == 204
    assert client.get("/api/v1/library/books/" + job["book_id"]).status_code == 404
    assert client.post("/api/v1/rag/retrieve", json={
        "query": "What is photosynthesis?", "grade": 10, "subject": "science",
    }).json()["chunks"] == []
    assert upload(client, data).status_code == 202


def test_other_apis_are_responsive_while_ingesting(client: TestClient):
    started, release = Event(), Event()
    parser = client.app.state.rag.ingestion.parser
    original = parser.parse

    def slow_parse(*args):
        started.set()
        assert release.wait(10)
        return original(*args)

    parser.parse = slow_parse
    try:
        response = upload(client)
        assert response.status_code == 202
        assert started.wait(5)
        start = time.monotonic()
        profile = client.post("/api/v2/profiles", json={"name": "Asha", "class": 10})
        assert profile.status_code == 201
        sessions = f"/api/v2/profiles/{profile.json()['profile_id']}/sessions"
        session = client.post(sessions, json={"subject": "science"})
        assert session.status_code == 201
        assert time.monotonic() - start < 1.0
        assert client.get(response.headers["Location"]).json()["status"] == "extracting"
        assert client.get("/api/v1/library/books").json()["books"][0]["status"] == "ingesting"
        turn = client.post(
            f"{sessions}/{session.json()['session_id']}/turns",
            json={"question": "What is a plant?", "input_mode": "text"},
            headers={"Accept": "application/json"},
        )
        assert turn.status_code == 200
        assert client.get("/api/v1/speech/voices").status_code == 200
    finally:
        release.set()
    assert wait_for_job(client, response.headers["Location"])["status"] == "done"


def test_cancel_running_job_no_partial_book(client: TestClient):
    started, release = Event(), Event()
    parser = client.app.state.rag.ingestion.parser
    original = parser.parse

    def slow_parse(*args):
        started.set()
        assert release.wait(10)
        return original(*args)

    parser.parse = slow_parse
    try:
        response = upload(client)
        assert started.wait(5)
        assert client.post(response.headers["Location"] + "/cancel").status_code == 202
    finally:
        release.set()
    job = wait_for_job(client, response.headers["Location"])
    assert job["status"] == "cancelled"
    assert client.get("/api/v1/library/books").json()["books"] == []
    assert client.post(response.headers["Location"] + "/cancel").status_code == 409


def test_ingestion_and_embedding_errors_are_explicit(client: TestClient):
    response = upload(client, b"%PDF-invalid")
    assert response.status_code == 202
    job = wait_for_job(client, response.headers["Location"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "BOOK_UNREADABLE"
    embedding = client.app.state.rag.knowledge_base.embedding

    def unavailable(texts):
        raise EmbeddingModelUnavailable("Restore the missing local E5 weights.")

    embedding.embed_queries = unavailable
    retrieval = client.post("/api/v1/rag/retrieve", json={
        "query": "photosynthesis", "grade": 10, "subject": "science",
    })
    assert retrieval.status_code == 503
    assert retrieval.headers["content-type"] == "application/problem+json"
    assert retrieval.json()["code"] == "EMBEDDING_MODEL_UNAVAILABLE"
    embedding.embed_documents = unavailable
    failed = upload(client)
    job = wait_for_job(client, failed.headers["Location"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "EMBEDDING_MODEL_UNAVAILABLE"
    assert client.get("/api/v1/library/books").json()["books"] == []


@pytest.mark.parametrize("body", [
    {"query": " ", "grade": 10, "subject": "science"},
    {"query": "test", "grade": 7, "subject": "science"},
    {"query": "test", "grade": 10, "subject": "science", "k": 0},
    {"query": "test", "grade": 10, "subject": "science", "max_distance": 3},
])
def test_retrieval_validation(client: TestClient, body):
    response = client.post("/api/v1/rag/retrieve", json=body)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_upload_validation_and_job_ids(client: TestClient):
    assert upload(client, b"not a PDF").status_code == 415
    assert upload(client, title=" ").status_code == 422
    assert client.get("/api/v1/library/jobs/not-an-id").status_code == 422
    assert client.get("/api/v1/library/jobs/" + "a" * 32).status_code == 404
    client.app.state.rag_settings = RagSettings(max_upload_bytes=10)
    assert upload(client).status_code == 413


def test_openapi_operation_ids_and_response_contracts(client: TestClient):
    import yaml

    draft_path = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "openapi.yaml"
    draft = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
    live = client.get("/openapi.json").json()
    for path, operations in live["paths"].items():
        if "/library/" in path or "/rag/" in path:
            for method, operation in operations.items():
                assert operation["operationId"] == draft["paths"][path][method]["operationId"]
    for name in ("Book", "Job", "RetrieveRequest", "RetrievedChunk", "RetrieveResponse"):
        assert set(live["components"]["schemas"][name]["properties"]) == set(
            draft["components"]["schemas"][name]["properties"]
        )


def test_real_offline_api_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import socket

    original_connect = socket.socket.connect

    def no_network(sock, address):
        # Windows asyncio uses a loopback socketpair even for an in-process TestClient.
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return original_connect(sock, address)
        raise AssertionError("RAG attempted network access")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    profile = Profile("test-local", {
        "chat_model": {"provider": "fake", "reply": "Plants use sunlight to make food."},
        "knowledge_base": {"provider": "local"},
    })
    app = create_app(profile, rag_settings=RagSettings(
        model_path=RagSettings.from_env().model_path, db_path=tmp_path / "real.db",
    ))
    with TestClient(app) as client:
        response = upload(client)
        assert response.status_code == 202
        job = wait_for_job(client, response.headers["Location"], timeout=120)
        assert job["status"] == "done", job
        response = client.post("/api/v1/rag/retrieve", json={
            "query": "How do plants make food?", "grade": 10, "subject": "science",
        })
        assert response.status_code == 200, response.text
        assert response.json()["chunks"][0]["book_id"] == job["book_id"]
        assert "photosynthesis" in response.json()["chunks"][0]["text"]
        assert 0 <= response.json()["chunks"][0]["distance"] < 0.9
        profile = client.post("/api/v2/profiles", json={"name": "Asha", "class": 10}).json()
        sessions = f"/api/v2/profiles/{profile['profile_id']}/sessions"
        session = client.post(sessions, json={"subject": "science"}).json()
        turn = client.post(
            f"{sessions}/{session['session_id']}/turns",
            json={"question": "How do plants make food?"},
            headers={"Accept": "application/json"},
        )
        assert turn.status_code == 200, turn.text
        assert turn.json()["sources"][0]["book_id"] == job["book_id"]
        prompt = client.app.state.services.chat_model.requests[-1]
        assert "photosynthesis" in "\n".join(message.content for message in prompt.messages)


def test_existing_conversation_and_speech_contracts(client: TestClient):
    profile = client.post("/api/v2/profiles", json={"name": "Asha", "class": 10})
    assert profile.status_code == 201
    sessions = f"/api/v2/profiles/{profile.json()['profile_id']}/sessions"
    session = client.post(sessions, json={"subject": "science"})
    assert session.status_code == 201
    session_id = session.json()["session_id"]
    assert client.get(f"{sessions}/{session_id}").status_code == 200
    response = client.post(
        f"{sessions}/{session_id}/turns",
        json={"question": "Explain photosynthesis.", "input_mode": "text"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: answer.completed" in response.text
    assert client.get(f"{sessions}/{session_id}/turns").status_code == 200
    assert client.get("/api/v1/speech/voices").status_code == 200
    assert client.post("/api/v2/profiles", json={"name": "Ravi", "class": 5}).status_code == 422


def test_retrieve_defaults_to_tutor_settings(client: TestClient):
    """Omitted k/max_distance use the tutor's values, so v1 shows what a v2 turn sees."""
    calls = []
    rag = client.app.state.rag
    rag.knowledge_base.retrieve = lambda *args: calls.append(args) or []
    body = {"query": "q", "grade": 9}
    assert client.post("/api/v1/rag/retrieve", json=body).status_code == 200
    assert client.post(
        "/api/v1/rag/retrieve", json={**body, "k": 7, "max_distance": 2},
    ).status_code == 200
    assert calls[0][3:] == (rag.retrieval.k, rag.retrieval.max_distance)
    assert calls[1][3:] == (7, 2)
