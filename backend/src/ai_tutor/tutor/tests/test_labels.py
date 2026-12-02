import pytest

from ai_tutor.tutor.labels import LabelFilter


def streamed(text: str, size: int) -> tuple[str, LabelFilter]:
    label = LabelFilter()
    out = "".join(label.feed(text[i : i + size]) for i in range(0, len(text), size))
    return out + label.flush(), label


@pytest.mark.parametrize("size", [1, 3, 7, 50, 1000])
def test_a_label_before_the_real_case_is_dropped_and_the_sentence_kept(size: int) -> None:
    """1 Dec 2026: "A real case: in a copper wire carrying 1.5 A…" with the rule said."""
    text = (
        "Drift velocity is small.\n\n"
        "A real case: in a copper wire carrying 1.5 A, it is about 0.1 mm/s.\n\n"
        "**Real-life example:** a torch bulb lights at once."
    )
    out, label = streamed(text, size)
    assert out == (
        "Drift velocity is small.\n\n"
        "In a copper wire carrying 1.5 A, it is about 0.1 mm/s.\n\n"
        "A torch bulb lights at once."
    )
    assert "A real case:" in label.removed


@pytest.mark.parametrize("size", [1, 4, 1000])
def test_text_that_only_mentions_a_real_case_is_left_alone(size: int) -> None:
    text = (
        "This is a real case: the textbook says so.\n"
        "vd = eEτ/m gives the drift velocity.\n"
        "Real numbers help: 6 C in 3 s is 2 A."
    )
    out, label = streamed(text, size)
    assert out == text and label.removed == ""


def test_an_answer_that_cannot_start_a_label_is_not_held_back() -> None:
    label = LabelFilter()
    assert label.feed("Current is") == "Current is"
