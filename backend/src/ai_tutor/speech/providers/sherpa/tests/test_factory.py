from pathlib import Path

from ai_tutor.speech import create_speech_to_text
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText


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
