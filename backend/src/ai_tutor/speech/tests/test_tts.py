import pytest

from ai_tutor.speech import AudioClip, SpeechUnavailable, TextChunker, TtsService, Voice
from ai_tutor.speech.tts import normalize_speech_segments, normalize_speech_text


def test_normalize_speech_segments_preserves_formula_and_prose_order() -> None:
    segments = normalize_speech_segments(
        "The formula is $F_c = \\frac{mv^2}{r}$ and then the explanation."
    )
    assert [segment["kind"] for segment in segments] == ["text", "formula", "text"]
    assert segments[1]["spoken"] == "F subscript c equals m v squared divided by r"
    assert segments[2]["spoken"] == "and then the explanation."


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("6×6=36", "six times six equals thirty-six"),
        ("6 * 6 = 36", "six times six equals thirty-six"),
        ("72/3=24", "seventy-two divided by three equals twenty-four"),
        ("v²", "v squared"),
        ("F_c", "f subscript c"),
        ("mω²r", "m omega squared r"),
        (r"\frac{mv²}{r}", "m v squared divided by r"),
        ("4πε₀", "four pi epsilon naught"),
    ],
)
def test_required_symbol_pronunciation(source: str, expected: str) -> None:
    assert normalize_speech_text(source).lower() == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("6×6=36", "six times six equals thirty-six"),
        (r"$6\times6=36$", "six times six equals thirty-six"),
        (r"\(6\times6=36\)", "six times six equals thirty-six"),
        (r"\[F_c=\frac{mv^2}{r}\]", "F subscript c equals m v squared divided by r"),
        (r"\epsilon_0", "epsilon naught"),
        (r"\mu_0", "mu naught"),
        (r"\Phi_E", "Phi subscript E"),
        ("C_{eff}", "C subscript eff"),
        (r"8.85\times10^{-12}", "eight point eight five times ten to the power of minus twelve"),
        (r"2\times(2)^2\times3=24", "two times ( two ) squared times three equals twenty-four"),
    ],
)
def test_common_math_speech(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Photosynthesis makes glucose. The variable is called rate_constant",
         "Photosynthesis makes glucose. The variable is called rate_constant"),
        (r"Line one\\ line two", "Line one line two"),
        ("The variable x_i satisfies x_i + 1 = 2.",
         "The variable x subscript i satisfies x subscript i plus one equals two."),
        (r"The value of x_i is \frac{1}{2}.",
         "The value of x subscript i is one half ."),
        (r"\alpha + \frac{1}{2} = \beta", "alpha plus one half equals beta"),
        ("a² + b³ = c⁴", "a squared plus b cubed equals c to the power of four"),
    ],
)
def test_math_spans_do_not_consume_surrounding_prose(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("08", "eight"),
        ("05", "five"),
        ("0005", "five"),
        ("08 + 5 = 13", "eight plus five equals thirteen"),
        (r"$\frac{08}$", "eight"),
        ("15/08/1947", "fifteenth of August, nineteen forty-seven"),
        ("08/05/1947", "eighth of May, nineteen forty-seven"),
        ("15-08-1947", "fifteenth of August, nineteen forty-seven"),
    ],
)
def test_leading_zero_numbers_dates_and_malformed_math(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("2020-2025", "twenty twenty to twenty twenty-five"),
        ("2025 - 2020", "two thousand twenty-five minus two thousand twenty"),
        ("100-200", "one hundred to two hundred"),
        ("100 - 200", "one hundred minus two hundred"),
        ("1999-2000", "nineteen ninety-nine to two thousand"),
        ("1999 - 2000", "one thousand nine hundred ninety-nine minus two thousand"),
        ("98765-43210", "nine eight seven six five, four three two one zero"),
        ("The years were 2020-2025.", "The years were twenty twenty to twenty twenty-five."),
        ("Subtract 2025 - 2020 from the result.",
         "Subtract two thousand twenty-five minus two thousand twenty from the result."),
        ("Pages 100-200 include examples.",
         "Pages one hundred to two hundred include examples."),
        ("Call 98765-43210 today.",
         "Call nine eight seven six five, four three two one zero today."),
        ("pages 10-12", "pages ten to twelve"),
        ("class 2023-24", "class twenty twenty-three to twenty-four"),
        ("15 - 8", "fifteen minus eight"),
        ("1500", "one thousand five hundred"),
        ("Phone: 98765 43210",
         "Phone: nine eight seven six five, four three two one zero"),
        ("Phone 9876543210",
         "Phone nine eight seven, six five four, three two one zero"),
        ("98765-43210", "nine eight seven six five, four three two one zero"),
    ],
)
def test_context_aware_number_normalization(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        r"The malformed formula is $\frac{08}$.",
        r"An unsupported formula is $\unknown{08}$.",
    ],
)
def test_malformed_math_does_not_abort_tts_request(source: str) -> None:
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert provider.call_count == 1
    assert provider.calls[0][0]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            r"Derive this formula: $F_c = \frac{m(\omega r)^2}{r} = m\omega^2r$",
            (
                "Derive this formula: F subscript c equals m ( omega r ) squared divided by r "
                "equals m omega squared r"
            ),
        ),
        (
            r"Derive this formula: $$V = \frac{1}{4\pi\epsilon_0} \cdot \frac{q}{r}$$",
            (
                "Derive this formula: V equals one divided by four pi epsilon naught "
                "times q divided by r"
            ),
        ),
        (
            r"Derive this formula: $\Phi_E = \frac{q}{4\pi\epsilon_0}$",
            "Derive this formula: Phi subscript E equals q divided by four pi epsilon naught",
        ),
        (
            r"Derive this formula: $\frac{1}{C_{eff}} = 1$",
            "Derive this formula: one divided by C subscript eff equals one",
        ),
        (
            r"Derive this formula: C_{eff} = 1\,\mu\text{F}",
            "Derive this formula: C subscript eff equals one mu F",
        ),
        (
            r"Derive this formula: $$\frac{1}{C_{eff}} = \frac{1}{C_1} + \frac{1}{C_2} + \dots + \frac{1}{C_n}$$",
            (
                "Derive this formula: one divided by C subscript eff equals one divided by "
                "C subscript one plus one divided by C subscript two plus dot dot dot "
                "plus one divided by C subscript n"
            ),
        ),
    ],
)
def test_reported_formula_prefixes(source: str, expected: str) -> None:
    spoken = normalize_speech_text(source)
    assert spoken == expected
    assert "\\" not in spoken
    assert "$" not in spoken


