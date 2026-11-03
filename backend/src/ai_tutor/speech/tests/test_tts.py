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


@pytest.mark.parametrize("text", ["", "   ", "\n\t", "✨🌬️🇮🇳👩🏽‍🔬"])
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


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"$$B = \frac{\mu_0 I}{2r}$$", "B equals mu naught I divided by two r"),
        (r"The field is $B=2r$.", "The field is B equals two r."),
        (r"\(\theta + \alpha = \beta\)", "theta plus alpha equals beta"),
        (r"\[\pi \geq \sigma\]", "pi greater than or equal to sigma"),
        (r"$x_1 + a_{ij}$", "x subscript one plus a subscript i j"),
        (r"$x^2 + y^3 + z^n$", "x squared plus y cubed plus z to the power of n"),
        (r"a^2", "a squared"),
        (r"a^2 + b^2 = c^2", "a squared plus b squared equals c squared"),
        (r"10^2 + 10^2 = 200", "ten squared plus ten squared equals two hundred"),
        ("a² + b² = c²", "a squared plus b squared equals c squared"),
        ("10² + 10² = 200", "ten squared plus ten squared equals two hundred"),
        ("a2", "a2"),
        (r"$\frac{1}{2}$", "one half"),
        (r"$\frac{a}{\frac{b}{c}}$", "a divided by b divided by c"),
        (r"$\sqrt{x} + \sqrt[3]{y}$", "square root of x plus third root of y"),
        (r"$F=ma$ and $$E=mc^2$$", "F equals m a and E equals m c squared"),
        (
            r"The force is $F=ma$, so motion changes.",
            "The force is F equals m a, so motion changes.",
        ),
        (r"$x \leq 3$ and $y \neq 0$", "x less than or equal to three and y not equal to zero"),
        (r"$u \times v \approx 0$", "u times v approximately equals zero"),
        (r"$\unknown{x}$", r"\unknown{x}"),
        ("Ordinary text, 12 cm.", "Ordinary text, 12 cm."),
    ],
)
def test_normalize_latex_for_speech(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


def test_service_keeps_original_latex_response_and_passes_speech_copy_to_provider() -> None:
    source = r"The magnetic field is $$B = \frac{\mu_0 I}{2r}$$."
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert source == r"The magnetic field is $$B = \frac{\mu_0 I}{2r}$$."
    assert provider.calls == [
        ("The magnetic field is B equals mu naught I divided by two r.", None)
    ]


def test_service_normalizes_superscripts_only_for_synthesis() -> None:
    source = "The tutor shows a² + b² = c² and 10² + 10² = 200, while a2 is plain text."
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert source == "The tutor shows a² + b² = c² and 10² + 10² = 200, while a2 is plain text."
    assert provider.calls == [
        (
            "The tutor shows a squared plus b squared equals c squared and ten squared plus "
            "ten squared equals two hundred, while a2 is plain text.",
            None,
        )
    ]


def test_normalizer_removes_unicode_emoji_sequences_without_joining_text() -> None:
    source = "Air🌬️ pressure 👩🏽‍🔬, India 🇮🇳 and key 2️⃣."

    assert normalize_speech_text(source) == "Air pressure, India and key."


def test_normalizer_removes_emojis_at_end_between_sentences_and_in_runs() -> None:
    assert normalize_speech_text("A sentence ends here. 🌬️") == "A sentence ends here."
    assert normalize_speech_text("First✨ second. 🌍🌬️ Third!") == "First second. Third!"
    assert normalize_speech_text("wind🌬️, pressure") == "wind, pressure"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Hello 😊", "Hello"),
        ("😊Hello", "Hello"),
        ("Hello😊there", "Hello there"),
        ("Hello 😊, everyone!", "Hello, everyone!"),
        ("Great! 😊", "Great!"),
        ("😊😊 Hello", "Hello"),
        ("Hello 👨‍👩‍👧‍👦 there", "Hello there"),
        ("Good job 👍🏽!", "Good job!"),
        ("🇮🇳 India", "India"),
        ("👩🏽‍🔬 scientist", "scientist"),
    ],
)
def test_normalizer_removes_emoji_positions_and_unicode_sequences(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


def test_normalizer_preserves_math_currency_and_text_presentation_marks() -> None:
    source = "© 2025 Example™; x ≤ 3, 2 × 4 = 8; cost is $12.50 or ₹5."

    assert normalize_speech_text(source) == (
        "© 2025 Example™; x ≤ 3, 2 × 4 = 8; cost is 12.50 dollars or ₹5."
    )
    assert normalize_speech_text("© ® ™ ©️ ®️ ™️") == "© ® ™"


def test_service_keeps_original_emoji_response_and_filters_only_provider_input() -> None:
    source = "Hello 😊, everyone! 👋"
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert source == "Hello 😊, everyone! 👋"
    assert provider.calls == [("Hello, everyone!", None)]


def test_normalizer_keeps_physics_question_after_emojis() -> None:
    source = (
        "Physics is the study of how the universe works, especially how things move and change. "
        "It helps us understand everything from why the sky is blue to how our bodies grow. "
        "Think of it as a big toolbox that scientists use to explore nature's hidden rules! "
        "🌍✨ Would you like to try a simple activity or quiz yourself on this topic?"
    )

    cleaned = normalize_speech_text(source)

    assert cleaned.endswith("Would you like to try a simple activity or quiz yourself on this topic?")
    assert "🌍" not in cleaned and "✨" not in cleaned
    assert "🌍✨" in source

    provider = FakeTextToSpeech()
    TtsService(provider).synthesize(source)
    assert source.endswith("🌍✨ Would you like to try a simple activity or quiz yourself on this topic?")
    assert "🌍✨" not in provider.calls[0][0]


def test_normalizer_keeps_wind_example_without_emoji_names() -> None:
    source = (
        "That sounds like a great question! Since you're asking for a clearer explanation, "
        "let's think about it simply. Imagine the air moving around us; when there is a big "
        "difference in pressure between two spots, the faster-moving air pushes against "
        "anything nearby, just like wind blowing off a roof. It helps to visualize how this "
        "invisible force can cause things to move! 🌬️✨ What part of that picture feels "
        "confusing for you?"
    )

    cleaned = normalize_speech_text(source)

    assert cleaned.endswith("What part of that picture feels confusing for you?")
    assert "wind sparkles" not in cleaned and "🌬️" not in cleaned and "✨" not in cleaned


def test_normalizer_preserves_markdown_paragraphs_numbers_units_and_technical_text() -> None:
    source = (
        "## Evaporation\n\nRiya measured **5 mL** of water at 27 °C.\n\n"
        "Use `v = d / t`; a DNA molecule contains instructions."
    )

    assert normalize_speech_text(source) == (
        "Evaporation Riya measured 5 mL of water at 27 °C. "
        "Use v = d / t; a DNA molecule contains instructions."
    )


def test_normalizer_leaves_plain_text_unchanged() -> None:
    source = "Aarav measured 12 cm. What changes if the length doubles?"

    assert normalize_speech_text(source) == source
    assert normalize_speech_text("Punctuation stays spaced , as provided.") == (
        "Punctuation stays spaced , as provided."
    )


def test_physics_response_reaches_synthesis_chunks_for_spicor() -> None:
    voice_id = "en_IN-spicor"
    source = (
        "Physics is the study of how the universe works, especially how things move and change. "
        "It helps us understand everything from why the sky is blue to how our bodies grow. "
        "Think of it as a big toolbox that scientists use to explore nature's hidden rules! "
        "🌍✨ Would you like to try a simple activity or quiz yourself on this topic?"
    )
    normalized = normalize_speech_text(source)
    chunker = TextChunker()
    chunks = chunker.consume([normalized])
    provider = FakeTextToSpeech()
    service = TtsService(provider)

    for chunk in chunks:
        service.synthesize(chunk, voice_id=voice_id)

    delivered = " ".join(text for text, _ in provider.calls)
    assert delivered.endswith("Would you like to try a simple activity or quiz yourself on this topic?")
    assert "🌍" not in delivered and "✨" not in delivered
    assert all(selected == voice_id for _, selected in provider.calls)
    assert len(provider.calls) == len(chunks) > 1


def test_wind_response_after_emoji_reaches_synthesis_without_emoji_names() -> None:
    source = (
        "That sounds like a great question! Since you're asking for a clearer explanation, "
        "let's think about it simply. Imagine the air moving around us; when there is a big "
        "difference in pressure between two spots, the faster-moving air pushes against "
        "anything nearby, just like wind blowing off a roof. It helps to visualize how this "
        "invisible force can cause things to move! 🌬️✨ What part of that picture feels "
        "confusing for you?"
    )
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert provider.calls[0][0].endswith("What part of that picture feels confusing for you?")
    assert "🌬️" not in provider.calls[0][0] and "wind sparkles" not in provider.calls[0][0]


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
