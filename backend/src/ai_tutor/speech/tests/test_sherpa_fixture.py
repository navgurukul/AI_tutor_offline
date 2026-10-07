"""No-microphone model smoke test using deterministic silence PCM."""

import os
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import SherpaSttConfig
from ai_tutor.speech.providers.sherpa.recognizer import SherpaSpeechToText


@pytest.mark.model
def test_fixture_silence_produces_final_empty_transcript() -> None:
    """Exercise the actual provider and decoding lifecycle without audio hardware."""
    default_model_dir = Path(__file__).resolve().parents[4] / "models" / "stt" / "indian-english-zipformer-int8"
    config = SherpaSttConfig(
        model_dir=Path(os.environ.get("AITUTOR_STT_FIXTURE_MODEL_DIR", default_model_dir))
    )
    provider = SherpaSpeechToText(config)
    available, hint = provider.health()
    if not available:
        pytest.skip(f"Sherpa model fixture unavailable: {hint}")

    stream = provider.create_stream()
    try:
        silence_frame = memoryview(bytes(320 * 2))
        for _ in range(50):
            stream.accept_audio(silence_frame)
        final = stream.finish()
        assert final.final
        assert final.text == ""
    finally:
        stream.close()
        provider.close()
