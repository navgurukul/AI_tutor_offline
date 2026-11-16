"""GET /api/v2/online: whether DeepSeek will answer the next question."""

from fastapi.testclient import TestClient


def test_a_model_on_the_laptop_is_offline(client: TestClient) -> None:
    response = client.get("/api/v2/online")

    assert response.status_code == 200
    assert response.json() == {"online": False}


def test_an_online_model_that_is_ready_is_online(client: TestClient) -> None:
    client.app.state.services.chat_model.online = True  # type: ignore[attr-defined]

    assert client.get("/api/v2/online").json() == {"online": True}


def test_an_online_model_that_is_down_is_offline(client: TestClient) -> None:
    model = client.app.state.services.chat_model  # type: ignore[attr-defined]
    model.online, model.available = True, False

    assert client.get("/api/v2/online").json() == {"online": False}
