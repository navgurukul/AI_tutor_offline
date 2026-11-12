import json
import logging
import sys
import wave
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.speech import AudioClip, TtsService
from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider
from ai_tutor.speech.testing.fakes import FakeTextToSpeech


def test_tts_api_returns_wav_headers_and_private_structured_success_log(caplog: Any) -> None:
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 11025, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = client.post(
            "/api/v1/speech/tts",
            json={"text": "Hello there.", "voice_id": "en-IN-test", "speed": 1.25},
            headers={"X-Turn-Id": "turn-123", "X-Chunk-Id": "1"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-audio-duration-ms"] == "500"
    assert int(response.headers["x-synthesis-ms"]) >= 0
    with wave.open(BytesIO(response.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() == 11025
    assert provider.calls == [("Hello there.", "en-IN-test")]
    record = next(
        record
        for record in caplog.records
        if record.name == "uvicorn.error" and '"event":"tts_synthesis"' in record.getMessage()
    )
    payload = json.loads(record.getMessage())
    assert payload == {
        "audio_duration_ms": 500.0,
        "chunk_id": "1",
        "event": "tts_synthesis",
        "outcome": "success",
        "synthesis_ms": payload["synthesis_ms"],
        "text_chars": len("Hello there."),
        "turn_id": "turn-123",
    }
    assert payload["synthesis_ms"] >= 0
    assert "Hello there." not in record.getMessage()


def test_tts_api_removes_emoji_and_preserves_following_question() -> None:
    source = (
        "Physics is the study of how the universe works, especially how things move and change. "
        "It helps us understand everything from why the sky is blue to how our bodies grow. "
        "Think of it as a big toolbox that scientists use to explore nature's hidden rules! "
        "🌍✨ Would you like to try a simple activity or quiz yourself on this topic?"
    )
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 20, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post("/api/v1/speech/tts", json={"text": source})

    assert response.status_code == 200
    spoken = provider.calls[0][0]
    assert spoken.endswith("Would you like to try a simple activity or quiz yourself on this topic?")
    assert "🌍" not in spoken and "✨" not in spoken
    assert " earth " not in f" {spoken.lower()} " and "sparkles" not in spoken.lower()


def test_tts_api_logs_failure_without_request_text(caplog: Any) -> None:
    private_text = "Keep this tutor sentence private."
    provider = FakeTextToSpeech(failure=RuntimeError("provider unavailable"))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    with caplog.at_level(logging.ERROR, logger="uvicorn.error"):
        response = client.post(
            "/api/v1/speech/tts",
            json={"text": private_text},
            headers={"X-Turn-Id": "turn-456", "X-Chunk-Id": "2"},
        )

    assert response.status_code == 503
    record = next(
        record
        for record in caplog.records
        if record.name == "uvicorn.error" and '"event":"tts_synthesis"' in record.getMessage()
    )
    payload = json.loads(record.getMessage())
    assert payload["event"] == "tts_synthesis"
    assert payload["turn_id"] == "turn-456"
    assert payload["chunk_id"] == "2"
    assert payload["outcome"] == "error"
    assert payload["error_type"] == "SpeechUnavailable"
    assert payload["error_message"] == (
        "TTS synthesis request failed; exception details are omitted to protect text privacy"
    )
    assert payload["cause_type"] == "RuntimeError"
    assert payload["text_chars"] == len(private_text)
    assert private_text not in record.getMessage()


def test_voice_api_uses_speech_service() -> None:
    client = TestClient(create_app(tts_service=TtsService(FakeTextToSpeech())))

    response = client.get("/api/v1/speech/voices")

    assert response.status_code == 200
    assert response.json() == {
        "voices": [
            {
                "voice_id": "en-IN-test",
                "name": "Test voice",
                "language": "en-IN",
                "sample_rate": 22050,
                "default": True,
            }
        ]
    }


def test_speech_unavailable_does_not_prevent_api_startup() -> None:
    client = TestClient(create_app())

    response = client.post("/api/v1/speech/tts", json={"text": "Hello there."})

    assert response.status_code == 503
    assert response.json()["code"] == "TTS_UNAVAILABLE"


def test_api_integrates_service_with_piper_provider_and_mock_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class MockPiperVoice:
        config = SimpleNamespace(sample_rate=22050)

        @classmethod
        def load(cls, *, model_path: Path, config_path: Path) -> "MockPiperVoice":
            assert model_path == tmp_path / "model.onnx"
            assert config_path == tmp_path / "model.json"
            return cls()

        def synthesize(self, text: str, *, syn_config: object) -> list[SimpleNamespace]:
            assert text == "A provider integration sentence."
            return [
                SimpleNamespace(
                    sample_rate=22050,
                    sample_width=2,
                    sample_channels=1,
                    audio_int16_bytes=b"\x00\x00" * 2205,
                )
            ]

    fake_piper = ModuleType("piper")
    fake_piper.PiperVoice = MockPiperVoice  # type: ignore[attr-defined]

    def synthesis_config(**kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(**kwargs)

    fake_piper.SynthesisConfig = synthesis_config  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "piper", fake_piper)
    model_path = tmp_path / "model.onnx"
    config_path = tmp_path / "model.json"
    model_path.touch()
    config_path.write_text("{}", encoding="utf-8")
    provider = PiperProvider(PiperConfig(model_path=model_path, config_path=config_path))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post("/api/v1/speech/tts", json={"text": "A provider integration sentence."})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    with wave.open(BytesIO(response.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() == 2205
