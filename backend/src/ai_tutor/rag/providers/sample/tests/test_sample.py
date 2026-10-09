"""The sample provider only fakes retrieval, so these check its contract, not its matching."""

from ai_tutor.rag import RetrievalQuery
from ai_tutor.rag.providers.sample import SampleKnowledgeBase, SampleSettings

KNOWLEDGE_BASE = SampleKnowledgeBase(SampleSettings())


async def test_passages_come_back_best_first_with_where_they_are_in_the_book() -> None:
    result = await KNOWLEDGE_BASE.retrieve(RetrievalQuery("What is inertia?", 9, "science"))

    assert 0 < len(result.passages) <= 2
    distances = [passage.distance for passage in result.passages]
    assert distances == sorted(distances)
    for passage in result.passages:
        assert (passage.book_id, passage.title, passage.grade) == (
            "cbse-2026-g9-science",
            "Science, Class 9",
            9,
        )
        assert passage.text and passage.heading and passage.page_start <= passage.page_end


async def test_k_limits_how_many_passages_come_back() -> None:
    one = SampleKnowledgeBase(SampleSettings(k=1))

    result = await one.retrieve(RetrievalQuery("What is inertia?", 9, "science"))

    assert len(result.passages) == 1


async def test_another_class_or_subject_finds_nothing() -> None:
    for grade, subject in [(10, "science"), (9, "mathematics")]:
        result = await KNOWLEDGE_BASE.retrieve(RetrievalQuery("What is inertia?", grade, subject))
        assert result.passages == ()


async def test_a_question_that_shares_no_words_with_the_passages_finds_nothing() -> None:
    result = await KNOWLEDGE_BASE.retrieve(RetrievalQuery("Explain photosynthesis", 9, "science"))

    assert result.passages == ()
