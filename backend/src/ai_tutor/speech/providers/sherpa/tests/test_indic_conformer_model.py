"""The real IndicConformer model through the live stream.

The app has no Hindi voice, so its English voice says the question: IndicConformer writes what it
hears in Devanagari, which shows the model, its tokens and the stream working together.
"""

import os
import re
from pathlib import Path

import pytest

from ai_tutor.speech.providers.sherpa.config import IndicConformerSttConfig
from ai_tutor.speech.providers.sherpa.indic_conformer import IndicConformerSpeechToText
from ai_tutor.speech.providers.sherpa.tests.test_canary_model import (
    FRAME_BYTES,
    _spoken,
    _with_room,
)
from ai_tutor.speech.testing import assert_speech_to_text_conforms

DEVANAGARI = re.compile(r"[\u0900-\u097F]")


@pytest.fixture(scope="module")
def provider():
    default_model_dir = (
        Path(__file__).resolve().parents[6] / "models" / "stt" / "indic-conformer-int8"
    )
    config = IndicConformerSttConfig(
        model_dir=Path(os.environ.get("AITUTOR_INDIC_FIXTURE_MODEL_DIR", default_model_dir))
    )
    provider = IndicConformerSpeechToText(config)
    available, hint = provider.health()
    if not available:
        pytest.skip(f"IndicConformer model fixture unavailable: {hint}")
    yield provider
    provider.close()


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
    assert DEVANAGARI.search(final.text)
    assert "गांधी" in final.text


@pytest.mark.model
def test_a_freed_model_hears_again(provider) -> None:
    provider.release()
    assert provider.health() == (True, None)

    stream = provider.create_stream()
    try:
        assert stream.finish().final
    finally:
        stream.close()
