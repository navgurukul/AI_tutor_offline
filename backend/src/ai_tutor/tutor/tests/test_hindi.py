"""What stands between the model's English and the student's Hindi."""

import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from ai_tutor.llm import ChatEvent, Completed, TextDelta, UsageReport
from ai_tutor.translation.testing import FakeTranslator
from ai_tutor.tutor.hindi import (
    Glossary,
    HindiAnswer,
    Sentence,
    SentenceSplitter,
    has_devanagari,
    is_hindi,
    sounds_hindi,
)

DONE = Completed(UsageReport(1, 1, None, None, None), "stop")


def split(text: str, step: int = 1) -> list[Sentence]:
    """As the model streams it: `step` characters at a time."""
    splitter = SentenceSplitter()
    sentences: list[Sentence] = []
    for start in range(0, len(text), step):
        sentences += splitter.feed(text[start : start + step])
    return sentences + splitter.flush()


def rejoined(sentences: list[Sentence]) -> str:
    return "".join(sentence.text + sentence.after for sentence in sentences)


@pytest.mark.parametrize("language", ["hi-IN", "hi", "HI-in"])
def test_hindi_is_any_form_of_its_tag(language: str) -> None:
    assert is_hindi(language)


@pytest.mark.parametrize("language", ["en-IN", "en", "mr-IN"])
def test_other_languages_are_not_hindi(language: str) -> None:
    assert not is_hindi(language)


def test_devanagari_is_found_even_beside_english() -> None:
    assert has_devanagari("Photosynthesis क्या होता है?")
    assert not has_devanagari("Photosynthesis kya hota hai?")


@pytest.mark.parametrize(
    "question",
    [
        "Refraction kya hota hai?",
        "Photosynthesis kaise hota hai plants mein?",
        "Ohm ka law kya hai?",
        "Mujhe samajh nahi aaya ki denominator zero kyun nahi ho sakta.",
        "Current aur voltage mein kya farak hai?",
    ],
)
def test_hinglish_sounds_hindi(question: str) -> None:
    assert sounds_hindi(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is refraction?",
        "Can you explain this simpler?",
        "Tell me about the French Revolution",
        "Why do the plants need sunlight?",
    ],
)
def test_english_does_not_sound_hindi(question: str) -> None:
    assert not sounds_hindi(question)


@pytest.mark.parametrize("step", [1, 3, 1000])
def test_sentences_are_cut_at_their_ends_however_the_text_arrives(step: int) -> None:
    sentences = split("Light bends. Why does it? Speed changes! The end.", step)

    assert [sentence.text for sentence in sentences] == [
        "Light bends.",
        "Why does it?",
        "Speed changes!",
        "The end.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "The value of pi is 3.14 and that is that.",
        "Plants, e.g. mango, need water.",
        "It was G.S. Ohm who found this.",
        "See Fig. 3 for the circuit.",
        "It weighs 5. kg is the unit.",
    ],
)
def test_a_full_stop_inside_a_sentence_does_not_end_it(text: str) -> None:
    assert [sentence.text for sentence in split(text)] == [text]


def test_a_line_ends_a_sentence_and_the_line_breaks_are_kept() -> None:
    text = "**The Electron** is small.\n\n- It orbits\n- It is charged\n\n1. First step. Then more."

    sentences = split(text)

    assert [sentence.text for sentence in sentences] == [
        "**The Electron** is small.",
        "- It orbits",
        "- It is charged",
        "1. First step.",
        "Then more.",
    ]
    assert rejoined(sentences) == text


def test_flush_keeps_what_trails_the_last_sentence() -> None:
    assert split("All done.\n") == [Sentence("All done.", "\n")]
    assert split("   ") == [Sentence("", "   ")]
    assert split("") == []


def glossary(tmp_path: Path, *entries: dict[str, object]) -> Glossary:
    path = tmp_path / "glossary.json"
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return Glossary.load(path)


def test_a_correction_needs_the_word_in_the_sentence_and_the_topic_in_the_answer(
    tmp_path: Path,
) -> None:
    terms = glossary(
        tmp_path, {"en": "current", "when": "voltage", "hi": {"वर्तमान": "विद्युत धारा"}}
    )

    assert terms.correct("The current flows.", "वर्तमान बहता है", "voltage") == "विद्युत धारा बहता है"
    assert terms.correct("The current flows.", "वर्तमान बहता है", "history") == "वर्तमान बहता है"
    assert terms.correct("It flows.", "वर्तमान बहता है", "voltage") == "वर्तमान बहता है"


def test_a_correction_replaces_whole_hindi_words_only(tmp_path: Path) -> None:
    terms = glossary(tmp_path, {"en": "base", "hi": {"आधार": "क्षारक"}})

    corrected = terms.correct("base", "आधार आधारित निराधार आधार।", "")

    assert corrected == "क्षारक आधारित निराधार क्षारक।"


def test_the_longest_wrong_phrase_is_corrected_first(tmp_path: Path) -> None:
    terms = glossary(
        tmp_path,
        {"en": "current", "hi": {"वर्तमान": "विद्युत धारा", "विद्युत वर्तमान": "विद्युत धारा"}},
    )

    assert terms.correct("current", "विद्युत वर्तमान", "") == "विद्युत धारा"


