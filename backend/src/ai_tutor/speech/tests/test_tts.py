import pytest

from ai_tutor.speech import AudioClip, SpeechUnavailable, TextChunker, TtsService, Voice
from ai_tutor.speech.math_speech import _safe_latex_fallback
from ai_tutor.speech.tts import normalize_speech_segments, normalize_speech_text


def test_normalize_speech_segments_preserves_formula_and_prose_order() -> None:
    segments = normalize_speech_segments(
        "The formula is $F_c = \\frac{mv^2}{r}$ and then the explanation."
    )
    assert [segment["kind"] for segment in segments] == ["text", "formula", "text"]
    assert segments[1]["spoken"] == "F subscript c equals m v squared divided by r"
    assert segments[2]["spoken"] == "and then the explanation."


def test_normalize_speech_segments_maps_multiple_inline_and_block_formulas_in_order() -> None:
    source = (
        r"$\mu$ begins a line, then $\Phi_E$ follows."
        "\n\n"
        r"$$\frac{1}{\sqrt{2}} + \text{energy}$$"
        "\n"
        r"Finally $C_{eff}^{2}$ ends the line."
    )

    segments = normalize_speech_segments(source)

    assert [segment["kind"] for segment in segments] == [
        "formula",
        "text",
        "formula",
        "text",
        "formula",
        "text",
        "formula",
        "text",
    ]
    assert [segment["visible"] for segment in segments if segment["kind"] == "formula"] == [
        r"$\mu$",
        r"$\Phi_E$",
        r"$$\frac{1}{\sqrt{2}} + \text{energy}$$",
        r"$C_{eff}^{2}$",
    ]
    assert segments[1]["spoken"] == "begins a line, then"
    assert segments[-1]["spoken"] == "ends the line."


def test_fenced_math_block_is_spoken_as_formula_and_keeps_fence_visible() -> None:
    source = (
        "The formula that describes this law is:\n\n"
        "```math\n∑F=0 ⟹ v=constant\n```\n\n"
        "Following explanation is spoken."
    )
    spoken = (
        "The formula that describes this law is: The sum of all forces equals zero "
        "therefore velocity remains constant. Following explanation is spoken."
    )

    assert normalize_speech_text(source) == spoken
    segments = normalize_speech_segments(source)
    assert [segment["kind"] for segment in segments] == ["text", "formula", "text"]
    assert segments[0]["spoken"] == "The formula that describes this law is:"
    assert segments[1] == {
        "kind": "formula",
        "visible": "```math\n∑F=0 ⟹ v=constant\n```",
        "spoken": "The sum of all forces equals zero therefore velocity remains constant",
    }
    assert segments[2]["spoken"] == "Following explanation is spoken."


def test_multiple_fenced_and_inline_formulas_keep_order_in_speech_segments() -> None:
    source = (
        r"Inline $\frac{5}{6}$, then:" + "\n\n"
        "```math\n∑F=0 ⟹ v=constant\n```\n\n"
        r"Finally $\frac{2}{9}$."
    )

    segments = normalize_speech_segments(source)

    assert [segment["kind"] for segment in segments] == [
        "text", "formula", "text", "formula", "text", "formula", "text"
    ]
    assert [segment["spoken"] for segment in segments if segment["kind"] == "formula"] == [
        "five sixths",
        "The sum of all forces equals zero therefore velocity remains constant",
        "two ninths",
    ]


def test_ordinary_fenced_code_is_not_normalized_as_a_math_formula() -> None:
    source = "Code sample:\n\n```python\nx=5+6\n```\n\nContinue."

    assert normalize_speech_text(source) == "Code sample: x=5+6. Continue."
    segments = normalize_speech_segments(source)
    code_segment = next(segment for segment in segments if "```python" in segment["visible"])
    assert code_segment["kind"] == "text"
    assert code_segment["spoken"] == "x=5+6"


def test_newton_response_preserves_markdown_sections_entities_and_speaks_arrow_equation() -> None:
    source = (
        "Newton's First Law, also known as the Law of Inertia, tells us that an object will keep "
        "doing exactly what it is already doing—staying still or moving at a steady speed—unless "
        "something pushes or pulls on it.\n\n"
        "The formula for this law is written as:\n\n"
        "If no net force acts on an object, its velocity remains constant.\n\n"
        "- Formula: `Fnet=0→v=constant`\n"
        "- Everyday Example: A hockey puck sliding on ice will glide forever in a straight line "
        "until it hits the wall or another puck. That's because there is very little friction to "
        "stop it!\n"
        "Practice Question: If you throw a ball straight up into the air, what happens to its "
        "speed as it goes higher and higher?\n\n"
        "This means that if all the forces acting on an object cancel each other out "
        "(their sum is zero)&#xA0;then its velocity will not change."
    )
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    spoken = provider.calls[0][0]
    assert "Newton's First Law" in spoken
    assert "The formula for this law is written as" in spoken
    assert "If no net force acts on an object" in spoken
    assert "Formula: F net equals zero leads to v equals constant" in spoken
    assert "Everyday Example: A hockey puck sliding on ice" in spoken
    assert "That's because there is very little friction to stop it!" in spoken
    assert "Practice Question: If you throw a ball straight up" in spoken
    assert "This means that if all the forces acting on an object" in spoken
    assert "zero) then its velocity will not change." in spoken
    assert "&#xA0;" not in spoken
    assert "`" not in spoken and "- Formula" not in spoken and "- Everyday" not in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("5×4=20", "five times four equals twenty"),
        ("5 * 4 = 20", "five times four equals twenty"),
        (r"5\times4=20", "five times four equals twenty"),
        (r"5\\times4=20", "five times four equals twenty"),
        ("5 × 4 = 20", "five times four equals twenty"),
        ("3×4=12", "three times four equals twelve"),
        ("100÷10=10", "one hundred divided by ten equals ten"),
        ("5/4", "five divided by four"),
        ("$100", "one hundred dollars"),
        ("$1", "one dollar"),
        ("$1.50", "one dollar and fifty cents"),
        ("$100÷10=10", "one hundred divided by ten equals ten"),
        ("$100÷10=10$", "one hundred divided by ten equals ten"),
        ("6×6=36", "six times six equals thirty-six"),
        ("6 * 6 = 36", "six times six equals thirty-six"),
        ("72/3=24", "seventy-two divided by three equals twenty-four"),
        ("v²", "v squared"),
        ("F_c", "f subscript c"),
        ("mω²r", "m omega squared r"),
        (r"\frac{mv²}{r}", "m v squared divided by r"),
        ("4πε₀", "four pi epsilon naught"),
        (r"F = ma", "f equals m times a"),
        (r"\mu", "mu"),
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


