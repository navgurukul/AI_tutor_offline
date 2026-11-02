import hashlib
import json
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import (
    CanarySttConfig,
    IndicConformerSttConfig,
    OfflineSttConfig,
    _sha256_file,
)


def test_incremental_hash_matches_sha256(tmp_path: Path, monkeypatch) -> None:
    import ai_tutor.speech.providers.sherpa.config as config_module

    sample = tmp_path / "sample.onnx"
    sample.write_bytes(bytes(range(256)) * 5)
    monkeypatch.setattr(config_module, "_HASH_CHUNK_BYTES", 137)

    assert _sha256_file(sample) == hashlib.sha256(sample.read_bytes()).hexdigest()
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.indic_conformer import IndicConformerSpeechToText


def _write_canary_assets(config: OfflineSttConfig, model_id: str | None = None) -> None:
    hashes = {}
    for path in config.assets:
        path.write_bytes(b"fixture-" + path.name.encode())
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (config.model_dir / config.manifest_name).write_text(
        json.dumps(
            {
                "model_id": model_id or config.model_id,
                "revision": config.model_revision,
                "sha256": hashes,
            }
        ),
        encoding="utf-8",
    )


def test_canary_config_names_missing_files_and_the_command_that_fetches_them(
    tmp_path: Path,
) -> None:
    config = CanarySttConfig(model_dir=tmp_path)

    with pytest.raises(FileNotFoundError, match="encoder.int8.onnx") as missing:
        config.validate()
    assert "fetch_stt_model canary-180m-flash-int8" in str(missing.value)


def test_canary_config_accepts_its_pinned_assets(tmp_path: Path) -> None:
    config = CanarySttConfig(model_dir=tmp_path)
    _write_canary_assets(config)

    config.validate()


def test_canary_config_rejects_a_manifest_with_another_model_id(tmp_path: Path) -> None:
    config = CanarySttConfig(model_dir=tmp_path)
    _write_canary_assets(config, model_id="canary-other-model")

    with pytest.raises(ValueError, match="identifies 'canary-other-model'"):
        config.validate()


def test_canary_provider_loads_canary_and_silero_from_profile(
    monkeypatch, tmp_path: Path
) -> None:
    config = CanarySttConfig(model_dir=tmp_path, threads=3, max_utterance_s=24)
    _write_canary_assets(config)
    calls = {}

    class FakeRecognizer:
        @staticmethod
        def from_nemo_canary(**kwargs):
            calls["recognizer"] = kwargs
            return FakeRecognizer()

    class FakeVadConfig:
        def __init__(self):
            self.silero_vad = SimpleNamespace(model=None, min_silence_duration=None)
            self.sample_rate = None

    class FakeVad:
        def __init__(self, config, buffer_size_in_seconds):
            calls["vad"] = config

    monkeypatch.setitem(
        sys.modules,
        "sherpa_onnx",
        SimpleNamespace(
            OfflineRecognizer=FakeRecognizer,
            VadModelConfig=FakeVadConfig,
            VoiceActivityDetector=FakeVad,
        ),
    )

    provider = CanarySpeechToText(config)

    available, hint = provider.health()
    assert available, hint
    assert calls["recognizer"] == {
        "encoder": str(config.encoder),
        "decoder": str(config.decoder),
        "tokens": str(config.tokens),
        "src_lang": "en",
        "tgt_lang": "en",
        "num_threads": 3,
        "provider": "cpu",
    }
    # The VAD's pause is the phrase boundary, not the end of the dictation.
    assert calls["vad"].silero_vad.min_silence_duration == 0.5
    assert calls["vad"].silero_vad.max_speech_duration == 24.0
    assert calls["vad"].silero_vad.model == str(config.vad_model)


