"""Which questions are follow-ups, and which earlier question one is about."""

import pytest

from ai_tutor.tutor.followups import is_follow_up, names_no_topic, topic_question


@pytest.mark.parametrize(
    "question",
    [
        "Can you explain this simpler?",
        "Explain it again",
        "Give me an example",
        "Tell me more",
        "How is it related to mass?",
        "Why does that happen?",
    ],
)
def test_a_question_that_names_no_topic_or_points_back_is_a_follow_up(question: str) -> None:
    assert is_follow_up(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is inertia?",
        "Explain photosynthesis",
        "Who was Ashoka?",
        "What is the second law of motion?",
        "Explain the causes of the French Revolution in detail",
    ],
)
def test_a_question_that_names_its_topic_is_not(question: str) -> None:
    assert not is_follow_up(question)


def test_the_topic_is_the_latest_question_that_is_not_a_follow_up() -> None:
    earlier = ["Who was Ashoka?", "What is inertia?", "Give me an example", "Explain it again"]
    assert topic_question(earlier) == 1
    assert topic_question(["Tell me more"]) is None


@pytest.mark.parametrize("question", ["Can you explain this simpler?", "Tell me more", "Explain"])
def test_a_question_of_only_asking_words_names_no_topic(question: str) -> None:
    assert names_no_topic(question)


@pytest.mark.parametrize("question", ["How is it related to mass?", "hgfhgfh", "What is inertia?"])
def test_a_question_with_a_word_of_its_own_names_a_topic(question: str) -> None:
    assert not names_no_topic(question)