@pytest.mark.parametrize(
    ("english", "hindi", "corrected"),
    [
        (
            "Current is the flow of electrons through a conductor.",
            "वर्तमान एक कंडक्टर के माध्यम से इलेक्ट्रॉनों का प्रवाह है।",
            "विद्युत धारा एक चालक के माध्यम से इलेक्ट्रॉनों का प्रवाह है।",
        ),
        ("V is voltage, and I is current.", "वी वोल्टेज है, और मैं वर्तमान है।", "वी वोल्टेज है, और I विद्युत धारा है।"),
        ("An acid and a base react.", "एक एसिड और एक आधार प्रतिक्रिया करते हैं।", "एक अम्ल और एक क्षारक अभिक्रिया करते हैं।"),
        ("Cells have a cell wall and a nucleus.", "सेलों में एक सेल दीवार और एक नाभिक होता है।", "कोशिकाओं में एक कोशिका भित्ति और एक केंद्रक होता है।"),
        ("It bends towards the normal in glass.", "यह कांच में सामान्य की ओर झुकता है।", "यह कांच में अभिलंब की ओर मुड़ता है।"),
    ],
)
def test_the_shipped_glossary_gives_the_school_word(
    english: str, hindi: str, corrected: str
) -> None:
    assert Glossary.load().correct(english, hindi, english) == corrected


@pytest.mark.parametrize(
    ("english", "hindi"),
    [
        ("The current situation in the country is difficult.", "देश में वर्तमान स्थिति कठिन है।"),
        ("The Salt March was led by Mahatma Gandhi.", "नमक मार्च का नेतृत्व महात्मा गांधी ने किया था।"),
        ("The base of the triangle is 5 cm.", "त्रिभुज का आधार 5 सेमी है।"),
        ("I think that is a good answer.", "मुझे लगता है कि मैं सही हूँ।"),
        ("A solution to the problem was found.", "समस्या का समाधान मिल गया।"),
        ("A cell in a battery stores energy.", "एक बैटरी में एक सेल ऊर्जा जमा करता है।"),
    ],
)
def test_the_shipped_glossary_leaves_a_words_other_senses_alone(
    english: str, hindi: str
) -> None:
    assert Glossary.load().correct(english, hindi, english) == hindi


async def written(*events: ChatEvent) -> AsyncGenerator[ChatEvent, None]:
    for event in events:
        yield event


async def in_hindi(text: str, translator: FakeTranslator | None = None) -> str:
    answer = HindiAnswer(translator or FakeTranslator(), Glossary(()), "question")
    out = []
    async for event in answer.translate(written(TextDelta(text), DONE)):
        if isinstance(event, TextDelta):
            out.append(event.text)
    return "".join(out)


async def test_markdown_stays_out_of_the_translation_and_lines_stay_lines() -> None:
    translator = FakeTranslator()

    shown = await in_hindi("## Ohm's Law\n\n- **Volts** push.\n1. Amps flow.", translator)

    assert translator.to_hindi_calls == ["Ohm's Law", "Volts push.", "Amps flow."]
    assert shown == "## [hi] Ohm's Law\n\n- [hi] Volts push.\n1. [hi] Amps flow."


@pytest.mark.parametrize(
    ("formula", "shown"),
    [
        ("V = I × R", "V = I × R"),
        ("$$F = ma$$", "F = ma"),
        ("H2O", "H2O"),
        ("2 + 2 = 4", "2 + 2 = 4"),
        ("HCl + NaOH → NaCl + H2O", "HCl + NaOH → NaCl + H2O"),
        ("$$HCl + NaOH \\rightarrow NaCl + H_2O$$", "HCl + NaOH → NaCl + H_2O"),
        ("- $E = mc^2$", "- E = mc^2"),
    ],
)
async def test_a_formula_is_shown_without_being_translated(formula: str, shown: str) -> None:
    translator = FakeTranslator()

    assert await in_hindi(formula, translator) == shown
    assert translator.to_hindi_calls == []


@pytest.mark.parametrize(
    ("english", "sent"),
    [
        ("We write it as $V = IR$ in physics.", "We write it as V = IR in physics."),
        ("Force = mass × acceleration", "Force = mass × acceleration"),
        ("Yes.", "Yes."),
        ("Mix sodium hydroxide ($NaOH$) with it.", "Mix sodium hydroxide (NaOH) with it."),
    ],
)
async def test_words_around_a_formula_are_translated_without_its_marks(
    english: str, sent: str
) -> None:
    translator = FakeTranslator()

    await in_hindi(english, translator)

    assert translator.to_hindi_calls == [sent]


async def test_what_the_model_wrote_is_kept_beside_the_translation() -> None:
    answer = HindiAnswer(FakeTranslator(), Glossary(()), "question")

    events = [
        event async for event in answer.translate(written(TextDelta("It "), TextDelta("bends."), DONE))
    ]

    assert answer.english == "It bends."
    assert events[-1] == DONE
    assert events[0] == TextDelta("[hi] It bends.")


class FixedTranslator(FakeTranslator):
    def __init__(self, hindi: str) -> None:
        super().__init__()
        self.hindi = hindi

    async def to_hindi(self, english: str) -> str:
        return self.hindi


async def test_the_question_counts_toward_what_the_answer_is_about() -> None:
    translator = FixedTranslator("यह सामान्य की ओर है।")
    about_light = HindiAnswer(translator, Glossary.load(), "What is refraction?")
    about_health = HindiAnswer(translator, Glossary.load(), "Is my blood test fine?")
    sentence = Sentence("It goes towards the normal.", "")

    assert await about_light._in_hindi(sentence) == "यह अभिलंब की ओर है।"
    assert await about_health._in_hindi(sentence) == "यह सामान्य की ओर है।"


async def test_what_the_answer_said_earlier_counts_too() -> None:
    translator = FixedTranslator("यह सामान्य की ओर है।")
    answer = HindiAnswer(translator, Glossary.load(), "Why?")
    events = written(TextDelta("Light slows in glass.\n"), TextDelta("It goes towards the normal."), DONE)

    pieces = [event.text async for event in answer.translate(events) if isinstance(event, TextDelta)]

    assert pieces[-1] == "यह अभिलंब की ओर है।"
