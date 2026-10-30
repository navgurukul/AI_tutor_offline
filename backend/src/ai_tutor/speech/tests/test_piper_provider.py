import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import ClassVar

import pytest

from ai_tutor.speech import SpeechUnavailable, TtsService
from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider


class FakePiperVoice:
    load_calls: ClassVar[list[tuple[Path, Path]]] = []
    synth_calls: ClassVar[list[tuple[str, object]]] = []

    @classmethod
    def load(cls, *, model_path: Path, config_path: Path) -> "FakePiperVoice":
        cls.load_calls.append((Path(model_path), Path(config_path)))
        return cls()

    def __init__(self) -> None:
        self.config = SimpleNamespace(sample_rate=22050)

    def synthesize(self, text: str, *, syn_config: object) -> list[object]:
        self.synth_calls.append((text, syn_config))
        return [
            SimpleNamespace(
                sample_rate=22050,
                sample_width=2,
                sample_channels=1,
                audio_int16_bytes=b"\x01\x00\x02\x00",
            ),
            SimpleNamespace(
                sample_rate=22050,
                sample_width=2,
                sample_channels=1,
                audio_int16_bytes=b"\x03\x00",
            ),
        ]


class FakeSynthesisConfig:
    def __init__(self, *, length_scale: float) -> None:
        self.length_scale = length_scale


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    FakePiperVoice.load_calls.clear()
    FakePiperVoice.synth_calls.clear()
    fake_module = ModuleType("piper")
    fake_module.PiperVoice = FakePiperVoice  # type: ignore[attr-defined]
    fake_module.SynthesisConfig = FakeSynthesisConfig  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "piper", fake_module)


def _config(tmp_path: Path) -> PiperConfig:
    model = tmp_path / "model.onnx"
    config = tmp_path / "model.onnx.json"
    model.touch()
    config.write_text("{}", encoding="utf-8")
    return PiperConfig(model_path=model, config_path=config)


def test_config_uses_only_spicor_and_accepts_install_directory_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AI_TUTOR_TTS_MODEL_PATH", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_CONFIG_PATH", raising=False)
    model_dir = tmp_path / "models" / "tts-spicor"
    monkeypatch.setenv("AI_TUTOR_TTS_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("AI_TUTOR_TTS_VOICE_ID", "legacy-test-voice")
    monkeypatch.setenv("AI_TUTOR_TTS_VOICE_NAME", "Legacy test voice")
    monkeypatch.setenv("AI_TUTOR_TTS_LANGUAGE", "legacy-test-language")

    config = PiperConfig.from_environment()

    assert config.model_path == model_dir / "model.onnx"
    assert config.config_path == model_dir / "model.onnx.json"
    assert (config.voice_id, config.voice_name, config.language) == (
        "en_IN-spicor",
        "SPICOR Indian English",
        "en-IN",
    )
    assert isinstance(config.model_path, Path)


def test_default_configuration_selects_local_spicor_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_TUTOR_TTS_MODEL_DIR", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_MODEL_PATH", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_CONFIG_PATH", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_VOICE_ID", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_VOICE_NAME", raising=False)
    monkeypatch.delenv("AI_TUTOR_TTS_LANGUAGE", raising=False)

    config = PiperConfig.from_environment()

    backend = Path(__file__).resolve().parents[4]
    assert config.model_path == backend / "models" / "tts-spicor" / "model.onnx"
    assert config.config_path == backend / "models" / "tts-spicor" / "model.onnx.json"
    assert (config.voice_id, config.voice_name, config.language) == (
        "en_IN-spicor",
        "SPICOR Indian English",
        "en-IN",
    )


@pytest.mark.parametrize("missing", ["model", "config"])
def test_missing_model_or_config_fails_clearly(tmp_path: Path, missing: str) -> None:
    config = _config(tmp_path)
    if missing == "model":
        config.model_path.unlink()
    else:
        config.config_path.unlink()

    with pytest.raises(SpeechUnavailable, match=f"{missing}"):
        PiperProvider(config)


def test_piper_runtime_missing_fails_clearly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "piper", None)

    with pytest.raises(SpeechUnavailable, match="runtime is not installed"):
        PiperProvider(_config(tmp_path))


def test_invalid_model_or_config_is_mapped_to_speech_error(
    runtime: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail_load(**kwargs: object) -> None:
        raise ValueError("invalid json/model details")

    monkeypatch.setattr(FakePiperVoice, "load", fail_load)

    with pytest.raises(SpeechUnavailable, match="could not load") as error:
        PiperProvider(_config(tmp_path))
    assert isinstance(error.value.__cause__, ValueError)


def test_provider_loads_once_reuses_voice_and_converts_audio(runtime: None, tmp_path: Path) -> None:
    config = _config(tmp_path)
    provider = PiperProvider(config)

    first = provider.synthesize("Hello.", speed=2.0)
    second = provider.synthesize("Again.")

    assert len(FakePiperVoice.load_calls) == 1
    assert FakePiperVoice.load_calls[0] == (config.model_path, config.config_path)
    assert FakePiperVoice.synth_calls[0][0] == "Hello."
    assert FakePiperVoice.synth_calls[0][1].length_scale == 0.5  # type: ignore[attr-defined]
    assert first.data == b"\x01\x00\x02\x00\x03\x00"
    assert first.sample_rate == 22050
    assert first.channels == 1
    assert first.sample_width_bytes == 2
    assert second.data == first.data
    assert provider.last_first_audio_ms is not None


def test_tts_service_filters_emoji_before_piper_synthesis(runtime: None, tmp_path: Path) -> None:
    provider = PiperProvider(_config(tmp_path))

    TtsService(provider).synthesize("Hello! 👋 Welcome to class. ⚡")

    assert FakePiperVoice.synth_calls[0][0] == "Hello! Welcome to class."


def test_provider_lists_configured_voice(runtime: None, tmp_path: Path) -> None:
    provider = PiperProvider(_config(tmp_path))

    voice = provider.list_voices()[0]
    assert voice.voice_id == "en_IN-spicor"
    assert voice.name == "SPICOR Indian English"
    assert voice.language == "en-IN"
    assert voice.sample_rate == 22050
    assert voice.default


def test_provider_lists_truthful_spicor_voice_metadata(runtime: None, tmp_path: Path) -> None:
    config = _config(tmp_path)
    config = PiperConfig(
        model_path=config.model_path,
        config_path=config.config_path,
        voice_id="en_IN-spicor",
        voice_name="SPICOR Indian English",
        language="en-IN",
    )

    voice = PiperProvider(config).list_voices()[0]

    assert (voice.voice_id, voice.name, voice.language) == (
        "en_IN-spicor",
        "SPICOR Indian English",
        "en-IN",
    )
    assert voice.sample_rate == 22050


def test_synthesis_failure_is_mapped_to_speech_error(
    runtime: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    provider = PiperProvider(_config(tmp_path))

    def fail_synthesis(self: FakePiperVoice, text: str, *, syn_config: object) -> None:
        raise RuntimeError("runtime detail")

    monkeypatch.setattr(FakePiperVoice, "synthesize", fail_synthesis)

    with pytest.raises(SpeechUnavailable, match="Piper synthesis failed") as error:
        provider.synthesize("Hello.")
    assert isinstance(error.value.__cause__, RuntimeError)
