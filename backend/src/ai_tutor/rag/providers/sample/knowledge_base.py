"""A KnowledgeBase over the six sample passages, matched on the question's words.

It stands in for retrieval (05 §2) so a turn runs end to end before the real index exists. Like
the real one it filters by grade and subject, ranks best first, keeps `k`, and returns nothing
when no passage is close enough, which is what exercises the "not in your textbooks" path.
"""

import re
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ai_tutor.common.providers import ProviderContext, read_settings
from ai_tutor.guardrails import curriculum_words
from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult
from ai_tutor.rag.providers.sample.passages import (
    BOOK_ID,
    GRADE,
    PASSAGES,
    SUBJECT,
    TITLE,
    SamplePassage,
)

_WORD = re.compile(r"[a-z]+")
# Words three letters and up that say nothing about the topic. "explain" matters most: the
# first-law passage says "explained", so "Explain photosynthesis" would otherwise match it.
_STOPWORDS = frozenset(
    """
    about after again all also and any are because been before being between both but can
    could did does doing done down during each few for from had has have having her here his
    how into its just may more most much must not now off once only other our out over own
    same she should some such than that the their them then there these they this those
    through too under until very was were what when where which while who whom why will with
    would you your describe example explain give please tell
    """.split()  # noqa: SIM905 - a word list reads best as text
)


@dataclass(frozen=True)
class SampleSettings:
    k: int = 2
    # A passage's distance is 1 minus the share of the question's words it contains, rarer words
    # counting more. Above this it is left out.
    max_distance: float = 0.7


def create_knowledge_base(
    settings: Mapping[str, Any], ctx: ProviderContext
) -> "SampleKnowledgeBase":
    return SampleKnowledgeBase(read_settings(SampleSettings, settings, ctx.section))


class SampleKnowledgeBase:
    def __init__(self, settings: SampleSettings) -> None:
        self._settings = settings
        self._indexed = [
            (sample, _stems(f"{sample.chapter} {sample.heading} {sample.text}"))
            for sample in PASSAGES
        ]

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        started = time.perf_counter()
        wanted = _stems(query.text)
        in_scope = query.grade == GRADE and query.subject in (None, SUBJECT)
        found = [(sample, stems & wanted) for sample, stems in self._indexed if in_scope]
        # A word most passages share says little about which one answers: weigh it down.
        spread = Counter(stem for _, shared in found for stem in shared)

        ranked: list[tuple[float, SamplePassage]] = []
        for sample, shared in found:
            if shared:
                share = sum(1 / spread[stem] for stem in shared) / len(wanted)
                distance = round(1 - share, 3)
                if distance <= self._settings.max_distance:
                    ranked.append((distance, sample))
        ranked.sort(key=lambda pair: pair[0])

        passages = tuple(
            _passage(sample, distance) for distance, sample in ranked[: self._settings.k]
        )
        return RetrievalResult(passages, retrieval_ms=round((time.perf_counter() - started) * 1000))

    async def curriculum_words(self, grade: int) -> frozenset[str]:
        if grade != GRADE:
            return frozenset()
        return curriculum_words(sample.text for sample in PASSAGES)


def _stems(text: str) -> set[str]:
    """Lowercase words of three letters and up, stop words out, a plural "s" dropped, cut to six
    letters so "evaporate" meets "evaporation".

    Six, not the five that passage shortening uses: here a false match decides whether a passage
    is retrieved at all, and at five "compass" met "comparison" and a compass question got the
    inertia passage.
    """
    stems = set()
    for word in _WORD.findall(text.lower()):
        if len(word) < 3 or word in _STOPWORDS:
            continue
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
        stems.add(word[:6])
    return stems


def _passage(sample: SamplePassage, distance: float) -> Passage:
    return Passage(
        chunk_id=sample.chunk_id,
        text=sample.text,
        book_id=BOOK_ID,
        title=TITLE,
        grade=GRADE,
        subject=SUBJECT,
        chapter=sample.chapter,
        heading=sample.heading,
        page_start=sample.page_start,
        page_end=sample.page_end,
        library="curated",
        distance=distance,
    )
