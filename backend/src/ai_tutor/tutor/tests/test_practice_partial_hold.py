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
