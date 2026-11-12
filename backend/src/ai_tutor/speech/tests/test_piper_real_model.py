"""Opt-in SPICOR integration check; never downloads model files."""

import hashlib
import io
import os
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_tutor.api.main import create_app
from ai_tutor.composition.speech import create_tts_service


@pytest.mark.skipif(
    os.environ.get("AI_TUTOR_RUN_PIPER_INTEGRATION") != "1",
    reason="set AI_TUTOR_RUN_PIPER_INTEGRATION=1 to run the real-model integration check",
)
def test_real_spicor_voice_runs_through_tutor_tts_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend_dir = Path(__file__).resolve().parents[4]
    model_path = backend_dir / "models" / "tts-spicor" / "model.onnx"
    config_path = backend_dir / "models" / "tts-spicor" / "model.onnx.json"
    if not model_path.is_file() or not config_path.is_file():
        pytest.skip("local SPICOR ONNX/config pair is unavailable; no download is attempted")

    with model_path.open("rb") as model_file:
        digest = hashlib.file_digest(model_file, "sha256").hexdigest()
    assert digest == "e19debae94b70ecc9d22603820373c4dc9bfceb4de8675e1138d2072fca11494"
    with config_path.open("rb") as config_file:
        config_digest = hashlib.file_digest(config_file, "sha256").hexdigest()
    assert config_digest == "108c16883ad72e74f8c1894dd75b045fc955d4c3b338e4a501737cf6c85ce99e"

    monkeypatch.delenv("AI_TUTOR_TTS_MODEL_DIR", raising=False)
    load_started = time.monotonic()
    service = create_tts_service()
    load_ms = (time.monotonic() - load_started) * 1000
    client = TestClient(create_app(tts_service=service))
    listed = client.get("/api/v1/speech/voices").json()["voices"][0]
    assert listed == {
        "voice_id": "en_IN-spicor",
        "name": "SPICOR Indian English",
        "language": "en-IN",
        "sample_rate": 22050,
        "default": True,
    }
    lesson = (
        "## Photosynthesis\n\n"
        "Ananya measured 5 millilitres of water. The plant uses sunlight to convert "
        "carbon dioxide into glucose and oxygen.\n\n"
        "DNA carries instructions inside living cells. NASA is an abbreviation; "
        "a CPU processes instructions, and 1 GB is about 1,000 MB."
    )
    response = client.post("/api/v1/speech/tts", json={"text": lesson})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(response.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() > 0
        assert audio.getnchannels() == 1

    physics = (
        "Physics is the study of how the universe works, especially how things move and change. "
        "It helps us understand everything from why the sky is blue to how our bodies grow. "
        "Think of it as a big toolbox that scientists use to explore nature's hidden rules! "
        "Would you like to try a simple activity or quiz yourself on this topic?"
    )
    physics_audio = client.post("/api/v1/speech/tts", json={"text": physics})
    assert physics_audio.status_code == 200
    with wave.open(io.BytesIO(physics_audio.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() > 0

    formula = "The formula is F_c = m * omega^2 * r."
    formula_audio = client.post("/api/v1/speech/tts", json={"text": formula})
    assert formula_audio.status_code == 200
    with wave.open(io.BytesIO(formula_audio.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() > 0

    normalization_examples = (
        "Pages 10-12. Class 2023-24. 15 - 8. 1500. "
        "On 15/08/1947. Phone: 98765 43210. "
        "Photosynthesis makes glucose. The variable is called rate_constant. "
        r"Line one\\ line two. The expression is x_i + \alpha."
    )
    normalization_audio = client.post(
        "/api/v1/speech/tts", json={"text": normalization_examples}
    )
    assert normalization_audio.status_code == 200
    assert normalization_audio.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(normalization_audio.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() > 0
        assert audio.getnchannels() == 1

    # A second request exercises reuse of the already-loaded Piper voice.
    second = client.post(
        "/api/v1/speech/tts",
        json={"text": "Aarav divided 840 by 12. The answer is 70."},
    )
    assert second.status_code == 200
    with wave.open(io.BytesIO(second.content), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() > 0
    print(f"SPICOR composition load and voice listing: {load_ms:.1f} ms")
