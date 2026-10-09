from ai_tutor.speech.protocol import transcript_event, validate_pcm_frame, validate_start


def test_start_message_requires_supported_format_and_language() -> None:
    assert validate_start({"type": "start", "sample_rate": 16000, "language": "en-IN"}) is None
    assert validate_start({"type": "start", "sample_rate": 44100}) == (
        "STT_BAD_START",
        "Expected start with sample_rate 16000.",
    )
    assert validate_start({"type": "start", "sample_rate": 16000, "language": []}) == (
        "STT_LANGUAGE_UNAVAILABLE",
        "Only Indian English is enabled in this release.",
    )


def test_pcm_frame_must_be_nonempty_even_sized_and_bounded() -> None:
    assert validate_pcm_frame(bytes(320 * 2)) is None
    assert validate_pcm_frame(bytes(1600 * 2)) is None
    assert validate_pcm_frame(bytes(320 * 2 - 2))
    assert validate_pcm_frame(bytes(1600 * 2 + 2))
    assert validate_pcm_frame(b"")
    assert validate_pcm_frame(b"\x00")
    assert validate_pcm_frame(bytes(64 * 1024 + 2))


def test_transcript_events_have_stable_partial_and_final_shapes() -> None:
    assert transcript_event(text="hello", final=False) == {"type": "partial", "text": "hello"}
    assert transcript_event(
        text="hello there", final=True, reason="stop", duration_ms=87, decode_ms=14
    ) == {
        "type": "final",
        "text": "hello there",
        "reason": "stop",
        "duration_ms": 87,
        "decode_ms": 14,
    }
