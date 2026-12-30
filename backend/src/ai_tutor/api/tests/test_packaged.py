"""What the packaged build relies on: /health for the launcher, the UI on the API's origin, and
no API browser (02 §8, 03 §1)."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.api.schemas.system import SystemInfo
from ai_tutor.api.telemetry.run import app_version
from ai_tutor.common.profile import Profile
from ai_tutor.speech.testing.tts_fakes import FakeTextToSpeech
from ai_tutor.speech.tts import SpeechUnavailable, TtsService

CONTRACT = Path(__file__).resolve().parents[5] / "docs" / "architecture" / "openapi.yaml"
TEST_PROFILE = Path(__file__).resolve().parents[4] / "profiles" / "test.toml"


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
    assert client.get("/api/v2/profiles").status_code == 200


def test_the_page_is_checked_again_each_load_so_an_update_shows_its_new_screens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client_with: Callable[..., TestClient]
) -> None:
    (tmp_path / "index.html").write_text('<script src="/assets/index-aaa.js"></script>')
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-aaa.js").write_text("console.log(1)")
    monkeypatch.setenv("WEB_DIR", str(tmp_path))
    client = client_with()

    for page in ("/", "/index.html"):
        response = client.get(page)
        assert response.headers["cache-control"] == "no-cache"
        # Unchanged: the window gets 304 and keeps its copy.
        again = client.get(page, headers={"If-None-Match": response.headers["etag"]})
        assert again.status_code == 304
    # Scripts are named by their content, so they keep the usual caching.
    assert "cache-control" not in client.get("/assets/index-aaa.js").headers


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


def test_system_info_tells_the_ui_which_version_this_is(client: TestClient) -> None:
    info = client.get("/api/v1/system/info").json()

    assert info["app_version"] == client.get("/health").json()["version"]
    assert (info["api_version"], info["packaged"]) == ("v1", False)
    assert info["models"]["llm"] == "fake:scripted"
    assert "embedder" not in info["models"]  # the sample library embeds nothing


@pytest.mark.parametrize(
    ("tts", "voice"),
    [
        (FakeTextToSpeech(), "en-IN-test"),
        (FakeTextToSpeech(failure=SpeechUnavailable("voice model missing")), None),
    ],
)
def test_system_info_names_the_voice_answers_are_read_in(
    tts: FakeTextToSpeech, voice: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The test profile has no speech recognition, so no STT model is loaded for this.
    monkeypatch.setenv("AITUTOR_PROFILE", str(TEST_PROFILE))
    profile = Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": "An answer."},
            "knowledge_base": {"provider": "sample"},
        },
    )
    with TestClient(create_app(profile, tts_service=TtsService(tts))) as client:
        models = client.get("/api/v1/system/info").json()["models"]

    assert models.get("tts_voice") == voice


def test_system_info_has_the_contracts_fields() -> None:
    import yaml

    draft = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"]
    live = SystemInfo.model_json_schema()
    assert set(live["properties"]) == set(draft["SystemInfo"]["properties"])
    assert set(live["$defs"]["SystemModels"]["properties"]) == set(
        draft["SystemInfo"]["properties"]["models"]["properties"]
    )


def test_a_test_build_names_the_commit_it_was_built_from() -> None:
    assert app_version(True, {"AITUTOR_BUILD_ID": "e612ab0"}).endswith("+e612ab0")
    assert app_version(True, {"AITUTOR_BUILD_ID": "e612ab0-dirty"}).endswith("+e612ab0.dirty")
    assert "+" not in app_version(True, {})
