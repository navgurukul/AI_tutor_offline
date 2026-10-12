import hashlib
import json
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import SherpaSttConfig, _sha256_file


def test_incremental_hash_matches_sha256(tmp_path: Path, monkeypatch) -> None:
    import ai_tutor.speech.providers.sherpa.config as config_module

    sample = tmp_path / "sample.onnx"
    sample.write_bytes(bytes(range(256)) * 5)
    monkeypatch.setattr(config_module, "_HASH_CHUNK_BYTES", 137)

    assert _sha256_file(sample) == hashlib.sha256(sample.read_bytes()).hexdigest()
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText


def test_stt_config_requires_exact_input_sample_rate(tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path, sample_rate=44100)

    with pytest.raises(ValueError, match="sample_rate must be 16000"):
        config.validate()


def test_stt_config_reports_missing_offline_assets(tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path)

    with pytest.raises(FileNotFoundError, match="silero_vad.onnx"):
        config.validate()


def test_stt_config_accepts_complete_asset_directory(tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path)
    hashes = {}
    for path in (config.encoder, config.decoder, config.joiner, config.tokens, config.vad_model):
        path.write_bytes(b"fixture-" + path.name.encode())
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / config.manifest_name).write_text(
        json.dumps(
            {"model_id": config.model_id, "revision": config.model_revision, "sha256": hashes}
        ),
        encoding="utf-8",
    )

    config.validate()


def test_stt_config_rejects_hash_mismatch(tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path)
    hashes = {}
    for path in (config.encoder, config.decoder, config.joiner, config.tokens, config.vad_model):
        path.write_bytes(b"fixture")
        hashes[path.name] = "0" * 64
    (tmp_path / config.manifest_name).write_text(
        json.dumps(
            {"model_id": config.model_id, "revision": config.model_revision, "sha256": hashes}
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="hash mismatch"):
        config.validate()


def test_stt_config_rejects_unpinned_model_revision(tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path)
    hashes = {}
    for path in (config.encoder, config.decoder, config.joiner, config.tokens, config.vad_model):
        path.write_bytes(b"fixture")
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / config.manifest_name).write_text(
        json.dumps({"model_id": config.model_id, "revision": "main", "sha256": hashes}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="revision"):
        config.validate()


def test_provider_initializes_zipformer_and_silero_from_profile(monkeypatch, tmp_path: Path) -> None:
    config = SherpaSttConfig(model_dir=tmp_path, threads=2, vad_min_silence_ms=650)
    hashes = {}
    for path in (config.encoder, config.decoder, config.joiner, config.tokens, config.vad_model):
        path.write_bytes(b"fixture-" + path.name.encode())
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / config.manifest_name).write_text(
        json.dumps(
            {"model_id": config.model_id, "revision": config.model_revision, "sha256": hashes}
        ),
        encoding="utf-8",
    )

    calls = {}

    class FakeRecognizer:
        @staticmethod
        def from_transducer(**kwargs):
            calls["recognizer"] = kwargs
            return FakeRecognizer()

    class FakeVadConfig:
        def __init__(self):
            self.silero_vad = SimpleNamespace(model=None, min_silence_duration=None)
            self.sample_rate = None

    class FakeVad:
        def __init__(self, config, buffer_size_in_seconds):
            calls["vad"] = config
            calls["buffer"] = buffer_size_in_seconds

    monkeypatch.setitem(
        sys.modules,
        "sherpa_onnx",
        SimpleNamespace(
            OnlineRecognizer=FakeRecognizer,
            VadModelConfig=FakeVadConfig,
            VoiceActivityDetector=FakeVad,
        ),
    )

    provider = SherpaSpeechToText(config)

    available, hint = provider.health()
    assert available, hint
    assert calls["recognizer"]["encoder"] == str(config.encoder)
    assert calls["recognizer"]["provider"] == "cpu"
    assert calls["recognizer"]["enable_endpoint_detection"] is True
    assert calls["recognizer"]["rule1_min_trailing_silence"] == 0.65
    assert calls["recognizer"]["rule2_min_trailing_silence"] == 1.2
    assert calls["recognizer"]["rule3_min_utterance_length"] == 20.0
    assert provider.endpoint_rules == {
        "rule1_min_trailing_silence": 0.65,
        "rule2_min_trailing_silence": 1.2,
        "rule3_min_utterance_length": 20.0,
    }
    assert calls["vad"].silero_vad.model == str(config.vad_model)
    assert calls["vad"].silero_vad.min_silence_duration == 0.65
