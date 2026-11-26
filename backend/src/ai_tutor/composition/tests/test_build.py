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



def test_speech_takes_its_model_from_the_profile_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = tmp_path / "speech.toml"
    profile.write_text(
        '[speech_to_text]\nprovider = "sherpa"\nmodel = "canary-180m-flash-int8"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AITUTOR_PROFILE", str(profile))
    monkeypatch.setenv("AITUTOR_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("AITUTOR__SPEECH_TO_TEXT__MODEL", "canary-180m-flash-int8")

    build_module = importlib.import_module("ai_tutor.composition.build")

    service = build_module.build_speech_service()

    assert service is not None
    try:
        assert service.model_id == "canary-180m-flash-int8"
    finally:
        service.close()


async def test_an_online_section_replaces_only_the_values_it_names() -> None:
    profile = Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": "Hello."},
            "knowledge_base": {"provider": "sample"},
            "generation": {"temperature": 0.3, "max_tokens": 400, "online": {"max_tokens": 600}},
            "context": {"budget_chars": 1000, "online": {"budget_chars": 3000}},
        },
    )

    services = await build(profile, tutor_db=":memory:")
    try:
        policy = services.turns._policy
        assert policy.online is not None
        assert (policy.generation.max_tokens, policy.online.generation.max_tokens) == (400, 600)
        assert policy.online.generation.temperature == 0.3
        assert (policy.context.budget_chars, policy.online.context.budget_chars) == (1000, 3000)
        assert policy.online.prompts == policy.prompts
    finally:
        await services.aclose()


async def test_without_online_sections_there_is_no_online_policy() -> None:
    profile = Profile(
        "test",
        {"chat_model": {"provider": "fake", "reply": "Hello."}, "knowledge_base": {"provider": "sample"}},
    )

    services = await build(profile, tutor_db=":memory:")
    try:
        assert services.turns._policy.online is None
    finally:
        await services.aclose()
