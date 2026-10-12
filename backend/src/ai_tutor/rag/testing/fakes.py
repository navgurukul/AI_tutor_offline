from collections.abc import Sequence

from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult


class FakeKnowledgeBase:
    """Returns the same passages for every question, and records what was searched for."""

    def __init__(self, passages: Sequence[Passage] = ()) -> None:
        self.passages = tuple(passages)
        self.queries: list[RetrievalQuery] = []

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        self.queries.append(query)
        return RetrievalResult(self.passages, retrieval_ms=0)
