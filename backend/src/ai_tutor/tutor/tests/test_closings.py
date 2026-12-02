"""A closing offer that repeats the previous reply's is dropped; nothing else is touched."""

import pytest

from ai_tutor.tutor.closings import ClosingFilter, closing_question, same_offer

COOKING = (
    "Derived units are dishes made from the base units.\n\n"
    "Would you like to see how one derived unit, like the newton, is built from the base units?"
)
FOOTBALL_OFFER = (
    "Would you like to try building one derived unit, like the newton, from the base units?"
)


def _streamed(previous: str | None, text: str, size: int) -> tuple[str, str]:
    closing = ClosingFilter(previous)
    out = "".join(closing.feed(text[i : i + size]) for i in range(0, len(text), size))
    return out + closing.flush(), closing.removed


@pytest.mark.parametrize("size", [1, 3, 7, 40, 1000])
def test_the_same_offer_in_other_words_is_dropped_however_it_streams(size: int) -> None:
    text = "The goalposts stay fixed.\n\n3. So units stay fixed.\n\n" + FOOTBALL_OFFER
    shown, removed = _streamed(COOKING, text, size)
    assert shown == "The goalposts stay fixed.\n\n3. So units stay fixed."
    assert removed == FOOTBALL_OFFER


@pytest.mark.parametrize(
    "text",
    [
        # A different offer.
        "Units stay fixed.\n\nWould you like an example from kabaddi instead?",
        # The same offer, but not the last sentence.
        f"Units stay fixed. {FOOTBALL_OFFER} First, recall that force is mass times acceleration.",
        # No offer: an ending that is not a question.
        "Units stay fixed, and every country uses them.",
        # A question that is not an offer.
        "Units stay fixed. Which unit is the newton built from?",
    ],
)
def test_any_other_answer_is_left_exactly_as_it_is(text: str) -> None:
    for size in (1, 5, 1000):
        assert _streamed(COOKING, text, size) == (text, "")


def test_without_a_previous_offer_nothing_is_held_back() -> None:
    closing = ClosingFilter("Inertia resists change.")
    assert closing.feed("Would you like") == "Would you like"
    assert ClosingFilter(None).feed("Would you") == "Would you"


def test_short_offers_are_compared_by_what_they_offer() -> None:
    assert not same_offer("Would you like another example?", "Would you like to try one?")
    assert same_offer("Would you like another example?", "would you like another example?")
    assert closing_question(COOKING) is not None
    assert closing_question("Practice question: Which is heavier?") is None
