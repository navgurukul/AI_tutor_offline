"""GET /api/v2/updates and POST /api/v2/updates/apply: MITRA's self-update (#149)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.routes.v2 import updates as routes

# The MITRA window: the UI the API serves itself, on loopback.
APPLY = "http://127.0.0.1:8756/api/v2/updates/apply"
SAME_ORIGIN = {"Origin": "http://127.0.0.1:8756"}


@pytest.fixture
def updates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("AITUTOR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "running_version", lambda: "1.0.0")
    return tmp_path / "updates"


def write_status(updates: Path, state: str, version: str | None = "1.1.0") -> None:
    updates.mkdir(parents=True, exist_ok=True)
    (updates / "status.json").write_text(json.dumps({
        "state": state, "version": version, "checked_at": "2026-12-29T10:00:00Z", "error": None,
    }), encoding="utf-8")


def test_no_status_file_is_idle(client: TestClient, updates: Path) -> None:
    assert client.get("/api/v2/updates").json() == {"state": "idle", "version": None}


@pytest.mark.parametrize("state", ["idle", "checking", "downloading", "ready", "failed"])
def test_the_status_mirrors_status_json(client: TestClient, updates: Path, state: str) -> None:
    write_status(updates, state)

    assert client.get("/api/v2/updates").json() == {"state": state, "version": "1.1.0"}


@pytest.mark.parametrize("text", ["{not json", '{"state": "installing"}', "[]"])
def test_a_status_file_it_cannot_use_is_idle(client: TestClient, updates: Path, text: str) -> None:
    updates.mkdir()
    (updates / "status.json").write_text(text, encoding="utf-8")

    assert client.get("/api/v2/updates").json() == {"state": "idle", "version": None}


def test_the_data_folder_defaults_to_the_one_above_tutor_db(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AITUTOR_DATA_DIR", raising=False)
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "data" / "tutor.db"))
    monkeypatch.setattr(routes, "running_version", lambda: "1.0.0")  # not the app's own version
    write_status(tmp_path / "updates", "ready", "1.2.0")

    assert client.get("/api/v2/updates").json() == {"state": "ready", "version": "1.2.0"}


def test_update_now_writes_apply_json_when_ready(client: TestClient, updates: Path) -> None:
    write_status(updates, "ready")

    response = client.post(APPLY, headers=SAME_ORIGIN)

    assert response.status_code == 202
    assert response.json() == {"state": "ready", "version": "1.1.0"}
    written = json.loads((updates / "apply.json").read_text(encoding="utf-8"))
    assert list(written) == ["requested_at"]
    assert written["requested_at"].endswith("Z")
    # Written through a temporary file, which is gone.
    assert sorted(path.name for path in updates.iterdir()) == ["apply.json", "status.json"]


@pytest.mark.parametrize("state", ["idle", "checking", "downloading", "failed", None])
def test_update_now_is_409_unless_ready(client: TestClient, updates: Path, state: str | None) -> None:
    if state:
        write_status(updates, state)

    response = client.post(APPLY, headers=SAME_ORIGIN)

    assert response.status_code == 409
    assert response.json()["code"] == "UPDATE_NOT_READY"
    assert not (updates / "apply.json").exists()


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://evil.example"},
                                     {"Origin": "http://localhost:5173"},
                                     {"Origin": "http://127.0.0.1:8756/x", "Host": "x"}])
def test_update_now_only_from_the_app_itself(
    client: TestClient, updates: Path, headers: dict[str, str]
) -> None:
    write_status(updates, "ready")

    response = client.post(APPLY, headers=headers)

    assert response.status_code == 403
    assert response.json()["code"] == "CROSS_SITE_REJECTED"
    assert not (updates / "apply.json").exists()


@pytest.mark.parametrize("text", ['{"state": []}', '{"state": {}}'])
def test_a_state_that_is_not_text_is_idle(client: TestClient, updates: Path, text: str) -> None:
    updates.mkdir()
    (updates / "status.json").write_text(text, encoding="utf-8")

    assert client.get("/api/v2/updates").json() == {"state": "idle", "version": None}


def test_a_page_whose_name_points_at_loopback_is_refused(client: TestClient, updates: Path) -> None:
    # DNS rebinding: evil.example resolves to 127.0.0.1, so its page and the API share an origin.
    write_status(updates, "ready")

    response = client.post("http://evil.example:8756/api/v2/updates/apply",
                           headers={"Origin": "http://evil.example:8756"})

    assert response.status_code == 403
    assert not (updates / "apply.json").exists()


def test_the_vite_dev_server_passes_its_own_host_through(client: TestClient, updates: Path) -> None:
    # The dev proxy keeps the browser's Host (changeOrigin is off), so the UI on :5173 is same-origin.
    write_status(updates, "ready")

    response = client.post("http://localhost:5173/api/v2/updates/apply",
                           headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 202


@pytest.mark.parametrize("version", ["1.0.0", "0.9.9", "1.0", None])
def test_a_version_not_newer_than_the_running_one_is_idle(
    client: TestClient, updates: Path, version: str | None
) -> None:
    write_status(updates, "ready", version)

    expected = {"state": "idle", "version": None}
    if version is None:  # nothing to compare: the state as it is
        expected = {"state": "ready", "version": None}
    assert client.get("/api/v2/updates").json() == expected


def test_a_version_already_running_cannot_be_applied(client: TestClient, updates: Path) -> None:
    write_status(updates, "ready", "1.0.0")

    assert client.post(APPLY, headers=SAME_ORIGIN).status_code == 409
    assert not (updates / "apply.json").exists()


def test_the_running_version_is_the_backend_package_without_a_build_suffix() -> None:
    assert routes.running_version() == routes.metadata.version("ai-tutor-backend").split("+")[0]