def test_empty_latex_arguments_are_safe_and_preserve_surrounding_prose() -> None:
    assert normalize_speech_text(r"Use \text{} before the result.") == "Use before the result."
    assert normalize_speech_text(r"The fraction is $\frac{}{}$.") == "The fraction is divided by."


def test_html_entities_are_decoded_before_synthesis() -> None:
    assert normalize_speech_text("Use&nbsp;one &amp; two&#xA0;times.") == "Use one & two times."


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
        (r"$5 \times 4 = 20$", "five times four equals twenty"),
        (r"$4 \times 5 = 20$", "four times five equals twenty"),
        ("$5 × 4 = 20$", "five times four equals twenty"),
        (r"\(5 \times 4 = 20\)", "five times four equals twenty"),
        (r"$$5 \times 4 = 20$$", "five times four equals twenty"),
        ("$5", "five dollars"),
        ("$100", "one hundred dollars"),
        ("$12.50", "twelve dollars and fifty cents"),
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


def test_bare_arrow_equation_is_spoken_without_rewriting_prose_identifiers() -> None:
    assert normalize_speech_text("Formula: Fnet=0→v=constant") == (
        "Formula: F net equals zero leads to v equals constant"
    )
    assert normalize_speech_text("The identifiers rate_constant and rate_change are prose.") == (
        "The identifiers rate_constant and rate_change are prose."
    )


def test_dollar_signs_in_ordinary_prose_are_preserved() -> None:
    source = "The price is $12.50, not $20!"
    assert normalize_speech_text(source) == (
        "The price is twelve dollars and fifty cents, not twenty dollars!"
    )


def test_text_chunker_preserves_markdown_list_boundaries_and_paragraph_breaks() -> None:
    chunks = TextChunker().consume(
        [
            "Introductory paragraph ends here.\n\n"
            "- Formula: `Fnet=0→v=constant`\n"
            "- Everyday Example: The hockey puck slides across the ice."
        ]
    )

    assert any("Formula:" in chunk and "\n- Everyday Example:" in chunk for chunk in chunks)
