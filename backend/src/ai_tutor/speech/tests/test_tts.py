import pytest

from ai_tutor.speech import AudioClip, SpeechUnavailable, TextChunker, TtsService, Voice
from ai_tutor.speech.tts import normalize_speech_text
from ai_tutor.speech.testing.fakes import FakeTextToSpeech


def test_service_synthesizes_and_returns_monotonic_timing() -> None:
    audio = AudioClip(b"wav data", sample_rate=22050)
    provider = FakeTextToSpeech(audio=audio)

    result = TtsService(provider).synthesize(
        "  Hello   there.  ", voice_id="en-IN-test", speed=1.25
    )

    assert provider.calls == [("Hello there.", "en-IN-test")]
    assert provider.speeds == [1.25]
    assert result.audio is audio
    assert result.started_at <= result.completed_at
    assert result.duration_ms >= 0


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_service_rejects_empty_text(text: str) -> None:
    provider = FakeTextToSpeech()

    with pytest.raises(ValueError, match="must not be empty"):
        TtsService(provider).synthesize(text)
    assert provider.call_count == 0


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("**Photosynthesis** is the process of...", "Photosynthesis is the process of..."),
        ("# Heading\n- First item\n2. Second item", "Heading First item Second item"),
        ("Use `x = 2`:\n```python\nprint(x)\n```", "Use x = 2: print(x)"),
        (
            "It costs $12.50; solve $x + 2 * 3 = 5$.",
            "It costs 12.50 dollars; solve x + 2 * 3 = 5.",
        ),
        ("(Hello, world!) That's ordinary English.", "(Hello, world!) That's ordinary English."),
        ("", ""),
        ("** ~~ ### $", ""),
        ("Read [the guide](https://example.com).", "Read the guide."),
    ],
)
def test_normalize_speech_text(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


def test_service_passes_normalized_text_to_provider() -> None:
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize("**Photosynthesis** is the process.")

    assert provider.calls == [("Photosynthesis is the process.", None)]


def test_service_can_synthesize_repeatedly() -> None:
    provider = FakeTextToSpeech()
    service = TtsService(provider)

    service.synthesize("First.")
    service.synthesize("Second.")

    assert provider.calls == [("First.", None), ("Second.", None)]


def test_service_maps_provider_failure() -> None:
    provider = FakeTextToSpeech(failure=OSError("runtime unavailable"))

    with pytest.raises(SpeechUnavailable, match="synthesis failed") as error:
        TtsService(provider).synthesize("Hello.")

    assert isinstance(error.value.__cause__, OSError)


def test_service_lists_voices() -> None:
    voice = Voice("en-IN-test", "Test", "en-IN", 22050, default=True)
    service = TtsService(FakeTextToSpeech(voices=(voice,)))

    assert service.list_voices() == (voice,)


def test_fake_records_calls_returns_audio_and_simulates_failure() -> None:
    audio = AudioClip(b"fake", sample_rate=22050)
    fake = FakeTextToSpeech(audio=audio)

    assert fake.synthesize("Hello") is audio
    assert fake.call_count == 1
    assert fake.calls == [("Hello", None)]
    assert fake.list_voices()[0].language == "en-IN"

    failed = FakeTextToSpeech(failure=RuntimeError("offline"))
    with pytest.raises(RuntimeError, match="offline"):
        failed.synthesize("Hello")


def test_chunker_waits_for_sentence_then_emits_each_sentence() -> None:
    chunker = TextChunker()

    assert chunker.feed("A wire carrying current makes a magnetic field around it.") == [
        "A wire carrying current makes a magnetic field around it."
    ]
    assert chunker.feed(" A compass needle is a small magnet.") == [
        "A compass needle is a small magnet."
    ]
    assert chunker.feed("How are you today?") == ["How are you today?"]


def test_chunker_accumulates_fragments_without_token_level_chunks() -> None:
    chunker = TextChunker()
    fragments = ["Hello", ", welcome", " to NavGurukul.", " How are you today?"]

    chunks: list[str] = []
    first_available: list[str] = []
    for fragment in fragments:
        new_chunks = chunker.feed(fragment)
        chunks.extend(new_chunks)
        if new_chunks and not first_available:
            first_available.append(fragment)
    chunks.extend(chunker.flush())

    assert chunks == ["Hello, welcome to NavGurukul.", "How are you today?"]
    assert first_available == [" to NavGurukul."]


def test_chunker_handles_punctuation_across_fragments() -> None:
    chunker = TextChunker(min_chunk_chars=5)

    assert chunker.feed("Is this") == []
    assert chunker.feed(" ready") == []
    assert chunker.feed("?") == ["Is this ready?"]
    assert chunker.feed("Yes, it is!") == ["Yes, it is!"]


def test_chunker_accumulates_short_sentences_until_speakable() -> None:
    chunker = TextChunker(min_chunk_chars=12)

    assert chunker.feed("Hi. ") == []
    assert chunker.feed("I am here.") == ["Hi. I am here."]


def test_chunker_flushes_final_fragment_and_preserves_all_text_once() -> None:
    chunker = TextChunker()
    chunks = chunker.consume(["A partial", " answer with   spaces"])

    assert chunks == ["A partial answer with spaces"]
    assert "".join(chunks).replace(" ", "") == "Apartialanswerwithspaces"
    assert chunker.flush() == []


def test_chunker_splits_long_phrases_at_reasonable_boundaries() -> None:
    chunker = TextChunker(min_chunk_chars=10, max_chunk_chars=30)

    chunks = chunker.feed("First phrase is long enough, and this continues after the boundary.")
    chunks.extend(chunker.flush())

    assert chunks[0] == "First phrase is long enough,"
    assert "".join(chunks).replace(" ", "") == (
        "Firstphraseislongenough,andthiscontinuesaftertheboundary."
    )
