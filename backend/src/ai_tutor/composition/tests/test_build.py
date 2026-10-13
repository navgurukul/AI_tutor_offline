"""build(): a profile becomes running services, and a failed build leaves nothing open."""

import importlib
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from ai_tutor.common.profile import Profile, ProfileError
from ai_tutor.composition import build
from ai_tutor.composition.rag import RagComponents
from ai_tutor.llm.testing import FakeChatModel


async def test_a_build_that_fails_closes_the_chat_model(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[FakeChatModel] = []

    async def aclose(self: FakeChatModel) -> None:
        closed.append(self)

    monkeypatch.setattr(FakeChatModel, "aclose", aclose)
    profile = Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": "Hello."},
            "knowledge_base": {"provider": "sample"},
            "prompts": {"template_set": "no-such-set"},
        },
    )

    with pytest.raises(ProfileError, match="template_set"):
        await build(profile)
    assert len(closed) == 1


async def test_a_failed_local_build_closes_the_index_jobs_and_chat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = []

    async def aclose(self: FakeChatModel) -> None:
        closed.append(self)

    rag = RagComponents(Mock(), Mock(), Mock())
    rag.ingestion.close = AsyncMock()
    monkeypatch.setattr(
        importlib.import_module("ai_tutor.composition.build"), "build_rag", lambda _: rag,
    )
    monkeypatch.setattr(FakeChatModel, "aclose", aclose)
    profile = Profile("test-local", {
        "chat_model": {"provider": "fake", "reply": "Hello."},
        "knowledge_base": {"provider": "local"},
        "prompts": {"template_set": "no-such-set"},
    })
    with pytest.raises(ProfileError, match="template_set"):
        await build(profile)
    assert len(closed) == 1
    rag.ingestion.close.assert_awaited_once()
    rag.jobs.close.assert_called_once()
    rag.knowledge_base.close.assert_called_once()


async def test_the_state_database_goes_in_the_folder_the_launcher_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setenv("AITUTOR_STATE_DIR", str(tmp_path))
    profile = Profile("test", {
        "chat_model": {"provider": "fake", "reply": "Hello."},
        "knowledge_base": {"provider": "sample"},
        "storage": {"path": "{state}/state.db"},
    })
    services = await build(profile)
    try:
        assert services.store is not None
        assert (tmp_path / "state.db").is_file()
    finally:
        await services.aclose()