from ai_tutor.speech.testing.fakes import FakeTextToSpeech


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("5×4=20", "five times four equals twenty"),
        ("5 * 4 = 20", "five times four equals twenty"),
        (r"5\times4=20", "five times four equals twenty"),
        (r"5\\times4=20", "five times four equals twenty"),
        ("5 × 4 = 20", "five times four equals twenty"),
        ("3×4=12", "three times four equals twelve"),
        ("5/4", "five divided by four"),
        ("$100", "one hundred dollars"),
        ("$100÷10=10", "one hundred divided by ten equals ten"),
        ("100 meters", "one hundred meters"),
        ("100 meters÷10 seconds", "one hundred meters divided by ten seconds"),
        ("20 m/s", "twenty meters per second"),
        (
            "A runner covers 100 meters in 10 seconds. Calculate the average speed.",
            "A runner covers one hundred meters in ten seconds. Calculate the average speed.",
        ),
        (
            "Since you ran 100 meters in 10 seconds, the calculation is 100÷10=10.",
            "Since you ran one hundred meters in ten seconds, the calculation is one hundred divided by ten equals ten.",
        ),
        ("100÷10=10", "one hundred divided by ten equals ten"),
        ("$100÷10=10$", "one hundred divided by ten equals ten"),
        ("$100 meters÷10 seconds$", "one hundred meters divided by ten seconds"),
        (r"$\frac{5}{6}$", "five sixths"),
        (r"$\frac{2}{9}$", "two ninths"),
        (r"$\frac{7}{20}$", "seven twentieths"),
        (r"$\frac{3}{4}$", "three quarters"),
        (r"$\frac{11}{18}$", "eleven eighteenths"),
        (r"$\frac{5}{6}-\frac{2}{9}$", "five sixths minus two ninths"),
        (r"$\frac{15}{18}=\frac{5}{6}$", "fifteen eighteenths equals five sixths"),
        (r"$5 \times 4 = 20$", "five times four equals twenty"),
        (r"$4 \times 5 = 20$", "four times five equals twenty"),
        ("$5 × 4 = 20$", "five times four equals twenty"),
        (r"\(5 \times 4 = 20\)", "five times four equals twenty"),
        (r"$$5 \times 4 = 20$$", "five times four equals twenty"),
        ("$5", "five dollars"),
        ("$50+25=75$", "fifty plus twenty-five equals seventy-five"),
        ("$x^2+5x+6$", "x squared plus five x plus six"),
        ("$100", "one hundred dollars"),
        ("$12.50", "twelve dollars and fifty cents"),
        ("It costs $12.50.", "It costs twelve dollars and fifty cents."),
        ("It costs $5 and $10 more.", "It costs five dollars and ten dollars more."),
        ("It costs $5 + tax, and $10 for shipping.", "It costs five dollars + tax, and ten dollars for shipping."),
        ("It costs `$5 and $10 more.", "It costs five dollars and ten dollars more."),
        ("$20 \\text{ m/s}$", "twenty meters per second"),
        ("$30^\\circ$", "thirty degrees"),
        ("$0.5$", "zero point five"),
        ("$1.5$", "one point five"),
        ("$\\frac{1}{2g}$", "one divided by two g"),
        ("$h = \\frac{u_y^2}{2g}$", "h equals u subscript y squared divided by two g"),
        ("$2 \\pi r$", "two pi r"),
        ("$10^{-7}$", "ten to the power of minus seven"),
        ("$100 \\Omega$", "one hundred Omega"),
        ("$2(a+b)$", "two ( a plus b )"),
        ("$45°$", "forty-five degrees"),
        ("$2\\lambda = 1$", "two lambda equals one"),
        ("$100 \\Omega$ and the current is 2 A.", "one hundred Omega and the current is two amperes."),
        ("$\\text{N}_2$", "N subscript two"),
        ("$F_{\\text{N}}$", "F subscript N"),
        ("$I_\\text{A}$", "I subscript A"),
        ("$2 \\, \\text{kg}$", "two kilograms"),
        ("$9.8 \\, \\text{m/s}^2$", "nine point eight meters per second squared"),
        ("$1\\,\\mathrm{kg}$", "one kilogram"),
        ("$F = 10 N$", "F equals ten newtons"),
        ("$v = 20 m/s$", "v equals twenty meters per second"),
        ("\\(20 \\text{ m/s}\\)", "twenty meters per second"),
        ("\\[20 \\text{ m/s}\\]", "twenty meters per second"),
        (
            "The speed is $20 \\text{ m/s}$ and 5 m/s outside formulas.",
            "The speed is twenty meters per second and five meters per second outside formulas.",
        ),
        ("₹100", "one hundred rupees"),
    ],
)
def test_math_dollar_delimiters_and_currency_reach_provider_correctly(
    source: str, expected: str
) -> None:
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert provider.calls == [(expected, None)]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"$5 \times 4 = 20$", "five times four equals twenty"),
        (r"$4 \times 5 = 20$", "four times five equals twenty"),
        ("$5 × 4 = 20$", "five times four equals twenty"),
        (r"\(5 \times 4 = 20\)", "five times four equals twenty"),
        (r"$$5 \times 4 = 20$$", "five times four equals twenty"),
        ("$5", "five dollars"),
        ("$100", "one hundred dollars"),
        ("$12.50", "twelve dollars and fifty cents"),
    ],
)
def test_math_currency_metadata_matches_audio_normalization(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected
    segments = normalize_speech_segments(source)
    assert [segment["spoken"] for segment in segments] == [expected]


def test_complete_tutor_response_keeps_math_number_out_of_currency_across_chunks() -> None:
    response = (
        "We solve the problem in two steps. First, divide one hundred by ten. "
        "The equation is $100÷10=10$. The rate is $100 meters÷10 seconds$. "
        "Therefore, the result is ten."
    )
    provider = FakeTextToSpeech()
    service = TtsService(provider)

    for chunk in TextChunker().consume([response]):
        service.synthesize(chunk)

    assert [text for text, _voice_id in provider.calls] == [
        "We solve the problem in two steps.",
        "First, divide one hundred by ten.",
        "The equation is one hundred divided by ten equals ten.",
        "The rate is one hundred meters divided by ten seconds.",
        "Therefore, the result is ten.",
    ]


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


def test_service_returns_short_silence_for_emoji_only_input() -> None:
    provider = FakeTextToSpeech()

    result = TtsService(provider).synthesize("🎯")

    assert result.audio.sample_rate == 22050
    assert result.audio.data == b"\x00\x00" * 220
    assert provider.call_count == 0


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("**Photosynthesis** is the process of...", "Photosynthesis is the process of..."),
        ("# Heading\n- First item\n2. Second item", "Heading First item Second item"),
        ("Use `x = 2`:\n```python\nprint(x)\n```", "Use x = two: print(x)"),
        (
            "It costs $12.50; solve $x + 2 * 3 = 5$.",
            "It costs twelve dollars and fifty cents; solve x plus two times three equals five.",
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
        ("$50", "fifty dollars"),
    ],
)
def test_math_and_currency_normalization(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"$0 = mgh - \frac{1}{2}mv^2$", "zero equals m g h minus one half m v squared"),
        (
            r"$180^\circ = \angle ABC + \angle BCD + \angle CAB$",
            "one hundred eighty degrees equals angle A B C plus angle B C D plus angle C A B",
        ),
        (r"$0 = KE + PE$", "zero equals K E plus P E"),
        (r"$100 = mgh$", "one hundred equals m g h"),
        (r"$0 = u + at$", "zero equals u plus a t"),
        (r"$1 + 2ab + a^2b^2$", "one plus two a b plus a squared b squared"),
        (r"$10 - ½mv²$", "ten minus one half m v squared"),
        (r"$5 + mgh = 10$", "five plus m g h equals ten"),
    ],
)
def test_numeric_equations_touching_closing_dollar_are_not_currency(
    source: str, expected: str
) -> None:
    spoken = normalize_speech_text(source)
    assert spoken == expected
    assert "dollar" not in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("10 - ½mv²", "ten minus one half m v squared"),
        ("The area is ½ × base × height", "The area is one half times base times height"),
        ("½ cup", "one half cup"),
        ("1½ hours", "one and a half hours"),
    ],
)
def test_half_fraction_math_and_ordinary_text(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$5 and $10 more", "five dollars and ten dollars more"),
        ("**$7.50** left", "seven dollars and fifty cents left"),
        ("$5 and $5 + tax", "five dollars and five dollars + tax"),
        ("$10", "ten dollars"),
    ],
)
def test_issue_122_genuine_currency_remains_currency(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "Original Price: $40\nNew Price ($N$)",
            "Original Price: forty dollars New Price (N)",
        ),
        (
            "Original Price: $50\nNew Price ($N$)",
            "Original Price: fifty dollars New Price (N)",
        ),
        (
            "Original Price: $50\nNew Price ($M$)",
            "Original Price: fifty dollars New Price (M)",
        ),
    ],
)
def test_prices_before_bracketed_variables_are_spoken_naturally(
    source: str, expected: str
) -> None:
    spoken = normalize_speech_text(source)
    assert spoken == expected
    assert "N e w" not in spoken
    assert "dollars" in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "$20 ($5 less than before)",
            "twenty dollars (five dollars less than before)",
        ),
        ("$5+$10", "five dollars plus ten dollars"),
        ("$5 + $10.", "five dollars plus ten dollars."),
        (
            "$5-$10; the formula is $v^2$.",
            "five dollars minus ten dollars; the formula is v squared.",
        ),
        ("$5 − $10", "five dollars minus ten dollars"),
        (
            "Original Price ($P$): $40; New Price ($N$): $50",
            "Original Price (P): forty dollars; New Price (N): fifty dollars",
        ),
    ],
)
def test_currency_amounts_around_operators_and_bracketed_variables(
    source: str, expected: str
) -> None:
    spoken = normalize_speech_text(source)
    assert spoken == expected
    assert "O r i g i n a l" not in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$5-10$", "five minus ten"),
        ("$5 − 10$", "five minus ten"),
        ("5 − 2", "five minus two"),
        ("$v^2 − 2v$", "v squared minus two v"),
    ],
)
def test_subtraction_without_two_currency_markers_remains_mathematical(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("punctuation",),
    [(":",), (",",), ("–",), ("—",), ("<",), (">",), ('"',), ("'",), (";",), (".",), ("?",), ("!",)],
)
def test_currency_before_punctuation_and_bracketed_variable_stays_currency(
    punctuation: str,
) -> None:
    source = f"New Price $40 New Price{punctuation}$N$"
    assert normalize_speech_text(source) == (
        f"New Price forty dollars New Price{punctuation}N"
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$n!$", "n !"),
        ("$5!$", "five !"),
        ("$5 n!$", "five n !"),
        ("$5ab!$", "five a b !"),
        ("$5 + n!$", "five plus n !"),
    ],
)
def test_factorial_formulas_are_not_converted_to_currency(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$x^2$+$y$", "x squared plus y"),
        ("$x^2$ − $y$", "x squared minus y"),
        ("$x^2$×$y$", "x squared times y"),
        ("$x^2$÷$y$", "x squared divided by y"),
    ],
)
def test_operators_between_separately_delimited_math_are_spoken(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "operator_symbol", "operator_word"),
    [
        ("$x^2$+$y$", "+", "plus"),
        ("$x^2$ + $y$", "+", "plus"),
        ("$x^2$-$y$", "-", "minus"),
        ("$x^2$×$y$", "×", "times"),
    ],
)
def test_speech_segments_match_spoken_operators_between_math_spans(
    source: str, operator_symbol: str, operator_word: str
) -> None:
    segments = normalize_speech_segments(source)
    assert [segment["kind"] for segment in segments] == ["formula", "text", "formula"]
    assert segments[1] == {
        "kind": "text",
        "visible": operator_symbol,
        "spoken": operator_word,
    }
    assert " ".join(segment["spoken"] for segment in segments) == normalize_speech_text(source)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$5+$10", "five dollars plus ten dollars"),
        ("$5-$10", "five dollars minus ten dollars"),
        ("$5 − $10", "five dollars minus ten dollars"),
        ("$5 × $10", "five dollars times ten dollars"),
        ("$5 ÷ $10", "five dollars divided by ten dollars"),
    ],
)
def test_currency_pair_speech_segments_match_normalized_audio(
    source: str, expected: str
) -> None:
    segments = normalize_speech_segments(source)
    assert " ".join(segment["spoken"] for segment in segments) == expected
    assert normalize_speech_text(source) == expected


