"""OpenerFilter: filler openers dropped from a streamed answer, and nothing else."""

import re

import pytest

from ai_tutor.tutor.openers import OpenerFilter


def stream(answer: str, question: str = "What is inertia?", pieces: str = "words") -> str:
    """The answer as the student sees it, fed in whole, word by word or one character at a time."""
    if pieces == "whole":
        chunks = [answer]
    elif pieces == "words":
        chunks = re.findall(r"\s*\S+", answer)
    else:
        chunks = list(answer)
    opener = OpenerFilter(question)
    return "".join(opener.feed(chunk) for chunk in chunks) + opener.flush()


PIECES = ("whole", "words", "chars")


@pytest.mark.parametrize("pieces", PIECES)
@pytest.mark.parametrize(
    ("answer", "shown"),
    [
        ("Great question! Inertia is resistance.", "Inertia is resistance."),
        ("That's a great question! When we talk about inertia...", "When we talk about inertia..."),
        ("What a wonderful question. Atoms are tiny.", "Atoms are tiny."),
        ("Good question, let's see why.", "Let's see why."),
        ("Sure! Here is how it works.", "Here is how it works."),
        ("Of course! A molecule is a group of atoms.", "A molecule is a group of atoms."),
        ("Hello! Great question! Light bends.", "Light bends."),
        ("Excellent question!\n\nThe heart has four chambers.", "The heart has four chambers."),
    ],
)
def test_filler_openers_are_dropped(answer: str, shown: str, pieces: str) -> None:
    assert stream(answer, pieces=pieces) == shown


@pytest.mark.parametrize("pieces", PIECES)
@pytest.mark.parametrize(
    "answer",
    [
        "Inertia is the tendency of an object to keep doing what it is already doing.",
        "Think of an atom as a single brick.",
        "What happens is that the coin stays at rest.",
        "Great Britain is an island, but that is not in your science book.",
        "Good conductors let current flow easily.",
        "Sure enough, the coin falls into the glass.",
        "V = IR, so the potential difference is 5 V.",
        "**Inertia** is resistance to change.",
    ],
)
def test_an_answer_that_starts_with_its_content_is_left_alone(answer: str, pieces: str) -> None:
    assert stream(answer, pieces=pieces) == answer


def test_a_greeting_answering_a_greeting_is_kept() -> None:
    assert stream("Hello! I am doing well. What shall we learn today?", question="Hi") == (
        "Hello! I am doing well. What shall we learn today?"
    )


def test_a_greeting_answering_a_question_is_dropped() -> None:
    assert stream("Hello! Inertia is resistance.", question="What is inertia?") == (
        "Inertia is resistance."
    )


def test_an_answer_that_is_only_filler_is_shown_empty() -> None:
    assert stream("Great question!") == ""


def test_the_first_word_of_a_plain_answer_is_not_held_back() -> None:
    opener = OpenerFilter("What is inertia?")

    assert opener.feed("Inertia") == ""  # the word may not be finished
    assert opener.feed(" is") == "Inertia is"
    assert opener.feed(" resistance.") == " resistance."


def test_it_says_what_it_dropped() -> None:
    opener = OpenerFilter("What is inertia?")
    opener.feed("Great question! Inertia")
    opener.flush()

    assert opener.removed == "Great question! "


@pytest.mark.parametrize(
    "verdict",
    ["You are absolutely correct! ", "You're right! ", "That's right. ", "Correct! ",
     "Not quite. ", "Well done! ", "Exactly right! "],
)
def test_after_an_offline_quiz_a_verdict_on_an_unseen_answer_is_dropped(verdict: str) -> None:
    """Issue #89: the model never sees the student's answer, so any verdict is made up."""
    rest = "When light enters water, it bends towards the normal."
    opener = OpenerFilter("towards the normal", verdicts=True)

    assert opener.feed(verdict + rest) + opener.flush() == rest


def test_without_verdicts_a_verdict_opener_is_kept() -> None:
    text = "You are absolutely correct! Light bends."
    opener = OpenerFilter("towards the normal")

    assert opener.feed(text) + opener.flush() == text


def test_a_sentence_that_starts_like_a_verdict_is_kept() -> None:
    text = "That is why the pencil looks bent."
    opener = OpenerFilter("am I right?", verdicts=True)

    assert opener.feed(text) + opener.flush() == text
