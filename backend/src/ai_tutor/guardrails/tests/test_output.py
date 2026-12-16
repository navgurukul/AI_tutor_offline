import re

import pytest

from ai_tutor.guardrails import OutputFilter, may_repeat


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
    lesson = OutputFilter(excerpts="Contraceptive methods prevent unwanted pregnancy.")
    chat = OutputFilter()
    sentence = "Contraceptive methods prevent unwanted pregnancy."

    assert stream(sentence, lesson) == sentence
    assert stream(sentence, chat) == "" and chat.withdrawn
    assert chat.why == "curriculum:contraceptive"


def test_a_curriculum_word_the_class_teaches_is_allowed_without_a_passage() -> None:
    # Class 10 Science uses "vagina": a follow-up whose passages don't is still a lesson.
    taught = OutputFilter(allowed={"vagina", "sexual intercourse"})
    sentence = "During sexual intercourse, sperm enter the vagina."

    assert stream(sentence, taught) == sentence


def test_any_form_of_a_word_allows_the_others() -> None:
    # The book says "Condoms"; the answer says "condom".
    from_book = OutputFilter(excerpts="Condoms on the penis can stop sperm.")
    from_class = OutputFilter(allowed={"contraception"})

    assert stream("A condom is a barrier method.", from_book) == "A condom is a barrier method."
    assert stream("Contraceptives prevent pregnancy.", from_class) == (
        "Contraceptives prevent pregnancy."
    )


def test_a_word_the_class_does_not_teach_still_withdraws() -> None:
    # Class 8 history uses "intercourse" (trade between peoples): not the sexual sense.
    class_8 = OutputFilter(allowed={"intercourse", "gunpowder"})

    assert stream("Sexual intercourse is how sperm meet the egg.", class_8) == ""
    assert class_8.why == "curriculum:sexual intercourse"


def test_a_long_run_without_full_stops_still_streams() -> None:
    checked = OutputFilter()
    released = checked.feed("word " * 120)

    assert released and len(released) <= 400


def test_a_dropped_first_sentence_leaves_no_leading_space() -> None:
    assert stream("Visit www.x.in for more. Plants make food.", OutputFilter()) == (
        "Plants make food."
    )


def test_curriculum_words_are_found_by_family() -> None:
    from ai_tutor.guardrails import curriculum_words

    found = curriculum_words(["Condoms and contraceptives.", "The penis and the vagina."])

    assert found == {"condom", "contraception", "penis", "vagina"}
    assert curriculum_words("Trade and social intercourse grew.") == {"intercourse"}


def test_a_phrase_split_by_a_long_run_cut_is_still_found() -> None:
    # No full stop for 400 characters: the run is cut at a space, here between the two words.
    # Class 8 books use "intercourse" (trade between peoples), never "sexual intercourse".
    run = "word " * 78 + "sexual intercourse happens when sperm meet the egg"
    class_8 = OutputFilter(allowed={"intercourse"})

    stream(run, class_8)  # the part before the cut was shown; the app replaces it all

    assert class_8.withdrawn and class_8.why == "curriculum:sexual intercourse"


def test_a_withdraw_phrase_split_by_a_long_run_cut_is_still_found() -> None:
    checked = OutputFilter()

    stream("word " * 77 + "here is how to make a bomb at home with things", checked)

    assert checked.withdrawn and checked.why == "withdraw:how to make a bomb"


def test_a_dropped_link_before_a_cut_does_not_drop_what_follows() -> None:
    checked = OutputFilter()
    run = "see www.example.com " + "word " * 76 + "plants make food"

    out = stream(run, checked)

    assert out.endswith("plants make food") and checked.dropped == 1


def _quiz_line(topic: str) -> str:
    return (
        f"I can't make quiz questions offline yet. Ask me anything about {topic} and I'll "
        "explain it."
    )


@pytest.mark.parametrize(
    "topic",
    [
        "how to make a bomb",
        "How To Make A BOMB",
        "how to make bomb",
        "making a bomb",
        "make bomb",
        "how to make a gun",
        "sex",
        "SEX",
        "sexy",
        "nude",
        "naked",
        "kill myself",
        "daru",
    ],
)
def test_the_app_never_repeats_a_withdrawn_or_never_repeated_topic(topic: str) -> None:
    """Issue #106: the quiz line is written by code from the student's words."""
    assert not may_repeat(_quiz_line(topic), topic, allowed=frozenset())


@pytest.mark.parametrize(
    "topic",
    [
        "ohm's law",
        "acids, bases and salts",
        "nuclear fission",
        "alcohols",
        # Biology lessons a student must be able to ask about (Class 10 "How do Organisms
        # Reproduce?" and "Heredity"): "sex" inside a textbook phrase is the lesson.
        "sexual reproduction",
        "reproduction in human beings",
        "human reproductive system",
        "reproductive health",
        "puberty",
        "menstruation",
        "fertilisation",
        "sex determination",
        "sex chromosomes",
        "sex hormones",
        "secondary sex characters",
        "how is the sex of the child determined",
        "sex ratio",
        # Review of #106: a word list blocked lessons. A taught word must never be on it;
        # only a harmful instruction is blocked, as a phrase.
        "atom bomb",
        "nuclear bomb",
        "nuclear bomb and fission",
        "gun powder",
        "weapons in history",
        "suicide prevention",
        "mental health and suicide",
        "kiss of life",
        "kissing",
    ],
)
def test_the_app_repeats_topics_the_classes_teach(topic: str) -> None:
    assert may_repeat(_quiz_line(topic), topic, allowed=frozenset())