def _fake_sherpa(monkeypatch, loads: list[dict]) -> None:
    class FakeRecognizer:
        @staticmethod
        def from_nemo_ctc(**kwargs):
            loads.append(kwargs)
            return FakeRecognizer()

    class FakeVadConfig:
        def __init__(self):
            self.silero_vad = SimpleNamespace(model=None, min_silence_duration=None)
            self.sample_rate = None

    class FakeVad:
        def __init__(self, config, buffer_size_in_seconds):
            pass

    monkeypatch.setitem(
        sys.modules,
        "sherpa_onnx",
        SimpleNamespace(
            OfflineRecognizer=FakeRecognizer,
            VadModelConfig=FakeVadConfig,
            VoiceActivityDetector=FakeVad,
        ),
    )


def test_indic_conformer_config_names_missing_files_and_the_command_that_fetches_them(
    tmp_path: Path,
) -> None:
    provider = IndicConformerSpeechToText(IndicConformerSttConfig(model_dir=tmp_path))

    ready, hint = provider.health()

    assert not ready
    assert hint is not None
    assert "model.int8.onnx" in hint
    assert "fetch_stt_model indic-conformer-int8" in hint


def test_indic_conformer_loads_with_its_first_stream_and_not_before(
    monkeypatch, tmp_path: Path
) -> None:
    config = IndicConformerSttConfig(model_dir=tmp_path, threads=3)
    _write_canary_assets(config)
    loads: list[dict] = []
    _fake_sherpa(monkeypatch, loads)

    provider = IndicConformerSpeechToText(config)

    assert provider.health() == (True, None)
    assert loads == []

    provider.create_stream()

    assert loads == [
        {
            "model": str(config.model),
            "tokens": str(config.tokens),
            "num_threads": 3,
            "provider": "cpu",
        }
    ]


def test_a_freed_model_stays_healthy_and_loads_again_without_hashing_again(
    monkeypatch, tmp_path: Path
) -> None:
    import ai_tutor.speech.providers.sherpa.config as config_module

    config = IndicConformerSttConfig(model_dir=tmp_path)
    _write_canary_assets(config)
    loads: list[dict] = []
    _fake_sherpa(monkeypatch, loads)
    hashed: list[Path] = []
    real_hash = config_module._sha256_file

    def counting_hash(path: Path) -> str:
        hashed.append(path)
        return real_hash(path)

    monkeypatch.setattr(config_module, "_sha256_file", counting_hash)
    provider = IndicConformerSpeechToText(config)
    provider.create_stream()
    assert len(hashed) == len(config.assets)

    provider.release()

    assert provider.health() == (True, None)
    provider.create_stream()
    assert len(loads) == 2
    assert len(hashed) == len(config.assets)


def test_a_model_that_fails_its_check_is_unhealthy_and_opens_no_stream(
    monkeypatch, tmp_path: Path
) -> None:
    config = IndicConformerSttConfig(model_dir=tmp_path)
    _write_canary_assets(config)
    config.model.write_bytes(b"corrupted")
    _fake_sherpa(monkeypatch, [])
    provider = IndicConformerSpeechToText(config)

    with pytest.raises(RuntimeError, match="hash mismatch"):
        provider.create_stream()

    ready, hint = provider.health()
    assert not ready
    assert hint is not None and "hash mismatch" in hint


def test_canary_released_for_hindi_stays_healthy(monkeypatch, tmp_path: Path) -> None:
    config = CanarySttConfig(model_dir=tmp_path)
    _write_canary_assets(config)

    class FakeRecognizer:
        loads = 0

        @staticmethod
        def from_nemo_canary(**kwargs):
            FakeRecognizer.loads += 1
            return FakeRecognizer()

    class FakeVadConfig:
        def __init__(self):
            self.silero_vad = SimpleNamespace(model=None, min_silence_duration=None)
            self.sample_rate = None

    monkeypatch.setitem(
        sys.modules,
        "sherpa_onnx",
        SimpleNamespace(
            OfflineRecognizer=FakeRecognizer,
            VadModelConfig=FakeVadConfig,
            VoiceActivityDetector=lambda config, buffer_size_in_seconds: object(),
        ),
    )
    provider = CanarySpeechToText(config)
    assert FakeRecognizer.loads == 1, "Canary loads with the app"

    provider.release()

    assert provider.health() == (True, None)
    provider.create_stream()
    assert FakeRecognizer.loads == 2
