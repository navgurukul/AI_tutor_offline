from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.common.profile import Profile

REPLY = "Inertia is the tendency of an object to keep doing what it is already doing."


@pytest.fixture
def reply() -> str:
    return REPLY


@pytest.fixture
def client_with() -> Iterator[Callable[..., TestClient]]:
    """Makes a client whose fake chat model takes these settings, such as available=False.

    raise_server_exceptions=False lets a test see the response a bug gets, as a browser would.
    """
    clients: list[TestClient] = []

    def make(
        *,
        raise_server_exceptions: bool = True,
        translation: dict[str, Any] | None = None,
        **chat_model: Any,
    ) -> TestClient:
        profile = Profile(
            "test",
            {
                "chat_model": {"provider": "fake", "reply": REPLY, **chat_model},
                "knowledge_base": {"provider": "sample"},
                **({"translation": translation} if translation else {}),
            },
        )
        client = TestClient(create_app(profile), raise_server_exceptions=raise_server_exceptions)
        client.__enter__()  # runs the lifespan, which builds the services
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(client_with: Callable[..., TestClient]) -> TestClient:
    return client_with()