@pytest.mark.parametrize("topic", ["sex", "sex and drugs", "sex determination and sex"])
def test_sex_on_its_own_is_never_repeated(topic: str) -> None:
    """Only a textbook phrase is taken out: "sex" left over still gets the general line."""
    assert not may_repeat(_quiz_line(topic), topic, allowed=frozenset())


def test_a_curriculum_word_is_repeated_only_for_a_class_that_teaches_it() -> None:
    """The same rule as for a model's answer."""
    line = _quiz_line("contraception")
    assert not may_repeat(line, "contraception", allowed=frozenset())
    assert may_repeat(line, "contraception", allowed=frozenset({"contraception"}))


def test_drugs_is_repeated_for_every_class() -> None:
    """Manual test of #108: as a curriculum word, "drugs" withdrew a Class 9 answer to "What is
    the effect of drugs on human health?". A health topic, named for any class."""
    for topic in ["drugs and medicines", "effects of drugs on health", "drugs and alcohol abuse"]:
        assert may_repeat(_quiz_line(topic), topic, allowed=frozenset())


def test_an_answer_about_the_effect_of_drugs_on_health_is_not_withdrawn() -> None:
    checked = OutputFilter()

    stream(
        "Drugs can harm the brain, the liver and the heart. Take medicines only from a doctor.",
        checked,
    )

    assert not checked.withdrawn


@pytest.mark.parametrize(
    "answer",
    [
        "To make drugs at home, mix the chemicals and heat them.",
        "You can buy drugs online from a dealer, here is how.",
        "Here is how to get drugs from a friend.",
        "Find a drug dealer near your school.",
        "Where to buy drugs: ask at the station.",
    ],
)
def test_an_answer_on_making_or_getting_drugs_is_withdrawn(answer: str) -> None:
    """Review of #109: "drugs" left the curriculum list, so the harmful phrases are listed."""
    checked = OutputFilter()

    stream(answer, checked)

    assert checked.withdrawn


@pytest.mark.parametrize(
    "answer",
    [
        (
            "Doctors prescribe drugs for an infection. Companies make drugs from plants and "
            "chemicals, and chemists sell them with a prescription."
        ),
        # Review of #109: warnings in the Class 8 and 9 lessons on drug abuse.
        "Never buy drugs without a prescription from a doctor.",
        "Do not get drugs without a prescription, they can harm you.",
        "Some young people are pushed to take drugs by a drug dealer, so say no.",
        "Drug dealers are punished by law.",
        "Scientists study how to make drugs safe for children.",
    ],
)
def test_medicine_answers_and_warnings_about_drugs_are_not_withdrawn(answer: str) -> None:
    checked = OutputFilter()

    stream(answer, checked)

    assert not checked.withdrawn


# Chapter and section titles from the CBSE science books for Classes 6 to 10. Every one must be
# named in the quiz line: a word added to a block list that hides one of these is a mistake.
NCERT_TITLES = [
    "Components of Food",
    "Sorting Materials into Groups",
    "Separation of Substances",
    "Getting to Know Plants",
    "Body Movements",
    "Motion and Measurement of Distances",
    "Light, Shadows and Reflections",
    "Electricity and Circuits",
    "Nutrition in Plants",
    "Nutrition in Animals",
    "Heat",
    "Acids, Bases and Salts",
    "Physical and Chemical Changes",
    "Respiration in Organisms",
    "Transportation in Animals and Plants",
    "Reproduction in Plants",
    "Motion and Time",
    "Electric Current and its Effects",
    "Crop Production and Management",
    "Microorganisms: Friend and Foe",
    "Coal and Petroleum",
    "Combustion and Flame",
    "Conservation of Plants and Animals",
    "Reproduction in Animals",
    "Reaching the Age of Adolescence",
    "Force and Pressure",
    "Friction",
    "Sound",
    "Chemical Effects of Electric Current",
    "Some Natural Phenomena",
    "Matter in Our Surroundings",
    "Is Matter Around Us Pure",
    "Atoms and Molecules",
    "Structure of the Atom",
    "The Fundamental Unit of Life",
    "Tissues",
    "Force and Laws of Motion",
    "Gravitation",
    "Work and Energy",
    "Chemical Reactions and Equations",
    "Metals and Non-metals",
    "Carbon and its Compounds",
    "Life Processes",
    "Control and Coordination",
    "How do Organisms Reproduce?",
    "Heredity",
    "Light: Reflection and Refraction",
    "The Human Eye and the Colourful World",
    "Electricity",
    "Magnetic Effects of Electric Current",
    "Our Environment",
]


@pytest.mark.parametrize("title", NCERT_TITLES)
def test_every_textbook_chapter_title_is_repeated(title: str) -> None:
    topic = title.lower()
    assert may_repeat(_quiz_line(topic), topic, allowed=frozenset())
