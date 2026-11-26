from collections.abc import Mapping, Sequence

from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult


class FakeKnowledgeBase:
    """Returns the same passages for every question, and records what was searched for.
    `taught`: the curriculum words each class's books use, by class."""

    def __init__(
        self, passages: Sequence[Passage] = (), taught: Mapping[int, set[str]] | None = None
    ) -> None:
        self.passages = tuple(passages)
        self.taught = dict(taught or {})
        self.queries: list[RetrievalQuery] = []

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        self.queries.append(query)
        return RetrievalResult(self.passages, retrieval_ms=0)

    async def curriculum_words(self, grade: int) -> frozenset[str]:
        return frozenset(self.taught.get(grade, ()))