def test_dollar_signs_in_ordinary_prose_are_preserved() -> None:
    source = "The price is $12.50, not $20!"
    assert normalize_speech_text(source) == "The price is 12.50 dollars, not 20 dollars!"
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
            "It costs 12.50 dollars; solve x plus two times three equals five.",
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
        ("6×6=36", "six times six equals thirty-six"),
        ("36×2=72", "thirty-six times two equals seventy-two"),
        ("72÷3=24", "seventy-two divided by three equals twenty-four"),
        ("$6\\times 6=36$", "six times six equals thirty-six"),
        ("$$6\\times 6=36$$", "six times six equals thirty-six"),
        ("$50", "50 dollars"),
    ],
)
def test_math_and_currency_normalization(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


def test_calculation_steps_and_explanations_have_sentence_pauses() -> None:
    source = (
        "Let's use your numbers.\n\n"
        "Mass is 2 kilograms. Velocity is 6 metres per second. Radius is 3 metres.\n\n"
        "Step 1. Square the velocity. $6\\times6=36$.\n\n"
        "Step 2. Multiply by mass. $36\\times2=72$.\n\n"
        "Step 3. Divide by radius. $72/3=24$.\n\n"
        "Therefore, the centripetal force is 24 newtons."
    )

    assert normalize_speech_text(source) == (
        "Let's use your numbers. Mass is 2 kilograms. Velocity is 6 metres per second. "
        "Radius is 3 metres. Step 1. Square the velocity. six times six equals thirty-six. "
        "Step 2. Multiply by mass. thirty-six times two equals seventy-two. Step 3. "
        "Divide by radius. seventy-two divided by three equals twenty-four. Therefore, "
        "the centripetal force is 24 newtons."
    )


def test_calculation_is_preserved_across_fragmented_stream_chunks() -> None:
    chunker = TextChunker(min_chunk_chars=16, max_chunk_chars=180)
    fragments = [
        "Step 1. Square the ",
        "velocity. $6\\times",
        "6=36$.\n\n",
        "Step 2. Multiply by mass",
        ". $36\\times2=72$. ",
        "Therefore, $50 is a currency example.",
    ]

    chunks = chunker.consume(fragments)
    provider = FakeTextToSpeech()
    service = TtsService(provider)
    for chunk in chunks:
        service.synthesize(chunk)

    spoken = " ".join(call[0] for call in provider.calls)
    assert "six times six equals thirty-six" in spoken
    assert "thirty-six times two equals seventy-two" in spoken
    assert "$" not in spoken
    assert "50 dollars" in spoken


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
        (r"$\unknown{x}$", "x"),
        ("Ordinary text, 12 cm.", "Ordinary text, 12 cm."),
    ],
)
def test_normalize_latex_for_speech(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            r"F_c = \frac{m(\omega r)^2}{r} = m\omega^2r",
            "F subscript c equals m ( omega r ) squared divided by r equals m omega squared r",
        ),
        (
            r"V = \frac{1}{4\pi\epsilon_0} \cdot \frac{q}{r}",
            "V equals one divided by four pi epsilon naught times q divided by r",
        ),
        (
            r"\Phi_E = \frac{q}{4\pi\epsilon_0}",
            "Phi subscript E equals q divided by four pi epsilon naught",
        ),
        (
            r"\frac{1}{C_{eff}} = 1, which means C_{eff} = 1\,\mu\text{F}.",
            "one divided by C subscript eff equals one, which means C subscript eff equals one mu F .",
        ),
        (
            r"\frac{1}{C_{eff}} = \frac{1}{C_1} + \frac{1}{C_2} + \dots + \frac{1}{C_n}",
            (
                "one divided by C subscript eff equals one divided by C subscript one plus "
                "one divided by C subscript two plus dot dot dot plus one divided by C subscript n"
            ),
        ),
        (
            r"Derive this formula: \frac{1}{C_{eff}} = \frac{1}{C_1} + \frac{1}{C_2}",
            (
                "Derive this formula: one divided by C subscript eff equals one divided by "
                "C subscript one plus one divided by C subscript two"
            ),
        ),
        (
            r"$\Phi_E = \frac{q}{r}$ and $$V = \frac{1}{C_{eff}}$$.",
            "Phi subscript E equals q divided by r and V equals one divided by C subscript eff.",
        ),
    ],
)
def test_normalize_reported_spicor_formulas(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


def test_spicor_exact_markdown_formula_response_and_provider_input() -> None:
    source = (
        "**The formula you provided, Fc = m * omega^2 * r, breaks down into four key parts:**\n"
        "*** F is the centripetal force (how hard we need to pull).**\n"
        "*** m is the mass of the object (heavier things need more force to spin).**\n"
        "*** omega is the angular velocity, which measures how fast the object spins around its center.**\n"
        "*** r is the radius, or the distance from the center of rotation to the object.**"
    )
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert source.startswith("**The formula you provided")
    assert provider.calls == [(
        "The formula you provided, F subscript c equals m times omega squared times r, "
        "breaks down into four key parts: F is the centripetal force "
        "(how hard we need to pull). m is the mass of the object "
        "(heavier things need more force to spin). omega is the angular velocity, "
        "which measures how fast the object spins around its center. r is the radius, "
        "or the distance from the center of rotation to the object.",
        None,
    )]


def test_spicor_exact_response_across_fragmented_stream_chunks() -> None:
    source = (
        "**The formula you provided, Fc = m * omega^2 * r, breaks down into four key parts:**\n"
        "*** F is the centripetal force (how hard we need to pull).**\n"
        "*** m is the mass of the object (heavier things need more force to spin).**"
    )
    chunker = TextChunker(min_chunk_chars=16, max_chunk_chars=180)
    fragments = [
        source[:37],
        source[37:83],
        source[83:],
    ]
    chunks = chunker.consume(fragments)
    provider = FakeTextToSpeech()
    service = TtsService(provider)

    for chunk in chunks:
        service.synthesize(chunk)

    spoken = " ".join(call[0] for call in provider.calls)
    assert "asterisk" not in spoken
    assert "*" not in spoken
    assert "F subscript c equals m times omega squared times r" in spoken
    assert "centripetal force" in spoken
    assert "mass of the object" in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "F_c = m * omega^2 * r",
            "F subscript c equals m times omega squared times r",
        ),
        (
            "F_c = mv^2 / r",
            "F subscript c equals m v squared divided by r",
        ),
        ("Fc written as plain text", "Fc written as plain text"),
        ("F_{c}", "F subscript c"),
        (r"$F_c$", "F subscript c"),
    ],
)
def test_normalize_centripetal_force_variable_forms(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


def test_reported_formula_survives_fragmented_stream_chunks() -> None:
    formula = r"$\frac{1}{C_{eff}} = \frac{1}{C_1} + \frac{1}{C_2}$"
    chunker = TextChunker(min_chunk_chars=5, max_chunk_chars=180)
    chunks = chunker.consume([
        r"$\frac{1}{C_{",
        r"eff}} = \frac{1}{C_1}",
        r" + \frac{1}{C_2}$",
    ])

    spoken = [normalize_speech_text(chunk) for chunk in chunks]
    assert spoken == [
        "one divided by C subscript eff equals one divided by C subscript one plus "
        "one divided by C subscript two"
    ]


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
        "© 2025 Example™; x ≤ 3, two times four equals eight; cost is 12.50 dollars or ₹5."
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
        "Evaporation. Riya measured 5 mL of water at 27 °C. "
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
