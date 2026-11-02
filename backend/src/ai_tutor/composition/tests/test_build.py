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


def _translating_profile(translation: dict[str, object]) -> Profile:
    return Profile(
        "test",
        {
            "chat_model": {"provider": "fake", "reply": "Hello."},
            "knowledge_base": {"provider": "sample"},
            "translation": translation,
        },
    )


async def test_translation_is_optional_and_comes_from_the_profile() -> None:
    without = await build(
        Profile(
            "test",
            {
                "chat_model": {"provider": "fake", "reply": "Hello."},
                "knowledge_base": {"provider": "sample"},
            },
        ),
        tutor_db=":memory:",
    )
    with_it = await build(_translating_profile({"provider": "fake"}), tutor_db=":memory:")

    assert without.translator is None
    assert with_it.translator is not None
    assert with_it.translator.id == "fake:scripted"
    await without.aclose()
    await with_it.aclose()


async def test_a_typo_in_the_translation_section_stops_the_build() -> None:
    with pytest.raises(ProfileError, match="translation.thread"):
        await build(
            _translating_profile({"provider": "ctranslate2", "thread": 2}), tutor_db=":memory:"
        )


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


def test_speech_builds_the_profile_s_hindi_model_and_loads_it_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = tmp_path / "speech.toml"
    profile.write_text(
        '[speech_to_text]\nprovider = "sherpa"\nmodel = "canary-180m-flash-int8"\n'
        'hindi_model = "indic-conformer-int8"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AITUTOR_PROFILE", str(profile))
    monkeypatch.setenv("AITUTOR_MODELS_DIR", str(tmp_path / "models"))

    service = importlib.import_module("ai_tutor.composition.build").build_speech_service()

    assert service is not None
    try:
        assert service.speaks("hi-IN")
        assert service.model_for("hi-IN") == "indic-conformer-int8"
        ready, hint = service.health("hi-IN")
        assert not ready and "fetch_stt_model indic-conformer-int8" in hint
    finally:
        service.close()