def test_ordinary_prose_between_math_spans_is_not_mapped_as_an_operator() -> None:
    segments = normalize_speech_segments("$x^2$ because of $y$")
    assert segments[1] == {"kind": "text", "visible": "because of", "spoken": "because of"}


def test_bold_markdown_prices_and_variables_keep_exact_segment_types() -> None:
    source = (
        "*   **Original Price ($P$):** $40\n"
        "*   **New Price ($N$):** $50"
    )
    spoken = (
        "Original Price (P): forty dollars "
        "New Price (N): fifty dollars"
    )

    assert normalize_speech_text(source) == spoken
    segments = normalize_speech_segments(source)
    assert segments == [
        {"kind": "text", "visible": "*   **Original Price (", "spoken": "Original Price ("},
        {"kind": "formula", "visible": "$P$", "spoken": "P"},
        {"kind": "text", "visible": "):**", "spoken": "):"},
        {"kind": "text", "visible": "$40", "spoken": "forty dollars"},
        {"kind": "text", "visible": "*   **New Price (", "spoken": "New Price ("},
        {"kind": "formula", "visible": "$N$", "spoken": "N"},
        {"kind": "text", "visible": "):**", "spoken": "):"},
        {"kind": "text", "visible": "$50", "spoken": "fifty dollars"},
    ]


