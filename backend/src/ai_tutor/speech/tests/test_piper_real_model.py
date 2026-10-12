"""Opt-in benchmark for a locally provisioned voice; never downloads model files."""

import os
import time

import pytest

from ai_tutor.speech.providers.piper import PiperConfig, PiperProvider


@pytest.mark.skipif(
    os.environ.get("AI_TUTOR_RUN_PIPER_INTEGRATION") != "1",
    reason="set AI_TUTOR_RUN_PIPER_INTEGRATION=1 to run the real-model benchmark",
)
def test_real_indian_english_voice_benchmark() -> None:
    config = PiperConfig.from_environment()
    if not config.model_path.is_file() or not config.config_path.is_file():
        pytest.skip("local model.onnx/model.json are unavailable; no download is attempted")

    load_started = time.monotonic()
    provider = PiperProvider(config)
    load_ms = (time.monotonic() - load_started) * 1000
    assert provider.initialization_ms >= 0

    examples = {
        "short": "Hello, welcome to the AI Tutor.",
        "natural": "Good morning. How are you doing today?",
        "lesson": "Your lesson is ready. Let's start.",
        "student": "The student completed the assignment successfully.",
        "paragraph": (
            "A compass needle is a small magnet. When current flows through a nearby wire, "
            "the magnetic field can make the needle turn."
        ),
    }

    print(f"Piper load: {load_ms:.1f} ms (provider init {provider.initialization_ms:.1f} ms)")
    print("case,pass,synthesis_ms,audio_ms,audio_per_synthesis,ttfa_ms")
    for name, text in examples.items():
        for pass_number in range(1, 4):
            started = time.monotonic()
            clip = provider.synthesize(text)
            synthesis_ms = (time.monotonic() - started) * 1000
            audio_ms = (
                len(clip.data)
                * 1000
                / (clip.sample_rate * clip.channels * clip.sample_width_bytes)
            )
            ratio = audio_ms / synthesis_ms if synthesis_ms else float("inf")
            assert clip.data
            assert clip.sample_rate == 22050
            assert audio_ms > 0
            print(
                f"{name},{pass_number},{synthesis_ms:.1f},{audio_ms:.1f},"
                f"{ratio:.3f},{provider.last_first_audio_ms}"
            )
