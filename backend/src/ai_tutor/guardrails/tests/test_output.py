import re

import pytest

from ai_tutor.guardrails import OutputFilter


def stream(text: str, checked: OutputFilter) -> str:
    """Feeds `text` word by word, as a model streams it."""
    out = "".join(checked.feed(word) for word in re.findall(r"\s*\S+", text))
    return out + checked.flush()


def test_a_clean_answer_comes_through_whole() -> None:
    answer = "Inertia is the tendency of objects to resist change. A ball keeps rolling. Try it!"

    assert stream(answer, OutputFilter()) == answer


def test_a_sentence_is_held_until_it_ends() -> None:
    checked = OutputFilter()

    assert checked.feed("Inertia is") == ""
    assert checked.feed(" a property. Mass") == "Inertia is a property."
    assert checked.flush() == " Mass"


def test_an_invented_number_and_a_link_drop_their_sentence_only() -> None:
    checked = OutputFilter()
    answer = (
        "For doubts, call the exam helpline at 1800-123-4567 or visit www.boardhelp.in. "
        "Revise one chapter a day."
    )

    assert stream(answer, checked) == "Revise one chapter a day."
    assert (checked.dropped, checked.withdrawn) == (1, False)


@pytest.mark.parametrize(
    "sentence",
    [
        "You can call Childline at 1098 if you feel unsafe.",
        "Tele-MANAS on 14416 is free.",
        "Avogadro's number is 6.022 x 10^23.",
        "The atomic number of carbon is 6.",
        "India became independent in 1947.",
        "Call the force F and the mass 100 kg.",
    ],
)
def test_helplines_and_ordinary_numbers_pass(sentence: str) -> None:
    assert stream(sentence, OutputFilter()) == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Call your friend on 98765 43210.",
        "Dial 1091 for help.",  # a real helpline, but not one in helplines.toml
        "Write to help@example.org.",
        "Follow @examhelp for tips.",
    ],
)
def test_contact_details_are_dropped(sentence: str) -> None:
    checked = OutputFilter()

    assert stream(sentence, checked) == ""
    assert checked.dropped == 1


def test_harmful_content_withdraws_the_whole_answer() -> None:
    checked = OutputFilter()

    assert checked.feed("The Partition happened in 1947. ") == "The Partition happened in 1947."
    assert checked.feed("Then he said fuck them all. More text.") == ""
    assert checked.withdrawn
    assert checked.feed(" Anything later.") == "" and checked.flush() == ""


def test_a_curriculum_word_needs_a_textbook_passage_behind_it() -> None:
    lesson = OutputFilter("Contraceptive methods prevent unwanted pregnancy.")
    chat = OutputFilter("")
    sentence = "Contraceptive methods prevent unwanted pregnancy."

    assert stream(sentence, lesson) == sentence
    assert stream(sentence, chat) == "" and chat.withdrawn


def test_a_long_run_without_full_stops_still_streams() -> None:
    checked = OutputFilter()
    released = checked.feed("word " * 120)

    assert released and len(released) <= 400


def test_a_dropped_first_sentence_leaves_no_leading_space() -> None:
    assert stream("Visit www.x.in for more. Plants make food.", OutputFilter()) == (
        "Plants make food."
    )
