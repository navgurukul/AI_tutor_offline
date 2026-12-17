import pytest

from ai_tutor.tutor.quiz_topic import NO_TOPIC, UNREADABLE, named_topic


@pytest.mark.parametrize(
    ("request_", "topic"),
    [
        # Issue #98: each fell back to the chat's last topic.
        ("Quiz me on Ohm's law", "ohm's law"),
        ("Quiz me on acids, bases and salts", "acids, bases and salts"),
        ("test me on newton's 2nd law", "newton's 2nd law"),
        ("Can you test my understanding of refraction?", "refraction"),
        # Review of #92: "about photosynthesis in detail".
        ("Quiz me on photosynthesis in detail", "photosynthesis"),
        ("Quiz me on metals", "metals"),
        ("Quiz me on the laws of motion", "laws of motion"),
        ("Quiz me on Newton's laws of motion, please!", "newton's laws of motion"),
        ("Quiz me on Ohm’s law please", "ohm's law"),  # a phone's apostrophe
        ("Check if I understood refraction of light.", "refraction of light"),
        ("Give me 3 practice questions on refraction of light", "refraction of light"),
        ("Ask me a question about the structure of the atom", "structure of the atom"),
        (
            "Make a quiz on magnetic effects of electric current",
            "magnetic effects of electric current",
        ),
        ("Quiz me on carbon & its compounds", "carbon & its compounds"),
        ("Quiz me on 9.3 refraction of light", "refraction of light"),
        ("Quiz me on the topic of refraction", "refraction"),
        ("Quiz me on प्रकाश", "प्रकाश"),
        # What comes around the topic is not part of it.
        ("Quiz me about light from chapter 10", "light"),
        ("Quiz me from chapter 10 on light", "light"),
        ("Test me on the human eye for my exams", "human eye"),
        ("Quiz me on refraction, I have a test tomorrow", "refraction"),
        ("Quiz me on light and then explain the answers", "light"),
        ("Quiz me on light. I have a test tomorrow.", "light"),
        ("I'm tired of reading, quiz me on light", "light"),
        ("Quizz me on Ohm's law", "ohm's law"),  # misspelt
        # Issue #105: the chapter is not the topic; a list and a hyphen stay in it.
        ("Quiz me on the whole chapter of light", "light"),
        ("Quiz me on the full chapter on electricity", "electricity"),
        ("Quiz me on the complete chapter of carbon and its compounds", "carbon and its compounds"),
        ("Quiz me on the whole chapter of life processes in detail", "life processes"),
        ("Test my understanding of acids, bases and salts", "acids, bases and salts"),
        (
            "Can you test my understanding of refraction, reflection and dispersion?",
            "refraction, reflection and dispersion",
        ),
        (
            "Test my understanding of non-renewable sources of energy",
            "non-renewable sources of energy",
        ),
        ("Check if I understood refraction correctly", "refraction"),
        ("Check if I understood the chapter on light properly", "light"),
        ("Quiz me on light, is that ok?", "light"),
        ("Test me on the right hand thumb rule", "right hand thumb rule"),
        # Review of #109: "well" and "right" say how well only after "understood".
        ("Quiz me on tube well", "tube well"),
        ("Quiz me on the well", "well"),
        ("Quiz me on the right angle", "right angle"),
        ("Check if I understood refraction well", "refraction"),
        ("Check if I understood refraction right", "refraction"),
        ("Check if I understood refraction well enough", "refraction"),
        (
            "Test my understanding of mitosis, meiosis, and cell division",
            "mitosis, meiosis, and cell division",
        ),
        ("Check if I learnt tube well properly", "tube well"),
        ("Check if I learnt tube well", "tube well"),
        ("Check if I have learned the right hand thumb rule", "right hand thumb rule"),
        ("Quiz us on light", "light"),
        ("Who can quiz me on electricity?", "electricity"),
    ],
)
def test_the_topic_the_student_names(request_: str, topic: str) -> None:
    assert named_topic(request_) == topic


@pytest.mark.parametrize(
    "request_",
    [
        "Quiz me.",
        "Another question please",
        "Can you provide me some question for that?",
        "Quiz me on this",
        "Quiz me on it please",
        "Make a quiz on this",
        "Quiz me on what we just studied",
        "Quiz me on the chapter",
        "Quiz me on the whole chapter",
        "Check if I understood",
        # Issue #105: how well, not what.
        "Check if I understood correctly.",
        "Check if I have understood properly?",
        "Check if I understood well",
        "Check if I understood right",
        "Check if I understood it correctly",
        "Quiz me on the entire lesson",
        "Quiz me on today's lesson",
    ],
)
def test_no_topic_named_or_the_lesson_open(request_: str) -> None:
    """The reply may name what the chat's last answer was about."""
    assert named_topic(request_) is NO_TOPIC


@pytest.mark.parametrize(
    "request_",
    [
        # Review of #92: "Ask me anything about textbook".
        "Quiz me from the textbook",
        "Quiz me from the book",
        "Quiz me on chapter 5",
        "Quiz me on everything",
        "Quiz me on the previous chapter",
        "Quiz me on science",
        "Quiz me on 2nd law",
        "Quiz me on light; I mean refraction",
        "Quiz me on a very long topic name that goes on and on and on forever here",
    ],
)
def test_a_named_topic_the_line_cannot_repeat(request_: str) -> None:
    """Named, but not readable: the reply stays general, never naming an older topic (#98)."""
    assert named_topic(request_) == UNREADABLE
