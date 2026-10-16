"""The real Canary model through the live stream: silence, and a spoken question with live text."""

import os
from pathlib import Path

import numpy as np
import pytest

from ai_tutor.speech.providers.piper import PiperConfig
from ai_tutor.speech.providers.sherpa.canary import CanarySpeechToText
from ai_tutor.speech.providers.sherpa.config import CanarySttConfig
from ai_tutor.speech.testing import assert_speech_to_text_conforms

RATE = 16000
FRAME_BYTES = 320 * 2


@pytest.fixture(scope="module")
def provider():
    default_model_dir = (
        Path(__file__).resolve().parents[6] / "models" / "stt" / "canary-180m-flash-int8"
    )
    config = CanarySttConfig(
        model_dir=Path(os.environ.get("AITUTOR_CANARY_FIXTURE_MODEL_DIR", default_model_dir))
    )
    provider = CanarySpeechToText(config)
    available, hint = provider.health()
    if not available:
        pytest.skip(f"Canary model fixture unavailable: {hint}")
    yield provider
    provider.close()


def _spoken(text: str) -> np.ndarray:
    """The app's own Indian English voice saying `text`, at 16 kHz, the same on every run."""
    config = PiperConfig.from_environment()
    if not config.model_path.is_file() or not config.config_path.is_file():
        pytest.skip("Piper voice unavailable; run `python -m ai_tutor.tools.fetch_tts_model`")
    piper = pytest.importorskip("piper")
    voice = piper.PiperVoice.load(model_path=config.model_path, config_path=config.config_path)
    still = piper.SynthesisConfig(noise_scale=0.0, noise_w_scale=0.0)
    chunks = list(voice.synthesize(text, syn_config=still))
    audio = np.concatenate(
        [np.frombuffer(chunk.audio_int16_bytes, dtype="<i2") for chunk in chunks]
    ).astype(np.float32) / 32768.0
    source_rate = chunks[0].sample_rate
    times = np.arange(int(len(audio) * RATE / source_rate)) / RATE
    return np.interp(times, np.arange(len(audio)) / source_rate, audio).astype(np.float32)


def _with_room(speech: np.ndarray) -> bytes:
    """A second of room noise, the speech over it, two more seconds: PCM16 as the browser sends."""
    noise = np.random.default_rng(7).normal(0, 0.003, len(speech) + 3 * RATE).astype(np.float32)
    noise[RATE : RATE + len(speech)] += speech
    return (np.clip(noise, -1, 1) * 32767).astype("<i2").tobytes()


@pytest.mark.model
def test_silence_gives_an_empty_final_without_decoding(provider) -> None:
    stream = provider.create_stream()
    try:
        silence_frame = memoryview(bytes(FRAME_BYTES))
        for _ in range(50):
            stream.accept_audio(silence_frame)
        final = stream.finish()
        assert final.final
        assert final.text == ""
        assert final.decoder_updates == 0
        assert_speech_to_text_conforms(provider)
    finally:
        stream.close()


@pytest.mark.model
def test_a_spoken_question_shows_live_text_then_ends_on_silence(provider) -> None:
    pcm = _with_room(_spoken("Why did Gandhiji start the Non-Cooperation Movement?"))
    stream = provider.create_stream()
    live: list[str] = []
    final = None
    try:
        for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            update = stream.accept_audio(memoryview(pcm[offset : offset + FRAME_BYTES]))
            if update is not None and update.final:
                final = update
                break
            if update is not None and update.text:
                live.append(update.text)
    finally:
        stream.close()

    assert final is not None, "the dictation should end on the silence after the question"
    assert final.reason == "silence"
    assert len(live) >= 2, "words should appear while the question is being said"
    assert "gandhiji" in final.text.lower()
    assert final.text[0].isupper() and final.text.endswith("?")
