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


# The online prompt is fetched only from NavGurukul's gateway, with this laptop's token, for a
# modular set; anything else keeps the bundled set (tutor/remote_prompts.py).
def _gateway_profile(base_url: str) -> Profile:
    return Profile("t", {"chat_model": {
        "provider": "hybrid",
        "primary": {
            "provider": "openai_compat", "base_url": base_url, "api_key_env": "TEST_GATEWAY_TOKEN",
        },
        "fallback": {"provider": "fake"},
    }})


@pytest.mark.parametrize(
    ("base_url", "token", "template_set", "fetches"),
    [
        ("https://x.supabase.co/functions/v1/tutor-llm", "tok", "deepseek-v2", True),
        ("https://x.supabase.co/functions/v1/tutor-llm", None, "deepseek-v2", False),
        ("https://api.deepseek.com", "tok", "deepseek-v2", False),
        ("https://x.supabase.co/functions/v1/tutor-llm", "tok", "deepseek-v1", False),
    ],
)
async def test_the_online_prompt_is_fetched_only_from_the_gateway(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    base_url: str,
    token: str | None,
    template_set: str,
    fetches: bool,
) -> None:
    from ai_tutor.composition.build import _online_prompts
    from ai_tutor.tutor import PromptSettings, TurnPolicy

    if token is None:
        monkeypatch.delenv("TEST_GATEWAY_TOKEN", raising=False)
    else:
        monkeypatch.setenv("TEST_GATEWAY_TOKEN", token)
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    policy = TurnPolicy(online=TurnPolicy(prompts=PromptSettings(template_set)))

    prompts = _online_prompts(_gateway_profile(base_url), policy, None)

    assert (prompts is not None) is fetches
    if prompts is not None:
        assert prompts._url == "https://x.supabase.co/functions/v1/tutor-prompt"
        assert prompts._cache == tmp_path / "prompts" / "deepseek-v2.json"
        await prompts.aclose()
    assert _online_prompts(_gateway_profile(base_url), TurnPolicy(), None) is None


@pytest.mark.parametrize(
    ("profile", "channel"), [("dev.toml", "dev"), ("reference-8gb.toml", "prod")]
)
async def test_a_checkout_fetches_dev_and_an_installed_app_prod(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: str, channel: str
) -> None:
    """#79: the profile decides the channel; dev keeps its copy apart from prod's."""
    from ai_tutor.common.profile import load_profile
    from ai_tutor.composition.build import _online_prompts
    from ai_tutor.tutor import PromptSettings, TurnPolicy

    online = load_profile(Path(__file__).resolve().parents[4] / "profiles" / profile).section(
        "prompts"
    )["online"]
    assert online["channel"] == channel

    monkeypatch.setenv("TEST_GATEWAY_TOKEN", "tok")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    policy = TurnPolicy(online=TurnPolicy(prompts=PromptSettings(**online)))
    prompts = _online_prompts(
        _gateway_profile("https://x.supabase.co/functions/v1/tutor-llm"), policy, None
    )
    assert prompts is not None and prompts._channel == channel
    suffix = "" if channel == "prod" else ".dev"
    assert prompts._cache == tmp_path / "prompts" / f"deepseek-v2{suffix}.json"
    await prompts.aclose()


async def test_a_release_installers_launcher_pins_the_prompt_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#79: the launcher's AITUTOR__PROMPTS__ONLINE__MIN_VERSION reaches the prompt fetcher."""
    from ai_tutor.common.profile import load_profile
    from ai_tutor.composition.build import _online_prompts
    from ai_tutor.tutor import PromptSettings, TurnPolicy

    profile = Path(__file__).resolve().parents[4] / "profiles" / "reference-8gb.toml"
    online = load_profile(profile, {"AITUTOR__PROMPTS__ONLINE__MIN_VERSION": "9"}).section(
        "prompts"
    )["online"]
    assert online["min_version"] == 9

    monkeypatch.setenv("TEST_GATEWAY_TOKEN", "tok")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    policy = TurnPolicy(online=TurnPolicy(prompts=PromptSettings(**online)))
    prompts = _online_prompts(
        _gateway_profile("https://x.supabase.co/functions/v1/tutor-llm"), policy, None
    )
    assert prompts is not None and prompts._min_version == 9
    await prompts.aclose()


