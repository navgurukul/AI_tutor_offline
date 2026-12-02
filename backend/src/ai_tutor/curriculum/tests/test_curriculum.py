"""The chapter packs: every passage of a covered chapter has its concept, a question's own words
name it, and the model explains from the concept's reviewed notes."""

import json
from pathlib import Path

from ai_tutor.curriculum import DEFAULT_DIR, Curriculum, teaching_notes
from ai_tutor.rag.ports import Passage

CURRICULUM = Curriculum.load()
BOOK = "cbse-2026-g9-science-iesc109"


def page(heading: str, number: int, book: str = BOOK) -> Passage:
    return Passage(
        "c1", "text", book, "Science, Class 9", 9, "science", "Force and Laws of Motion",
        heading, number, number, "student", 0.2,
    )


def test_every_pack_loads_with_its_concepts_in_order() -> None:
    packs = list(Path(DEFAULT_DIR).glob("**/*.json"))

    assert len(CURRICULUM.chapters) == len(packs) >= 1
    chapter = CURRICULUM.for_class(9)[0]
    assert chapter.name == "Force and Laws of Motion"
    assert [c.order for c in chapter.concepts] == list(range(len(chapter.concepts)))
    assert not chapter.reviewed  # a draft until a teacher has reviewed it


def concept_id(heading: str, number: int) -> str | None:
    concept = CURRICULUM.concept_of([page(heading, number)])
    return concept.concept_id if concept else None


def test_a_passage_has_the_concept_of_its_heading_and_page() -> None:
    assert concept_id("Third Law of Motion", 122) == "third-law"
    # The same heading on two pages can be two concepts: the book's inertia passage is still
    # headed "First Law of Motion".
    assert concept_id("First Law of Motion", 116) == "first-law"
    assert concept_id("First Law of Motion", 118) == "inertia-and-mass"


def test_a_questions_own_words_name_its_concept_before_its_pages() -> None:
    asked = CURRICULUM.concept_asked(
        "A horse pulls a cart and the cart pulls the horse back. How do they move?", 9
    )

    assert asked is not None and asked.concept_id == "third-law"
    assert CURRICULUM.concept_asked("What is photosynthesis?", 9) is None
    assert CURRICULUM.concept_asked("What is momentum?", 8) is None  # not Class 8's chapter


def test_a_passage_of_another_book_has_no_concept() -> None:
    assert CURRICULUM.concept_of([page("Third Law of Motion", 122, "another-book")]) is None


def test_the_notes_use_the_students_interest_when_the_pack_has_one() -> None:
    concept = CURRICULUM.concept("third-law")
    assert concept is not None

    with_interest = teaching_notes(concept, ["football"])
    without = teaching_notes(concept, ["chess"])

    assert "kick a ball" in with_interest
    assert concept.example in without
    assert "never cancel" in with_interest  # the reviewed correction of the misconception


def test_every_pack_is_valid_json_with_the_fields_the_app_reads() -> None:
    for path in Path(DEFAULT_DIR).glob("**/*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for concept in data["concepts"]:
            assert concept["match"] and concept["keywords"], (path.name, concept["id"])
            assert concept["explanation"] and concept["misconceptions"], concept["id"]
            assert "practice" not in concept  # the model asks practice questions