@pytest.mark.parametrize(
    ("source", "spoken", "segments"),
    [
        (
            "$5**2$",
            "five squared",
            [
                {"kind": "formula", "visible": "$5**2$", "spoken": "five squared"},
            ],
        ),
        (
            "$5*4$",
            "five times four",
            [
                {"kind": "formula", "visible": "$5*4$", "spoken": "five times four"},
            ],
        ),
        (
            "$5*$10",
            "five dollars times ten dollars",
            [
                {"kind": "text", "visible": "$5", "spoken": "five dollars"},
                {"kind": "text", "visible": "*", "spoken": "times"},
                {"kind": "text", "visible": "$10", "spoken": "ten dollars"},
            ],
        ),
    ],
)
def test_double_asterisk_formula_and_currency_multiplication_boundaries(
    source: str,
    spoken: str,
    segments: list[dict[str, str]],
) -> None:
    assert normalize_speech_text(source) == spoken
    assert normalize_speech_segments(source) == segments


@pytest.mark.parametrize(
    ("source", "spoken", "segments"),
    [
        (
            "The pen costs $12.50, so $x = 4$.",
            "The pen costs twelve dollars and fifty cents, so x equals four.",
            [
                {"kind": "text", "visible": "The pen costs", "spoken": "The pen costs"},
                {"kind": "text", "visible": "$12.50", "spoken": "twelve dollars and fifty cents"},
                {"kind": "text", "visible": ", so", "spoken": ", so"},
                {"kind": "formula", "visible": "$x = 4$", "spoken": "x equals four"},
                {"kind": "text", "visible": ".", "spoken": "."},
            ],
        ),
        (
            "discount 10%: $36. Then $d=4$.",
            "discount ten percent: thirty-six dollars. Then d equals four.",
            [
                {"kind": "text", "visible": "discount 10%:", "spoken": "discount ten percent:"},
                {"kind": "text", "visible": "$36", "spoken": "thirty-six dollars"},
                {"kind": "text", "visible": ". Then", "spoken": ". Then"},
                {"kind": "formula", "visible": "$d=4$", "spoken": "d equals four"},
                {"kind": "text", "visible": ".", "spoken": "."},
            ],
        ),
        (
            "$5+$10 = $15, and $y=mx+c$",
            "five dollars plus ten dollars = fifteen dollars, and y equals m x plus c",
            [
                {"kind": "text", "visible": "$5", "spoken": "five dollars"},
                {"kind": "text", "visible": "+", "spoken": "plus"},
                {"kind": "text", "visible": "$10", "spoken": "ten dollars"},
                {"kind": "text", "visible": "=", "spoken": "equals"},
                {"kind": "text", "visible": "$15", "spoken": "fifteen dollars"},
                {"kind": "text", "visible": ", and", "spoken": ", and"},
                {"kind": "formula", "visible": "$y=mx+c$", "spoken": "y equals m x plus c"},
            ],
        ),
    ],
)
def test_issue_133_price_formula_boundaries(
    source: str,
    spoken: str,
    segments: list[dict[str, str]],
) -> None:
    assert normalize_speech_text(source) == spoken
    assert normalize_speech_segments(source) == segments


