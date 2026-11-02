from pathlib import Path

import pytest

from ai_tutor.common.profile import load_profile
from ai_tutor.speech import create_hindi_speech_to_text, create_speech_to_text
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.indic_conformer import IndicConformerSpeechToText

SHIPPED_PROFILE = Path(__file__).resolve().parents[6] / "profiles" / "reference-8gb.toml"


def test_factory_builds_canary_for_a_canary_model_in_its_own_folder(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    values = {
        "provider": "sherpa",
        "model": "canary-180m-flash-int8",
        "threads": 3,
        "max_utterance_s": 24,
        "vad_min_silence_ms": 900,
    }

    provider = create_speech_to_text(values, models_dir)
    assert isinstance(provider, CanarySpeechToText)
    config = provider.config
    assert config.model_dir == models_dir / "stt" / "canary-180m-flash-int8"
    assert config.encoder == config.model_dir / "encoder.int8.onnx"
    assert config.decoder == config.model_dir / "decoder.int8.onnx"
    assert config.threads == 3
    assert config.max_utterance_s == 24
    assert config.end_silence_ms == 900
    assert config.model_id == "canary-180m-flash-int8"
    # Without its files the provider loads but reports how to fetch them.
    ready, hint = provider.health()
    assert not ready
    assert hint is not None and "fetch_stt_model canary-180m-flash-int8" in hint
    provider.close()


def test_factory_rejects_non_canary_models(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="expected a Canary model"):
        create_speech_to_text(
            {"provider": "sherpa", "model": "unsupported-model"}, tmp_path
        )


def test_the_shipped_profile_finds_canary_in_its_own_folder(
    tmp_path: Path,
) -> None:
    model = "canary-180m-flash-int8"
    profile = load_profile(SHIPPED_PROFILE)

    provider = create_speech_to_text(profile.section("speech_to_text"), tmp_path)

    assert isinstance(provider, CanarySpeechToText)
    assert provider.config.model_dir == tmp_path / "stt" / model
    provider.close()


def test_a_profile_without_a_hindi_model_has_none(tmp_path: Path) -> None:
    assert create_hindi_speech_to_text({"provider": "sherpa"}, tmp_path) is None


def test_factory_builds_indic_conformer_in_its_own_folder_and_loads_nothing(
    tmp_path: Path,
) -> None:
    values = {
        "hindi_model": "indic-conformer-int8",
        "threads": 3,
        "max_utterance_s": 24,
        "vad_min_silence_ms": 900,
    }

    provider = create_hindi_speech_to_text(values, tmp_path)

    assert isinstance(provider, IndicConformerSpeechToText)
    config = provider.config
    assert config.model_dir == tmp_path / "stt" / "indic-conformer-int8"
    assert (config.threads, config.max_utterance_s, config.end_silence_ms) == (3, 24, 900)
    assert config.model_id == "indic-conformer-int8"
    assert provider._recognizer is None


def test_factory_rejects_a_hindi_model_it_does_not_know(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="expected an IndicConformer model"):
        create_hindi_speech_to_text({"hindi_model": "whisper-hindi"}, tmp_path)


@pytest.mark.parametrize("name", ["reference-8gb.toml", "dev.toml"])
def test_the_shipped_profiles_name_the_hindi_model(name: str, tmp_path: Path) -> None:
    profile = load_profile(SHIPPED_PROFILE.with_name(name))

    provider = create_hindi_speech_to_text(profile.section("speech_to_text"), tmp_path)

    assert isinstance(provider, IndicConformerSpeechToText)
    assert provider.config.model_dir == tmp_path / "stt" / "indic-conformer-int8"
