"""Streaming holds only text that can still become a practice or app marker."""

import pytest

from ai_tutor.tutor.practice import PracticeFilter


def test_plain_short_text_streams_without_a_fixed_lookbehind() -> None:
    practice = PracticeFilter()

    assert practice.feed("Inertia resists change") == "Inertia resists change"


@pytest.mark.parametrize(
    "tail",
    [
        "\nPractice question: Why?",
        "\n**Quick Practice Question:** Why?",
        " <<<APP\n{}",
        '\n{"practice_question": null}',
        '\n{"excerpts_used": []}',
        '\n```json\n{"practice_question": null}',
    ],
)
def test_possible_marker_is_held_across_every_split(tail: str) -> None:
    body = "Inertia resists change."
    for split in range(len(tail) + 1):
        practice = PracticeFilter()
        streamed = practice.feed(body + tail[:split])
        streamed += practice.feed(tail[split:])
        shown = streamed + practice.flush(keep_question=False)
        assert shown == body, (tail, split)
        assert "Practice" not in streamed
        assert "<<<" not in streamed
        assert '{"' not in streamed
        assert "```" not in streamed


@pytest.mark.parametrize("partial", ["<<<AP", '{"practice_quest', "\n```json\n<<<AP"])
def test_partial_app_marker_stays_buffered(partial: str) -> None:
    practice = PracticeFilter()

    streamed = practice.feed("Inertia resists change." + partial)

    assert streamed == "Inertia resists change."


_CARD = '\n<<<APP\n{"practice_question": "What does the resistivity of a wire depend on?"}'


def _shown(body: str, tail: str) -> str:
    practice = PracticeFilter()
    shown = practice.feed(body)
    shown += practice.feed(tail)
    return shown + practice.flush()


def test_closing_question_the_card_asks_again_is_removed() -> None:
    body = "Resistivity is a property of the material. Can you tell me what resistivity depends on?"
    shown = _shown(body, _CARD)
    assert shown == (
        "Resistivity is a property of the material. "  # its space was streamed before
        "\n\nPractice question: What does the resistivity of a wire depend on?"
    )


def test_closing_question_is_never_streamed_before_the_card_is_known() -> None:
    practice = PracticeFilter()
    streamed = practice.feed("Resistivity is a property. What does resistivity depend on")
    assert "What" not in streamed


def test_different_closing_question_with_a_card_is_kept() -> None:
    shown = _shown("Resistivity is a property of the material. Does that make sense?", _CARD)
    assert shown.startswith("Resistivity is a property of the material. Does that make sense?")


def test_closing_question_without_a_card_is_kept() -> None:
    practice = PracticeFilter()
    shown = practice.feed("Resistivity is a property. What does resistivity depend on?")
    shown += practice.flush()
    assert shown == "Resistivity is a property. What does resistivity depend on?"


def _chunked(parts: list[str], *, keep_question: bool = True) -> str:
    practice = PracticeFilter()
    shown = "".join(practice.feed(part) for part in parts)
    return shown + practice.flush(keep_question=keep_question)


def test_mid_answer_question_is_streamed_once_the_next_sentence_starts() -> None:
    practice = PracticeFilter()
    shown = practice.feed("Why does it heat up? Because of")
    assert shown.startswith("Why does it heat up? ")
    assert shown + practice.flush() == "Why does it heat up? Because of"


def test_nothing_is_lost_when_a_sentence_starting_like_a_question_is_not_one() -> None:
    parts = ["Is", " the wire thick. ", "How", "ever, it heats", " up. When", " it cools it stops."]
    assert _chunked(parts) == "Is the wire thick. However, it heats up. When it cools it stops."


def test_closing_question_split_across_chunks_is_removed_with_a_card() -> None:
    parts = [
        "Resistivity is a property of the material. Can",
        " you tell me what resis",
        "tivity depends on?",
        _CARD,
    ]
    assert _chunked(parts) == (
        "Resistivity is a property of the material. \n\n"
        "Practice question: What does the resistivity of a wire depend on?"
    )


def test_answer_ending_mid_question_without_mark_is_kept() -> None:
    assert _chunked(["Resistivity is a property. What does resistivity depend on"]) == (
        "Resistivity is a property. What does resistivity depend on"
    )


def test_unfinished_question_before_the_card_is_kept_and_card_added() -> None:
    shown = _chunked(["Resistivity is a property. What does resistivity depend on", _CARD])
    assert shown.startswith("Resistivity is a property. What does resistivity depend on")
    assert shown.endswith("Practice question: What does the resistivity of a wire depend on?")


def test_offline_answer_with_no_card_is_unchanged() -> None:
    text = "Heat flows. What does resistivity depend on? Does that make sense?"
    assert _chunked([text[:20], text[20:]], keep_question=False) == text


def test_dropped_card_keeps_the_closing_question() -> None:
    parts = ["Resistivity is a property. What does resistivity depend on?", _CARD]
    shown = _chunked(parts, keep_question=False)
    assert shown == "Resistivity is a property. What does resistivity depend on?"


def test_hindi_text_streams_unchanged() -> None:
    text = "प्रतिरोध पदार्थ का गुण है। क्या यह समझ आया?"
    assert _chunked([text[:10], text[10:]]) == text


@pytest.mark.parametrize(
    "body",
    [
        "Resistivity is a property of the material. So, what does the resistivity of a wire "
        "depend on?",
        "Resistivity is a property of the material. Now think: what does the resistivity of a "
        "wire depend on?",
        "Resistivity is a property of the material.\n\n**Think about it**\n\nWhat does the "
        "resistivity of a wire depend on?",
    ],
)
def test_closing_question_with_lead_in_or_after_heading_is_removed(body: str) -> None:
    shown = _chunked([body[:40], body[40:], _CARD])
    assert "depend on?" not in shown.split("Practice question:")[0]
    assert shown.endswith("Practice question: What does the resistivity of a wire depend on?")


@pytest.mark.parametrize("line", ["## How a lens works\n\n", "- Is it hot\n", "| What | Why |\n"])
def test_heading_or_list_line_is_not_held_after_its_newline(line: str) -> None:
    practice = PracticeFilter()
    streamed = practice.feed("Light bends.\n\n" + line + "Next")
    assert "Light bends" in streamed and line.strip() in streamed


def test_long_statement_starting_like_a_question_is_released_past_the_cap() -> None:
    practice = PracticeFilter()
    text = "When current flows through a long wire, it heats up " + "and glows " * 15
    assert practice.feed(text).startswith("When current flows")