@pytest.mark.parametrize(
    ("source", "spoken", "segments"),
    [
        (
            "New Price $40 New Price!$N$",
            "New Price forty dollars New Price!N",
            [
                {"kind": "text", "visible": "New Price", "spoken": "New Price"},
                {"kind": "text", "visible": "$40", "spoken": "forty dollars"},
                {"kind": "text", "visible": "New Price!", "spoken": "New Price!"},
                {"kind": "formula", "visible": "$N$", "spoken": "N"},
            ],
        ),
        (
            "New Price $40 New Price—$N$",
            "New Price forty dollars New Price—N",
            [
                {"kind": "text", "visible": "New Price", "spoken": "New Price"},
                {"kind": "text", "visible": "$40", "spoken": "forty dollars"},
                {"kind": "text", "visible": "New Price—", "spoken": "New Price—"},
                {"kind": "formula", "visible": "$N$", "spoken": "N"},
            ],
        ),
        (
            "New Price $40 New Price:$N$",
            "New Price forty dollars New Price:N",
            [
                {"kind": "text", "visible": "New Price", "spoken": "New Price"},
                {"kind": "text", "visible": "$40", "spoken": "forty dollars"},
                {"kind": "text", "visible": "New Price:", "spoken": "New Price:"},
                {"kind": "formula", "visible": "$N$", "spoken": "N"},
            ],
        ),
        (
            "$20 ($5 less than before)",
            "twenty dollars (five dollars less than before)",
            [
                {"kind": "text", "visible": "$20", "spoken": "twenty dollars"},
                {"kind": "text", "visible": "(", "spoken": "("},
                {"kind": "text", "visible": "$5", "spoken": "five dollars"},
                {"kind": "text", "visible": "less than before)", "spoken": "less than before)"},
            ],
        ),
        (
            "Original Price ($P$): $40; New Price ($N$): $50",
            "Original Price (P): forty dollars; New Price (N): fifty dollars",
            [
                {"kind": "text", "visible": "Original Price (", "spoken": "Original Price ("},
                {"kind": "formula", "visible": "$P$", "spoken": "P"},
                {"kind": "text", "visible": "):", "spoken": "):"},
                {"kind": "text", "visible": "$40", "spoken": "forty dollars"},
                {"kind": "text", "visible": "; New Price (", "spoken": "; New Price ("},
                {"kind": "formula", "visible": "$N$", "spoken": "N"},
                {"kind": "text", "visible": "):", "spoken": "):"},
                {"kind": "text", "visible": "$50", "spoken": "fifty dollars"},
            ],
        ),
        (
            "$x^2$+$y$",
            "x squared plus y",
            [
                {"kind": "formula", "visible": "$x^2$", "spoken": "x squared"},
                {"kind": "text", "visible": "+", "spoken": "plus"},
                {"kind": "formula", "visible": "$y$", "spoken": "y"},
            ],
        ),
        (
            "$5+$10",
            "five dollars plus ten dollars",
            [
                {"kind": "text", "visible": "$5", "spoken": "five dollars"},
                {"kind": "text", "visible": "+", "spoken": "plus"},
                {"kind": "text", "visible": "$10", "spoken": "ten dollars"},
            ],
        ),
        (
            "The formula $x^2$ explains the result and $y$ follows.",
            "The formula x squared explains the result and y follows.",
            [
                {"kind": "text", "visible": "The formula", "spoken": "The formula"},
                {"kind": "formula", "visible": "$x^2$", "spoken": "x squared"},
                {"kind": "text", "visible": "explains the result and", "spoken": "explains the result and"},
                {"kind": "formula", "visible": "$y$", "spoken": "y"},
                {"kind": "text", "visible": "follows.", "spoken": "follows."},
            ],
        ),
    ],
)
def test_issue_122_exact_segment_boundaries(
    source: str, spoken: str, segments: list[dict[str, str]]
) -> None:
    assert normalize_speech_text(source) == spoken
    assert normalize_speech_segments(source) == segments
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"$KE = 1/2 m v^2$", "K E equals one divided by two m v squared"),
        (r"$F = 2 m a$", "F equals two m a"),
        (r"$y = 2x + 3 h$", "y equals two x plus three h"),
        (r"$s = 5 t + 2 t^2$", "s equals five t plus two t squared"),
    ],
)
def test_formula_variables_are_not_spoken_as_spaced_units(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"$p = 2 m u$", "p equals two m u"),
        (r"$E = 2 m c^2$", "E equals two m c squared"),
        (r"$W = 5 m g h$", "W equals five m g h"),
        (r"$F = 2 m g$", "F equals two m g"),
        (r"$d = 3 s t$", "d equals three s t"),
        (r"$5 m/s$", "five meters per second"),
        (r"$2 m$", "two meters"),
        (r"$2 kg m/s$", "two kilograms meters per second"),
    ],
)
def test_spaced_variables_do_not_become_units_and_legitimate_units_remain(
    source: str, expected: str
) -> None:
    assert normalize_speech_text(source) == expected


def test_units_and_variables_can_appear_in_the_same_formula() -> None:
    assert normalize_speech_text(r"$x = 2 m/s + 3 t$") == (
        "x equals two meters per second plus three t"
    )


