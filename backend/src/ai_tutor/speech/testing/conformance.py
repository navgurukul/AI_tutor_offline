"""Reusable behavioral checks for implementations of the speech ports."""

from ai_tutor.speech import SpeechToText, TranscriptUpdate

_SILENCE_FRAME = memoryview(bytes(320 * 2))  # 20 ms of 16 kHz mono PCM16


def assert_speech_to_text_conforms(provider: SpeechToText) -> None:
    """Assert the provider and one stream satisfy their observable port contracts.

    The caller owns and closes ``provider``. This helper always closes the stream
    it creates.
    """
    assert isinstance(provider.blocking, bool)
    assert isinstance(provider.model_id, str)
    assert isinstance(provider.max_utterance_s, int)
    assert isinstance(provider.cased_output, bool)
    assert callable(provider.close)

    health = provider.health()
    assert isinstance(health, tuple) and len(health) == 2
    ready, hint = health
    assert isinstance(ready, bool)
    assert hint is None or isinstance(hint, str)
    assert ready, hint

    stream = provider.create_stream()
    assert callable(stream.accept_audio)
    assert callable(stream.finish)
    assert callable(stream.close)
    try:
        update = stream.accept_audio(_SILENCE_FRAME)
        assert update is None or isinstance(update, TranscriptUpdate)
        if update is not None:
            assert isinstance(update.text, str)
            assert isinstance(update.final, bool)

        final = stream.finish()
        assert isinstance(final, TranscriptUpdate)
        assert final.final
        assert isinstance(final.text, str)
    finally:
        assert stream.close() is None
