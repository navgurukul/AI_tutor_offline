import hashlib
import json
import logging
import sys
import urllib.parse
import wave
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.speech import AudioClip, TextChunker, TtsService
from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider
from ai_tutor.speech.testing.fakes import FakeTextToSpeech
from ai_tutor.speech.tts import normalize_speech_segments


NEWTON_RESPONSE = (
    "Newton's First Law, also known as the Law of Inertia, tells us that an object will keep "
    "doing exactly what it is already doing—staying still or moving at a steady speed—unless "
    "something pushes or pulls on it.\n\n"
    "The formula for this law is written as:\n\n"
    "If no net force acts on an object, its velocity remains constant.\n\n"
    "- Formula: `Fnet=0→v=constant`\n"
    "- Everyday Example: A hockey puck sliding on ice will glide forever in a straight line "
    "until it hits the wall or another puck. That's because there is very little friction to "
    "stop it!\n"
    "Practice Question: If you throw a ball straight up into the air, what happens to its "
    "speed as it goes higher and higher?\n\n"
    "This means that if all the forces acting on an object cancel each other out "
    "(their sum is zero)&#xA0;then its velocity will not change."
)


def test_tts_api_returns_wav_headers_and_private_structured_success_log(caplog: Any) -> None:
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 11025, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = client.post(
            "/api/v1/speech/tts",
            json={"text": "Hello there.", "voice_id": "en-IN-test", "speed": 1.25},
            headers={
                "X-Turn-Id": "turn-123",
                "X-Chunk-Id": "1",
                "X-Request-Id": "request-123",
            },
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-audio-duration-ms"] == "500"
    assert int(response.headers["x-synthesis-ms"]) >= 0
    assert response.headers["x-request-id"] == "request-123"
    assert response.headers["x-audio-sha256"] == hashlib.sha256(response.content).hexdigest()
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


def test_tts_api_synthesizes_audio_after_unsupported_command_and_bare_latex_command() -> None:
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 20, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post(
        "/api/v1/speech/tts",
        json={"text": r"The formula is $\unknown{x} + \alpha$. Continue speaking."},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")
    assert provider.calls == [("The formula is x + alpha. Continue speaking.", None)]


def test_tts_api_returns_silent_audio_for_emoji_only_chunk_eight() -> None:
    provider = FakeTextToSpeech()
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post(
        "/api/v1/speech/tts",
        json={"text": "🎯"},
        headers={"X-Turn-Id": "greek-math", "X-Chunk-Id": "8"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-audio-duration-ms"] == "10"
    with wave.open(BytesIO(response.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() == 220
        assert audio.readframes(audio.getnframes()) == b"\x00\x00" * 220
    assert provider.call_count == 0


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


def test_newton_response_chunks_reach_synthesis_and_return_playable_audio() -> None:
    provider = FakeTextToSpeech(
        audio=AudioClip(data=b"\x00\x00" * 2205, sample_rate=22050)
    )
    client = TestClient(create_app(tts_service=TtsService(provider)))
    chunks = TextChunker().consume([NEWTON_RESPONSE])
    responses = [
        client.post(
            "/api/v1/speech/tts",
            json={"text": chunk, "speed": 0.85},
            headers={"X-Turn-Id": "newton", "X-Chunk-Id": str(index)},
        )
        for index, chunk in enumerate(chunks, 1)
    ]

    assert len(chunks) > 1
    assert all(response.status_code == 200 for response in responses)
    assert all(response.headers["content-type"] == "audio/wav" for response in responses)
    assert len(provider.calls) == len(chunks)
    spoken = " ".join(call[0] for call in provider.calls)
    assert "Formula: F net equals zero leads to v equals constant" in spoken
    assert "Everyday Example: A hockey puck sliding on ice" in spoken
    assert "Practice Question: If you throw a ball straight up" in spoken
    assert "This means that if all the forces acting on an object" in spoken
    assert "&#xA0;" not in spoken
    assert "`" not in spoken and "- Formula" not in spoken and "- Everyday" not in spoken
    for response in responses:
        with wave.open(BytesIO(response.content), "rb") as audio:
            assert audio.getnframes() > 0
            assert audio.getframerate() == 22050


def test_runner_response_chunks_segments_and_provider_input_stay_currency_free() -> None:
    source = "A runner covers 100 meters in 10 seconds. Calculate the average speed."
    provider = FakeTextToSpeech(
        audio=AudioClip(data=b"\x00\x00" * 2205, sample_rate=22050)
    )
    client = TestClient(create_app(tts_service=TtsService(provider)))
    chunks = TextChunker().consume([source])
    responses = [
        client.post(
            "/api/v1/speech/tts",
            json={"text": chunk},
            headers={"X-Turn-Id": "runner", "X-Chunk-Id": str(index)},
        )
        for index, chunk in enumerate(chunks, 1)
    ]

    expected = [
        "A runner covers one hundred meters in ten seconds.",
        "Calculate the average speed.",
    ]
    assert chunks == [
        "A runner covers 100 meters in 10 seconds.",
        "Calculate the average speed.",
    ]
    assert all(response.status_code == 200 for response in responses)
    assert [text for text, _voice_id in provider.calls] == expected
    segment_headers = [
        json.loads(urllib.parse.unquote(response.headers["X-Speech-Segments"]))
        for response in responses
    ]
    assert [segments[0]["spoken"] for segments in segment_headers] == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("5 × 4 = 20", "five times four equals twenty"),
        ("4 × 5 = 20", "four times five equals twenty"),
        (r"5 \times 4 = 20", "five times four equals twenty"),
        ("5 * 4 = 20", "five times four equals twenty"),
        ("20 ÷ 4 = 5", "twenty divided by four equals five"),
        (r"\frac{1}{2}", "one half"),
        ("$100", "one hundred dollars"),
    ],
)
def test_tts_audio_input_and_segment_metadata_match_for_math_and_currency(
    source: str, expected: str
) -> None:
    """Capture the per-request input to synthesis and metadata independently."""
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 20, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post(
        "/api/v1/speech/tts",
        json={"text": source},
        headers={
            "X-Request-Id": "math-request",
            "X-Turn-Id": "math-diagnostic",
            "X-Chunk-Id": "7",
        },
    )

    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == "math-request"
    assert provider.calls == [(expected, None)]
    segments = json.loads(urllib.parse.unquote(response.headers["X-Speech-Segments"]))
    assert [segment["spoken"] for segment in segments] == [expected]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("New Price $40 New Price!$N$", "New Price forty dollars New Price!N"),
        ("New Price $40 New Price—$N$", "New Price forty dollars New Price—N"),
        ("New Price $40 New Price:$N$", "New Price forty dollars New Price:N"),
        ("$20 ($5 less than before)", "twenty dollars (five dollars less than before)"),
        (
            "Original Price ($P$): $40; New Price ($N$): $50",
            "Original Price (P): forty dollars; New Price (N): fifty dollars",
        ),
        ("$x^2$+$y$", "x squared plus y"),
        ("$5+$10", "five dollars plus ten dollars"),
        (
            "The formula $x^2$ explains the result and $y$ follows.",
            "The formula x squared explains the result and y follows.",
        ),
    ],
)
def test_issue_122_tts_endpoint_audio_and_segments_match(
    source: str, expected: str
) -> None:
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 20, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post("/api/v1/speech/tts", json={"text": source})

    assert response.status_code == 200
    assert provider.calls == [(expected, None)]
    segments = json.loads(urllib.parse.unquote(response.headers["X-Speech-Segments"]))
    assert segments == normalize_speech_segments(source)


def test_issue_133_bold_markdown_tts_endpoint_segments_match_audio() -> None:
    source = (
        "*   **Original Price ($P$):** $40\n"
        "*   **New Price ($N$):** $50"
    )
    expected = (
        "Original Price (P): forty dollars "
        "New Price (N): fifty dollars"
    )
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 20, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post("/api/v1/speech/tts", json={"text": source})

    assert response.status_code == 200
    assert provider.calls == [(expected, None)]
    segments = json.loads(urllib.parse.unquote(response.headers["X-Speech-Segments"]))
    assert segments == normalize_speech_segments(source)
    assert [segment["kind"] for segment in segments] == [
        "text", "formula", "text", "text", "text", "formula", "text", "text",
    ]


def test_fenced_math_tts_api_passes_formula_to_provider_and_metadata() -> None:
    source = (
        "The formula that describes this law is:\n\n"
        "```math\n∑F=0 ⟹ v=constant\n```\n\n"
        "Following explanation is spoken."
    )
    expected = (
        "The formula that describes this law is: The sum of all forces equals zero "
        "therefore velocity remains constant. Following explanation is spoken."
    )
    provider = FakeTextToSpeech(audio=AudioClip(data=b"\x00\x00" * 32, sample_rate=22050))
    client = TestClient(create_app(tts_service=TtsService(provider)))

    response = client.post(
        "/api/v1/speech/tts",
        json={"text": source},
        headers={"X-Request-Id": "fenced-math", "X-Turn-Id": "turn-math", "X-Chunk-Id": "3"},
    )

    assert response.status_code == 200
    assert provider.calls == [(expected, None)]
    segments = json.loads(urllib.parse.unquote(response.headers["X-Speech-Segments"]))
    formula = next(segment for segment in segments if segment["kind"] == "formula")
    assert formula == {
        "kind": "formula",
        "visible": "```math\n∑F=0 ⟹ v=constant\n```",
        "spoken": "The sum of all forces equals zero therefore velocity remains constant",
    }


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
