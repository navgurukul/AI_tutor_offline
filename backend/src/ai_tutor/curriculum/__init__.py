"""The curriculum: chapters broken into concepts, with reviewed teaching notes.

A chapter pack (content/curriculum/<class-subject>/<chapter>.json) is written ahead of time
from the textbook and reviewed by a teacher. It says, for each concept of the chapter: what to
teach (an explanation, the common mistakes and their corrections, examples for the student's
interests), the phrases students use for it, and the textbook pages it covers.

At run time nothing here is guessed by a model. A turn's concept comes from the question's own
words, or else from the textbook pages it was answered from, and the tutor's model is given the
concept's reviewed notes to explain from. Practice questions are not here: the model asks them,
for every chapter alike (tutor/practice.py), so no chapter needs one written.
"""

import json
import logging
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_tutor.rag.ports import Passage

logger = logging.getLogger(__name__)

_REPO = Path(__file__).resolve().parents[4]
DEFAULT_DIR = _REPO / "content" / "curriculum"


@dataclass(frozen=True)
class Concept:
    concept_id: str
    chapter_id: str
    order: int  # its place in the chapter, from 0
    name: str
    objective: str
    explanation: str
    example: str
    interest_examples: dict[str, str]
    misconceptions: tuple[tuple[str, str], ...]  # (wrong, right)
    match: tuple[tuple[str, int, int], ...]  # (heading, first page, last page)
    # Phrases a student uses for it ("pushes back", "action and reaction"): a question's own
    # words point to its concept better than the page the search ranked first.
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class Chapter:
    chapter_id: str
    class_level: int
    subject: str
    name: str
    book_id: str
    reviewed: bool  # False while a teacher has not reviewed it
    concepts: tuple[Concept, ...] = field(default_factory=tuple)


class Curriculum:
    """Every chapter pack found, by chapter and by concept."""

    def __init__(self, chapters: Iterable[Chapter] = ()) -> None:
        self.chapters = tuple(chapters)
        self._concepts = {c.concept_id: c for ch in self.chapters for c in ch.concepts}

    @classmethod
    def load(cls, folder: Path | None = None) -> "Curriculum":
        """Every *.json pack under `folder` (AITUTOR_CURRICULUM_DIR, default
        content/curriculum). A pack that cannot be read is logged and left out."""
        root = folder or Path(os.environ.get("AITUTOR_CURRICULUM_DIR", DEFAULT_DIR))
        chapters = []
        for path in sorted(root.glob("**/*.json")) if root.is_dir() else []:
            try:
                chapters.append(_chapter(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.warning("Curriculum pack %s left out: %s", path, error)
        return cls(chapters)

    def concept(self, concept_id: str) -> Concept | None:
        return self._concepts.get(concept_id)

    def for_class(self, class_level: int) -> list[Chapter]:
        return [ch for ch in self.chapters if ch.class_level == class_level]

    def concept_of(self, passages: Sequence[Passage]) -> Concept | None:
        """The concept of the first passage that belongs to one: the best page decides."""
        for passage in passages:
            for chapter in self.chapters:
                if passage.book_id != chapter.book_id or passage.chapter != chapter.name:
                    continue
                for concept in chapter.concepts:
                    if any(
                        passage.heading == heading and first <= passage.page_start <= last
                        for heading, first, last in concept.match
                    ):
                        return concept
        return None

    def concept_asked(self, question: str, class_level: int) -> Concept | None:
        """The concept the question's own words name best, for the student's class; None when
        they name none. Longer phrases count more: "action and reaction" over "reaction"."""
        text = f" {' '.join(re.findall(r'[a-z0-9=]+', question.lower()))} "
        best: tuple[int, int, Concept] | None = None
        for chapter in self.for_class(class_level):
            for concept in chapter.concepts:
                score = sum(
                    len(phrase.split())
                    for phrase in concept.keywords
                    if f" {' '.join(re.findall(r'[a-z0-9=]+', phrase.lower()))} " in text
                )
                if score and (best is None or score > best[0]):
                    best = (score, -concept.order, concept)
        return None if best is None else best[2]


def teaching_notes(concept: Concept, interests: Sequence[str]) -> str:
    """The concept's reviewed notes, as the tutor's model reads them."""
    example = next(
        (concept.interest_examples[i.lower()] for i in interests
         if i.lower() in concept.interest_examples),
        concept.example,
    )
    lines = [
        f"Concept: {concept.name}. Goal: {concept.objective}",
        f"Explanation: {concept.explanation}",
        *(f"Common mistake: {wrong} Correct: {right}" for wrong, right in concept.misconceptions),
        f"Example: {example}",
    ]
    return "\n".join(lines)


def _chapter(data: dict[str, Any]) -> Chapter:
    chapter_id = str(data["id"])
    concepts = []
    for order, raw in enumerate(_list(data["concepts"])):
        concept_id = str(raw["id"])
        concepts.append(
            Concept(
                concept_id=concept_id,
                chapter_id=chapter_id,
                order=order,
                name=str(raw["name"]),
                objective=str(raw["objective"]),
                explanation=str(raw["explanation"]),
                example=str(raw["example"]),
                interest_examples={
                    str(k).lower(): str(v)
                    for k, v in dict(raw.get("interest_examples", {})).items()
                },
                misconceptions=tuple(
                    (str(m["wrong"]), str(m["right"])) for m in _list(raw.get("misconceptions", []))
                ),
                match=tuple(
                    (str(m["heading"]), int(m["pages"][0]), int(m["pages"][1]))
                    for m in _list(raw["match"])
                ),
                keywords=tuple(str(k) for k in raw.get("keywords", [])),
            )
        )
    return Chapter(
        chapter_id=chapter_id,
        class_level=int(str(data["class"])),
        subject=str(data["subject"]),
        name=str(data["chapter"]),
        book_id=str(data["book_id"]),
        reviewed=not str(data.get("status", "")).startswith("draft"),
        concepts=tuple(concepts),
    )


def _list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise TypeError("expected a list")
    return value