def test_currency_followed_by_formula_is_spoken_in_order() -> None:
    assert normalize_speech_text("It costs $5, and the formula is $E = mc^2$.") == (
        "It costs five dollars, and the formula is E equals m c squared."
    )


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
        "Let's use your numbers. Mass is two kilograms. Velocity is six metres per second. "
        "Radius is three metres. Step one. Square the velocity. six times six equals thirty-six. "
        "Step two. Multiply by mass. thirty-six times two equals seventy-two. Step three. "
        "Divide by radius. seventy-two divided by three equals twenty-four. Therefore, "
        "the centripetal force is twenty-four newtons."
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
    assert "fifty dollars" in spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("alpha (α)", "alpha"),
        ("beta (β)", "beta"),
        ("gamma (γ)", "gamma"),
        ("α = 30°", "alpha equals thirty degrees"),
        ("∠A = 60°", "angle A equals sixty degrees"),
        (
            "∠A = 60° and ∠B = 60°",
            "angle A equals sixty degrees and angle B equals sixty degrees",
        ),
        (
            "∠A = 60° and ∠B = 60° and ∠C = 60°",
            "angle A equals sixty degrees and angle B equals sixty degrees and angle C equals sixty degrees",
        ),
        ("∠1 and ∠2 form a linear pair.", "angle one and angle two form a linear pair."),
        (
            "∠A and ∠B form supplementary angles.",
            "angle A and angle B form supplementary angles.",
        ),
        ("∠1 + ∠2 = 180°", "angle one plus angle two equals one hundred eighty degrees"),
        (
            "Light reflects at an angle of 45°.",
            "Light reflects at an angle of forty-five degrees.",
        ),
        ("α - x", "alpha minus x"),
        ("α - β", "alpha minus beta"),
        ("α particles", "alpha particles"),
        ("β-decay", "beta decay"),
        ("γ-rays", "gamma rays"),
        ("α particles are positive.", "alpha particles are positive."),
        ("α particles are positively charged.", "alpha particles are positively charged."),
        ("γ-rays are electromagnetic waves.", "gamma rays are electromagnetic waves."),
        (
            "β-decay changes a neutron into a proton.",
            "beta decay changes a neutron into a proton.",
        ),
        (r"$\alpha + \beta = \gamma$ particles", "alpha plus beta equals gamma particles"),
        (r"\times means multiply", "times means multiply"),
        (r"\alpha means alpha", "alpha means alpha"),
        (r"\beta means beta", "beta means beta"),
        (r"\times is the multiplication operator", "times is the multiplication operator"),
        (r"5 \times 4 = 20", "five times four equals twenty"),
        ("α + β", "alpha plus beta"),
        ("α+β+γ=180∘", "alpha plus beta plus gamma equals one hundred eighty degrees"),
        (
            "180∘−50∘−60∘=70∘",
            "one hundred eighty degrees minus fifty degrees minus sixty degrees equals seventy degrees",
        ),
        (
            r"$α+β+γ=180∘$",
            "alpha plus beta plus gamma equals one hundred eighty degrees",
        ),
        (
            "`α+β+γ=180∘`",
            "alpha plus beta plus gamma equals one hundred eighty degrees",
        ),
        (r"$180^\circ$", "one hundred eighty degrees"),
        (r"$180^{\circ}$", "one hundred eighty degrees"),
        (r"$180\degree$", "one hundred eighty degrees"),
        (r"90^\circ", "ninety degrees"),
        (r"90^{\circ}", "ninety degrees"),
        (r"$\sin(90^\circ) = 1$", "sin(ninety degrees) equals one"),
        (r"$\tan(45^{\circ}) = 1$", "tan(forty-five degrees) equals one"),
        (r"$\sin(90 ^ \circ) = 1$", "sin(ninety degrees) equals one"),
        (r"$\tan(45 ^ { \circ }) = 1$", "tan(forty-five degrees) equals one"),
        (
            "Alpha is an angle. α = 30°.",
            "Alpha is an angle. alpha equals thirty degrees.",
        ),
        (
            "α = 50° and β = 60°",
            "alpha equals fifty degrees and beta equals sixty degrees",
        ),
        ("1°", "one degree"),
        ("2°", "two degrees"),
        ("30°", "thirty degrees"),
        ("180°", "one hundred eighty degrees"),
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
        (r"$\frac{a}{\frac{b}{c}}$", "a divided by the fraction b divided by c"),
        (r"$\frac{5}{6}$", "five sixths"),
        (r"$\frac{2}{9}$", "two ninths"),
        (r"$\frac{7}{20}$", "seven twentieths"),
        (r"$\frac{1}{2}$", "one half"),
        (r"$\frac{3}{4}$", "three quarters"),
        (r"$\frac{11}{18}$", "eleven eighteenths"),
        (r"$\frac{5}{6}-\frac{2}{9}$", "five sixths minus two ninths"),
        (r"$\frac{15}{18}=\frac{5}{6}$", "fifteen eighteenths equals five sixths"),
        (r"$\frac{5}{6}\times 3$", "five sixths times three"),
        (
            r"$\frac{x+1}{y-2}$",
            "the quantity x plus one divided by the quantity y minus two",
        ),
        (r"$5 \div 6$", "five divided by six"),
        (r"5 \div 6", "five divided by six"),
        (r"$10 / 2 = 5$", "ten divided by two equals five"),
        ("The ratio is 10/2.", "The ratio is ten divided by two."),
        ("1:1", "one to one"),
        ("2:1", "two to one"),
        ("3:2", "three to two"),
        ("1:2", "one to two"),
        ("10:5", "ten to five"),
        (
            "The ratio of these two lengths is 1:1.",
            "The ratio of these two lengths is one to one.",
        ),
        (
            "The ratio is 1:1, and class begins at 10:30.",
            "The ratio is one to one, and class begins at ten:thirty.",
        ),
        ("The time is 10:30.", "The time is ten:thirty."),
        ("Visit https://example.com/a:1", "Visit https://example.com/a:1"),
        ("Answer: 1:1", "Answer: one:one"),
        ("The fraction 5/6 is one possible amount.", "The fraction five sixths is one possible amount."),
        (r"$\sqrt{x} + \sqrt[3]{y}$", "square root of x plus third root of y"),
        (r"$F=ma$ and $$E=mc^2$$", "F equals m times a and E equals m c squared"),
        (
            r"The force is $F=ma$, so motion changes.",
            "The force is F equals m times a, so motion changes.",
        ),
        (r"$x \leq 3$ and $y \neq 0$", "x less than or equal to three and y not equal to zero"),
        (r"$u \times v \approx 0$", "u times v approximately equals zero"),
        (r"$\unknown{x}$", "x"),
        ("Ordinary text, 12 cm.", "Ordinary text, twelve centimeters."),
    ],
)
def test_normalize_latex_for_speech(source: str, expected: str) -> None:
    assert normalize_speech_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\alpha", "alpha"),
        (r"\beta", "beta"),
        (r"\times", "times"),
        (r"\sqrt", "sqrt"),
        (r"\text{example}", "example"),
        (r"\alpha + \times", "alpha + times"),
        (r"\unknown{x}", "x"),
        (r"\alpha + \beta + \times", "alpha + beta + times"),
    ],
)
def test_safe_latex_fallback_handles_bare_braced_and_unsupported_commands(
    source: str, expected: str
) -> None:
    assert _safe_latex_fallback(source) == expected


def test_ring_operator_is_not_mistaken_for_degrees_in_composition() -> None:
    assert normalize_speech_text("f∘g") == "f∘g"
    assert normalize_speech_text("180∘") == "one hundred eighty∘"
    assert normalize_speech_text("2∘3 = x") == "two∘three = x"
    assert "degrees" not in normalize_speech_text(r"$f\circ g$")


