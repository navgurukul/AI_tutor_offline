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



@pytest.mark.parametrize(
    ("model", "restorer_loaded"),
    [("canary-180m-flash-int8", False), ("indian-english-zipformer-int8", True)],
)
def test_speech_takes_its_model_from_the_profile_overrides_and_cases_only_upper_case_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model: str, restorer_loaded: bool
) -> None:
    profile = tmp_path / "speech.toml"
    profile.write_text(
        '[speech_to_text]\nprovider = "sherpa"\nmodel = "indian-english-zipformer-int8"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AITUTOR_PROFILE", str(profile))
    monkeypatch.setenv("AITUTOR_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("AITUTOR__SPEECH_TO_TEXT__MODEL", model)
    loaded: list[Path] = []

    def restorer(model_dir: Path) -> Mock:
        loaded.append(model_dir)
        return Mock()

    build_module = importlib.import_module("ai_tutor.composition.build")
    monkeypatch.setattr(build_module, "make_transcript_case_restorer", restorer)

    service = build_module.build_speech_service()

    assert service is not None
    try:
        assert service.model_id == model
        assert service.case_restoration_needed is restorer_loaded
        assert service.case_restoration_available is restorer_loaded
        assert loaded == ([tmp_path / "models" / "stt" / "case-restorer"] if restorer_loaded else [])
    finally:
        service.close()
