from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ai_tutor.common.profile import ProfileError, load_profile
from ai_tutor.common.providers import read_settings
from ai_tutor.common.registry import load_factory

PROFILE = """
profile = "example"

[chat_model]
provider = "ollama"
model    = "qwen3.5:2b-q4_K_M"
num_ctx  = 4096
"""


def write(tmp_path: Path, text: str = PROFILE) -> Path:
    path = tmp_path / "example.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_profile_has_a_name_and_sections(tmp_path: Path) -> None:
    profile = load_profile(write(tmp_path), environ={})

    assert profile.name == "example"
    assert profile.section("chat_model")["num_ctx"] == 4096


def test_an_environment_variable_overrides_one_key_with_its_toml_type(tmp_path: Path) -> None:
    environ = {
        "AITUTOR__CHAT_MODEL__MODEL": "qwen2.5:1.5b",
        "AITUTOR__CHAT_MODEL__NUM_CTX": "2048",
        "AITUTOR__GENERATION__TEMPERATURE": "0.5",
        "AITUTOR_PROFILE": "other.toml",  # a launcher setting, not an override
    }

    profile = load_profile(write(tmp_path), environ=environ)

    assert profile.section("chat_model")["model"] == "qwen2.5:1.5b"
    assert profile.section("chat_model")["num_ctx"] == 2048
    assert profile.section("generation")["temperature"] == 0.5


def test_a_missing_section_is_an_error_only_when_it_is_required(tmp_path: Path) -> None:
    profile = load_profile(write(tmp_path), environ={})

    assert profile.section("generation", required=False) == {}
    with pytest.raises(ProfileError, match="^knowledge_base: missing"):
        profile.section("knowledge_base")


def test_a_broken_file_says_so(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="not valid TOML"):
        load_profile(write(tmp_path, "[chat_model"), environ={})


@dataclass(frozen=True)
class Example:
    model: str
    num_ctx: int = 4096
    temperature: float = 0.3
    keep_alive: int | str = "30m"
    think: bool = False


def test_a_section_is_read_into_its_dataclass() -> None:
    section = {"provider": "ollama", "model": "m", "temperature": 1, "keep_alive": -1}

    settings = read_settings(Example, section, "chat_model")

    assert settings == Example(model="m", temperature=1.0, keep_alive=-1)
    assert isinstance(settings.temperature, float)


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({"model": "m", "num_ctxx": 1}, r"^chat_model\.num_ctxx: unknown setting$"),
        ({}, r"^chat_model\.model: required$"),
        ({"model": "m", "num_ctx": "4096"}, r"^chat_model\.num_ctx: expected a whole number"),
        ({"model": "m", "num_ctx": True}, r"^chat_model\.num_ctx: expected a whole number"),
        ({"model": "m", "think": "no"}, r"^chat_model\.think: expected true or false"),
    ],
)
def test_a_wrong_setting_names_its_key_path(section: dict[str, Any], message: str) -> None:
    with pytest.raises(ProfileError, match=message):
        read_settings(Example, section, "chat_model")


def test_the_registry_finds_a_provider_by_its_folder() -> None:
    factory = load_factory("llm", "fake", "create_chat_model", section="chat_model")

    assert factory.__name__ == "create_chat_model"


def test_an_unknown_provider_names_the_key_path() -> None:
    with pytest.raises(ProfileError, match=r"^chat_model\.provider: no llm provider named"):
        load_factory("llm", "llama-cpp", "create_chat_model", section="chat_model")
