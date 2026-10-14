"""What the packaged build relies on: /health for the launcher, the UI on the API's origin, and
no API browser (02 §8, 03 §1)."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.common.profile import Profile


def test_health_says_the_process_is_up(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"]


def test_the_built_ui_is_served_beside_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client_with: Callable[..., TestClient]
) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>AI Tutor</title>")
    (tmp_path / "log-viewer.html").write_text("<!doctype html><title>Logs</title>")
    monkeypatch.setenv("WEB_DIR", str(tmp_path))
    client = client_with()

    assert "<title>AI Tutor</title>" in client.get("/").text
    assert "<title>Logs</title>" in client.get("/log-viewer.html").text
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/v1/sessions").status_code == 200


def test_a_web_dir_without_the_ui_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEB_DIR", str(tmp_path))

    with pytest.raises(RuntimeError, match="index.html"):
        create_app(Profile("test", {"chat_model": {"provider": "fake"}}))


def test_a_packaged_build_has_no_api_browser(
    monkeypatch: pytest.MonkeyPatch, client_with: Callable[..., TestClient]
) -> None:
    monkeypatch.setenv("PACKAGED", "true")
    client = client_with()

    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/health").status_code == 200


def test_only_the_launcher_can_stop_the_backend(
    monkeypatch: pytest.MonkeyPatch, client_with: Callable[..., TestClient]
) -> None:
    monkeypatch.setenv("AITUTOR_CONTROL_TOKEN", "launcher-secret")
    client = client_with()
    stops: list[bool] = []
    client.app.state.request_exit = lambda: stops.append(True)

    for headers in ({}, {"Authorization": "Bearer guess"}, {"Authorization": "launcher-secret"}):
        assert client.post("/internal/shutdown", headers=headers).status_code == 404
    assert stops == []
    stopped = client.post("/internal/shutdown", headers={"Authorization": "Bearer launcher-secret"})
    assert stopped.status_code == 202
    assert stops == [True]


def test_without_a_control_token_there_are_no_control_routes(
    monkeypatch: pytest.MonkeyPatch, client_with: Callable[..., TestClient]
) -> None:
    monkeypatch.delenv("AITUTOR_CONTROL_TOKEN", raising=False)
    client = client_with()
    client.app.state.request_exit = lambda: pytest.fail("a request without the token stopped it")

    assert client.post("/internal/shutdown", headers={"Authorization": "Bearer "}).status_code == 404
    assert "/internal/shutdown" not in client.get("/openapi.json").json()["paths"]
