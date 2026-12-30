"""Context building: shortening, the character budget, and resending a passage verbatim.

The rules are the POC's (test_passage_shortening.py, test_followup.py), checked here on
synthetic text so they do not depend on what the sample retrieval returns.
"""

from dataclasses import replace

import pytest

from ai_tutor.rag import Passage
from ai_tutor.tutor.passages import (
    format_excerpts,
    prompt_passages,
    shorten_passage,
    within_budget,
    written_from_elsewhere,
)

FILLER = "The early pages describe several unrelated activities with paper, string and a torch. "
DEFINITION = "This dark part is called the shadow of the object."
LONG = FILLER * 8 + "That part remains dark. " + DEFINITION + " " + FILLER * 3


def passage(text: str, chunk_id: str = "c1", page: int = 7) -> Passage:
    return Passage(
        chunk_id=chunk_id,
        text=text,
        book_id="cbse-2026-g9-science",
        title="Science, Class 9",
        grade=9,
        subject="science",
        chapter="Light",
        heading="Shadows",
        page_start=page,
        page_end=page,
        library="curated",
        distance=0.2,
    )


def test_a_passage_that_fits_comes_back_unchanged() -> None:
    text = "Shadows form\n\nwhere light is blocked."
    assert shorten_passage(text, "What is a shadow?", 600) is text


def test_a_long_passage_is_cut_to_the_limit_around_the_answer_and_says_so() -> None:
    out = shorten_passage(LONG, "What is a shadow?", 300)

    assert len(LONG) > 1000
    assert len(out) <= 300
    assert DEFINITION in out
    assert "That part remains dark." in out  # the sentence the definition leans on
    assert out.startswith("… ")


def test_a_passage_that_matches_nothing_keeps_its_opening() -> None:
    out = shorten_passage(LONG, "Who won the cricket world cup?", 300)

    assert out.startswith("The early pages")
    assert out.endswith(" …")


def test_text_without_full_stops_still_fits() -> None:
    assert len(shorten_passage("x" * 1193, "anything", 600)) <= 600


def test_tiny_limits_are_rejected_before_shortening() -> None:
    with pytest.raises(ValueError, match="passage_max_chars must be at least 7"):
        shorten_passage("x" * 100, "anything", 6)


def test_the_top_passage_is_always_kept_even_over_budget() -> None:
    kept = within_budget([passage("x" * 1500)], "q", budget_chars=1000, reuse={})

    assert len(kept) == 1


def test_the_second_passage_is_cut_to_the_room_left_rather_than_dropped() -> None:
    second = " ".join(f"Sentence {n} about the second topic is here." for n in range(12))
    kept = within_budget(
        [passage("x" * 600, "a"), passage(second, "b", page=8)], "q", budget_chars=800, reuse={}
    )

    assert [p.chunk_id for p in kept] == ["a", "b"]
    assert sum(len(p.text) for p in kept) <= 800


def test_a_passage_too_small_to_be_evidence_is_dropped_rather_than_cut() -> None:
    kept = within_budget(
        [passage("x" * 600, "a"), passage("y" * 400, "b")], "q", budget_chars=650, reuse={}
    )

    assert [p.chunk_id for p in kept] == ["a"]


def test_a_sentence_already_sent_is_not_sent_twice() -> None:
    shared = "The mass per unit volume of a substance is called its density, as a rule. "
    unique = "Ice floats on water, which is the exception worth asking about in class. "
    kept = within_budget(
        [passage(shared + unique, "a"), passage(shared, "b")], "q", budget_chars=1600, reuse={}
    )

    assert [p.chunk_id for p in kept] == ["a"]


def test_a_passage_the_last_turn_sent_goes_out_again_word_for_word() -> None:
    """The prompt cache only covers a follow-up whose prompt starts like the last one."""
    sent_before = "… exactly what the topic question was sent …"

    out = prompt_passages(
        [passage(LONG, "c7")],
        "How can we reduce it?",
        passage_max_chars=600,
        budget_chars=1000,
        reuse={"c7": sent_before},
    )

    assert out[0].text == sent_before


def test_a_reused_passage_is_dropped_rather_than_re_cut() -> None:
    kept = within_budget(
        [passage("x" * 600, "a"), passage("y" * 400, "b")],
        "q",
        budget_chars=800,
        reuse={"b": "y" * 400},
    )

    assert [p.chunk_id for p in kept] == ["a"]


def test_excerpts_are_labelled_with_the_book_heading_and_pages() -> None:
    one_page = passage("Light travels in straight lines.", page=7)
    two_pages = replace(passage("Shadows form behind opaque objects."), page_start=9, page_end=10)

    assert format_excerpts([one_page, two_pages]) == (
        "[1] Science, Class 9 - Shadows - p. 7\nLight travels in straight lines.\n\n"
        "[2] Science, Class 9 - Shadows - pp. 9-10\nShadows form behind opaque objects."
    )


def test_an_answer_is_from_elsewhere_only_when_it_shares_almost_no_words_with_its_pages() -> None:
    answer = (
        "Inertia is the tendency of an object to resist any change in its state of motion, so a "
        "body at rest stays at rest unless an outside force acts on it."
    )
    taught = passage("Objects resist a change in their state of rest or motion unless a force acts.")
    idioms = passage("Our entire class is quaking in its boots. We tell each other not to lose heart.")

    assert not written_from_elsewhere(answer, [taught])
    assert written_from_elsewhere(answer, [idioms])
    assert not written_from_elsewhere(answer, [idioms, taught])  # one page is enough
    assert not written_from_elsewhere("It is 42 newtons.", [idioms])  # too short to tell
    assert not written_from_elsewhere("जड़त्व वस्तु का वह गुण है जो उसकी अवस्था बनाए रखता है।", [idioms])
    assert not written_from_elsewhere(answer, [])