# The offline prompt (poc-v1) is fetched from the gateway too, whichever model answers, and kept
# on disk for offline use; anything but the gateway with a token keeps the bundled set.
@pytest.mark.parametrize(
    ("base_url", "token", "fetches"),
    [
        ("https://x.supabase.co/functions/v1/tutor-llm", "tok", True),
        ("https://x.supabase.co/functions/v1/tutor-llm", None, False),  # not enrolled yet
        ("https://api.deepseek.com", "tok", False),  # a developer's DeepSeek key
    ],
)
async def test_the_offline_prompt_is_fetched_only_from_the_gateway(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, base_url: str, token: str | None,
    fetches: bool,
) -> None:
    from ai_tutor.composition.build import _offline_prompts
    from ai_tutor.tutor import TurnPolicy

    if token is None:
        monkeypatch.delenv("TEST_GATEWAY_TOKEN", raising=False)
    else:
        monkeypatch.setenv("TEST_GATEWAY_TOKEN", token)
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))

    prompts = _offline_prompts(_gateway_profile(base_url), TurnPolicy(), None)  # no online policy

    assert (prompts is not None) is fetches
    if prompts is not None:
        assert prompts._kind == "offline" and prompts._bundled.name == "poc-v1"
        assert prompts._cache == tmp_path / "prompts" / "poc-v1.json"
        await prompts.aclose()
    assert _offline_prompts(_gateway_profile(base_url), TurnPolicy(), ":memory:") is None


@pytest.mark.parametrize(
    ("profile", "channel"), [("dev.toml", "dev"), ("reference-8gb.toml", "prod")]
)
async def test_the_offline_prompt_channel_follows_the_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: str, channel: str
) -> None:
    from ai_tutor.common.profile import load_profile
    from ai_tutor.composition.build import _offline_prompts
    from ai_tutor.tutor import PromptSettings, TurnPolicy

    prompts_section = dict(load_profile(
        Path(__file__).resolve().parents[4] / "profiles" / profile
    ).section("prompts"))
    prompts_section.pop("online")
    assert prompts_section == {"template_set": "poc-v1", "channel": channel}

    monkeypatch.setenv("TEST_GATEWAY_TOKEN", "tok")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    prompts = _offline_prompts(
        _gateway_profile("https://x.supabase.co/functions/v1/tutor-llm"),
        TurnPolicy(prompts=PromptSettings(**prompts_section)), None,
    )
    assert prompts is not None and prompts._channel == channel
    suffix = "" if channel == "prod" else ".dev"
    assert prompts._cache == tmp_path / "prompts" / f"poc-v1{suffix}.json"
    await prompts.aclose()


async def test_each_prompt_keeps_its_own_release_version_and_channel() -> None:
    """[prompts] min_version is the offline prompt's (AITUTOR__PROMPTS__MIN_VERSION from the
    launcher): it must never become the online prompt's, or a test build would refuse every
    online version below it. Other [prompts] values still reach [prompts.online]."""
    profile = Profile("test", {
        "chat_model": {"provider": "fake", "reply": "Hello."},
        "knowledge_base": {"provider": "sample"},
        "prompts": {
            "template_set": "poc-v1", "channel": "dev", "min_version": 7,
            "online": {"template_set": "deepseek-v2"},
        },
    })
    services = await build(profile, tutor_db=":memory:")
    try:
        policy = services.turns._policy
        assert policy.online is not None
        assert (policy.prompts.min_version, policy.prompts.channel) == (7, "dev")
        assert (policy.online.prompts.min_version, policy.online.prompts.channel) == (None, "prod")
        assert policy.online.prompts.template_set == "deepseek-v2"
    finally:
        await services.aclose()


async def test_a_release_installers_launcher_pins_the_offline_prompt_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ai_tutor.common.profile import load_profile
    from ai_tutor.composition.build import _offline_prompts
    from ai_tutor.tutor import PromptSettings, TurnPolicy

    profile = Path(__file__).resolve().parents[4] / "profiles" / "reference-8gb.toml"
    section = dict(load_profile(profile, {
        "AITUTOR__PROMPTS__MIN_VERSION": "3", "AITUTOR__PROMPTS__ONLINE__MIN_VERSION": "9",
    }).section("prompts"))
    online = section.pop("online")
    assert (section["min_version"], online["min_version"]) == (3, 9)

    monkeypatch.setenv("TEST_GATEWAY_TOKEN", "tok")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(tmp_path / "tutor.db"))
    prompts = _offline_prompts(
        _gateway_profile("https://x.supabase.co/functions/v1/tutor-llm"),
        TurnPolicy(prompts=PromptSettings(**section)), None,
    )
    assert prompts is not None and prompts._min_version == 3
    await prompts.aclose()
