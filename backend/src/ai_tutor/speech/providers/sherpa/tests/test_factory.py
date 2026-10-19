from pathlib import Path

import pytest

from ai_tutor.common.profile import load_profile
from ai_tutor.speech import create_speech_to_text
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText

SHIPPED_PROFILE = Path(__file__).resolve().parents[6] / "profiles" / "reference-8gb.toml"


def test_factory_builds_sherpa_with_profile_values_and_model_paths(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    values = {
        "provider": "sherpa",
        "model_dir": "{models}/stt/custom-english-model",
        "threads": 3,
        "sample_rate": 16000,
        "feature_dim": 80,
        "max_utterance_s": 24,
        "vad_min_silence_ms": 850,
        "model": "custom-english-model",
    }

    provider = create_speech_to_text(values, models_dir)

    assert isinstance(provider, SherpaSpeechToText)
    config = provider.config
    assert config.model_dir == models_dir / "stt" / "custom-english-model"
    assert config.encoder == config.model_dir / "encoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx"
    assert config.decoder == config.model_dir / "decoder-epoch-10-avg-5-chunk-64-left-256.int8.onnx"
    assert config.joiner == config.model_dir / "joiner-epoch-10-avg-5-chunk-64-left-256.int8.onnx"
    assert config.tokens == config.model_dir / "tokens.txt"
    assert config.vad_model == config.model_dir / "silero_vad.onnx"
    assert config.threads == 3
    assert config.sample_rate == 16000
    assert config.feature_dim == 80
    assert config.max_utterance_s == 24
    assert config.vad_min_silence_ms == 850
    assert config.model_id == "custom-english-model"
    assert provider.endpoint_rules == {
        "rule1_min_trailing_silence": 0.85,
        "rule2_min_trailing_silence": 1.2,
        "rule3_min_utterance_length": 20.0,
    }
    provider.close()


def test_factory_builds_canary_for_a_canary_model_in_its_own_folder(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    values = {
        "provider": "sherpa",
        "model": "canary-180m-flash-int8",
        "threads": 3,
        "max_utterance_s": 24,
        "vad_min_silence_ms": 900,
        "feature_dim": 80,
    }

    provider = create_speech_to_text(values, models_dir)

    assert isinstance(provider, CanarySpeechToText)
    assert provider.cased_output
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


def test_factory_finds_a_zipformer_by_its_model_name_when_no_folder_is_given(
    tmp_path: Path,
) -> None:
    provider = create_speech_to_text(
        {"provider": "sherpa", "model": "indian-english-zipformer-int8"}, tmp_path
    )

    assert isinstance(provider, SherpaSpeechToText)
    assert not provider.cased_output
    assert provider.config.model_dir == tmp_path / "stt" / "indian-english-zipformer-int8"
    provider.close()


@pytest.mark.parametrize("model", ["canary-180m-flash-int8", "indian-english-zipformer-int8"])
def test_the_shipped_profile_finds_an_overridden_model_in_its_own_folder(
    tmp_path: Path, model: str
) -> None:
    profile = load_profile(SHIPPED_PROFILE, {"AITUTOR__SPEECH_TO_TEXT__MODEL": model})

    provider = create_speech_to_text(profile.section("speech_to_text"), tmp_path)

    assert isinstance(provider, CanarySpeechToText | SherpaSpeechToText)
    assert provider.config.model_dir == tmp_path / "stt" / model
    provider.close()