def test_water_tank_fraction_solution_and_multiplication_steps_reach_tts_and_segments() -> None:
    source = (
        r"A water tank is filled to \(\frac{5}{6}\) of its total capacity. "
        r"A family uses \(\frac{2}{9}\) of the tank's total capacity. "
        r"The remaining capacity is \(\frac{5}{6}-\frac{2}{9}\). "
        r"The multiplication steps are: 5 × 3 = 15, and 6 × 3 = 18."
    )
    expected = (
        "A water tank is filled to five sixths of its total capacity. "
        "A family uses two ninths of the tank's total capacity. "
        "The remaining capacity is five sixths minus two ninths. "
        "The multiplication steps are: five times three equals fifteen, and "
        "six times three equals eighteen."
    )
    provider = FakeTextToSpeech()

    TtsService(provider).synthesize(source)

    assert provider.calls == [(expected, None)]
    segments = normalize_speech_segments(source)
    assert [segment["spoken"] for segment in segments if segment["kind"] == "formula"] == [
        "five sixths",
        "two ninths",
        "five sixths minus two ninths",
    ]
    assert [segment["visible"] for segment in segments if segment["kind"] == "formula"] == [
        r"\(\frac{5}{6}\)",
        r"\(\frac{2}{9}\)",
        r"\(\frac{5}{6}-\frac{2}{9}\)",
    ]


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
        "© two thousand twenty-five Example™; x less than or equal to three, "
        "two times four equals eight; cost is twelve dollars and fifty cents or five rupees."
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
        "Evaporation. Riya measured five milliliters of water at twenty-seven degrees Celsius. "
        "Use v = d / t; a DNA molecule contains instructions."
    )


def test_normalizer_speaks_contextual_measurements_in_plain_prose() -> None:
    source = "Aarav measured 12 cm. What changes if the length doubles?"

    assert normalize_speech_text(source) == (
        "Aarav measured twelve centimeters. What changes if the length doubles?"
    )
    assert normalize_speech_text("Punctuation stays spaced , as provided.") == (
        "Punctuation stays spaced , as provided."
    )


def test_normalizer_strips_markdown_table_pipes_and_dividers_with_natural_pauses() -> None:
    source = (
        "Here is how a proton and a neutron differ.\n\n"
        "| Property | Proton | Neutron |\n"
        "|---|---|---|\n"
        "| Symbol | p+ | n0 |\n"
        "| Electric charge | +1 (positive) | 0 (neutral) |\n\n"
        "Which particle has no charge?"
    )

    cleaned = normalize_speech_text(source)

    assert "|" not in cleaned
    assert "---" not in cleaned
    assert (
        cleaned
        == "Here is how a proton and a neutron differ. "
        "Property, Proton, Neutron. "
        "Symbol, p+, n0. "
        "Electric charge, one (positive), zero (neutral). "
        "Which particle has no charge?"
    )


def test_normalizer_handles_collapsed_table_chunks_and_rejects_divider_only_text() -> None:
    collapsed = "| Property | Proton | Neutron | | --- | --- | --- | | Symbol | p+ | n0 |"
    assert normalize_speech_text(collapsed) == "Property, Proton, Neutron. Symbol, p+, n0."
    assert normalize_speech_text("|---|---|---|") == ""


@pytest.mark.parametrize(
    "sentence",
    ["The value |x| is 2 here.", "Choose A || B.", "Distance is |a - b| units."],
)
def test_a_pipe_in_a_sentence_is_not_read_as_a_table(sentence: str) -> None:
    """Review of #55: every line with a | was read as a table row ("The value, x, is 2")."""
    assert "," not in normalize_speech_text(sentence)


@pytest.mark.parametrize(
    ("source", "spoken"),
    [
        ("so we write it as |−5| = 5.", "so we write it as the absolute value of negative five"),
        ("The value |x| is 2.", "The value the absolute value of x is two."),
        ("$\\lvert x \\rvert = 3$", "the absolute value of x equals three"),
        ("$\\left| x \\right| = 3$", "the absolute value of x equals three"),
        (
            "The bars | | mean take the absolute value, so |−5| = 5.",
            "The bars mean take the absolute value, so the absolute value of negative five",
        ),
        # Review of bacccb3: bars at both ends of the line made it a table row.
        ("|−5| = |5|", "the absolute value of negative five = the absolute value of five"),
        ("|a+b| ≤ |a| + |b|", "the absolute value of a+b less than or equal to the absolute"),
    ],
)
def test_absolute_value_bars_are_spoken(source: str, spoken: str) -> None:
    """Manual test of #55: the speech engine says nothing for "|", so "|−5| = 5" was heard as
    "negative five equals five"."""
    cleaned = normalize_speech_text(source)
    assert cleaned.startswith(spoken)
    assert "|" not in cleaned


def test_rows_without_spaces_are_a_table_even_without_their_divider() -> None:
    """Review of the fix: streamed after its divider, "|3|4|" must still be a row."""
    assert normalize_speech_text("|3|4|\n|5|6|") == "three, four. five, six."


def test_a_formula_with_absolute_value_in_a_table_cell_is_spoken_whole() -> None:
    cleaned = normalize_speech_text("| Force | $F = k|q_1 q_2|/r^2$ |\n|---|---|")
    assert cleaned.startswith("Force, F equals k the absolute value of q subscript one")
    assert "|" not in cleaned


def test_a_table_row_with_prices_keeps_its_cells() -> None:
    """Review of #55: "$5 | $" was taken as one formula, so two price cells were read as one."""
    source = "| Item | Price | Offer |\n|---|---|---|\n| Pen | $5 | $6 |"
    cleaned = normalize_speech_text(source)
    assert "|" not in cleaned
    assert cleaned.count(",") == 4


def test_a_table_without_outer_pipes_is_read_with_pauses() -> None:
    source = "Property | Proton\n--- | ---\nCharge | positive"
    assert normalize_speech_text(source) == "Property, Proton Charge, positive"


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
