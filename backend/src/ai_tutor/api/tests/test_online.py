"""GET and PUT /api/v2/online: the app's Online/Offline switch."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.routes.v2.online import restore_online_switch
from ai_tutor.llm.providers.hybrid import HybridChatModel, HybridSettings
from ai_tutor.llm.testing import FakeChatModel


@pytest.fixture(autouse=True)
def switch_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "online-switch.json"
    monkeypatch.setenv("AITUTOR_ONLINE_SWITCH_PATH", str(path))
    return path


def with_hybrid(client: TestClient, *, online_up: bool = True) -> HybridChatModel:
    """Swaps the client's chat model for a hybrid one over two fakes."""
    primary, fallback = FakeChatModel("online answer"), FakeChatModel("local answer")
    primary.online = True
    primary.available = online_up
    model = HybridChatModel(primary, fallback, HybridSettings())
    services = client.app.state.services  # type: ignore[attr-defined]
    object.__setattr__(services, "chat_model", model)
    return model


def test_a_model_with_nothing_online_cannot_be_switched(client: TestClient) -> None:
    assert client.get("/api/v2/online").json() == {
        "switchable": False, "enabled": False, "online": False,
    }
    assert client.put("/api/v2/online", json={"enabled": True}).json()["switchable"] is False


def test_a_hybrid_model_starts_switched_on_and_online(client: TestClient) -> None:
    with_hybrid(client)

    assert client.get("/api/v2/online").json() == {
        "switchable": True, "enabled": True, "online": True,
    }


def test_switched_on_but_the_online_model_down_is_not_online(client: TestClient) -> None:
    with_hybrid(client, online_up=False)

    assert client.get("/api/v2/online").json() == {
        "switchable": True, "enabled": True, "online": False,
    }


def test_switching_off_is_kept_and_restored_on_the_next_start(
    client: TestClient, switch_file: Path, client_with: Callable[..., TestClient]
) -> None:
    model = with_hybrid(client)

    status = client.put("/api/v2/online", json={"enabled": False}).json()

    assert status == {"switchable": True, "enabled": False, "online": False}
    assert model.online_enabled is False
    assert json.loads(switch_file.read_text(encoding="utf-8")) == {"enabled": False}
    restarted = with_hybrid(client_with())
    services = client.app.state.services  # type: ignore[attr-defined]
    object.__setattr__(services, "chat_model", restarted)
    restore_online_switch(services)
    assert restarted.online_enabled is False


def test_a_switch_that_is_not_true_or_false_is_refused(client: TestClient) -> None:
    with_hybrid(client)

    assert client.put("/api/v2/online", json={"enabled": "maybe"}).status_code == 422
