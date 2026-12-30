"""Context building: what the model reads of the retrieved passages (02 §5 step 5).

Every character of excerpt costs time before the first word, so each passage is shortened to
the question and the lot is packed into a character budget. Ported from the POC's
services/rag/retrieval.py, where each rule below was measured on the reference laptop.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace

from ai_tutor.rag import Passage

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[a-z]+")
# Textbooks state answers as definitions ("this dark part is called the shadow"), so a matching
# sentence of that shape is worth a little extra.
_DEFINES = re.compile(r"\b(?:called|known as|defined as|means)\b", re.IGNORECASE)
_ELLIPSIS = "…"
_STOPWORDS = frozenset(
    """
    about after again all also and any are because been before being between both but can
    could did does doing done down during each few for from had has have having her here his
    how into its just may more most much must not now off once only other our out over own
    same she should some such than that the their them then there these they this those
    through too under until very was were what when where which while who whom why will with
    would you your
    """.split()  # noqa: SIM905 - a word list reads best as text
)
# A cut passage shorter than this is noise rather than evidence: about one sentence.
_MIN_PARTIAL_CHARS = 120
# Only sentences this long count as repeats. Short ones ("For example,") recur everywhere.
_DEDUPE_MIN_CHARS = 40
# An answer sharing fewer of its words than this with the pages it was sent was not written from
# them. Measured 30 Dec 2026: DeepSeek's answers from the right pages shared 0.32 to 0.66 (18
# saved eval answers); "What do you mean by inertia?" in Class 10, sent an English page on idioms
# and two tables on light, shared 0.05.
_MIN_SHARED_WORDS = 0.2
_MIN_ANSWER_WORDS = 8  # fewer different words than this are too few to tell
_MIN_SHORTEN_LIMIT = 7  # minimum limit that still leaves room for split pieces to shrink safely


def prompt_passages(
    passages: Sequence[Passage],
    query: str,
    *,
    passage_max_chars: int,
    budget_chars: int,
    reuse: Mapping[str, str],
) -> list[Passage]:
    """The passages a turn sends, each shortened to the question, then fitted to the budget.

    `reuse` maps a chunk id to the text the previous turn sent for it, and such a passage goes
    out again word for word. Ollama only reuses its cache when this prompt starts like the last
    one, and that is how most follow-ups reached their first word in 0.6–1.7 s (POC exp006).
    """
    shortened = [
        replace(p, text=reuse.get(p.chunk_id) or shorten_passage(p.text, query, passage_max_chars))
        for p in passages
    ]
    return within_budget(shortened, query, budget_chars=budget_chars, reuse=reuse)


def shorten_passage(text: str, query: str, limit: int) -> str:
    """The passage, or if it is over `limit`, the run of sentences that best answers `query`.

    It anchors on the sentence that matches the question most distinctively (a word counts 1/N
    if the passage uses it in N sentences), keeps the sentence before it, then what follows, then
    what precedes. Cut ends get an ellipsis so the model can tell it has an excerpt. A passage
    that matches nothing keeps its opening, and one that fits comes back unchanged.
    """
    if limit < _MIN_SHORTEN_LIMIT:
        raise ValueError(f"passage_max_chars must be at least {_MIN_SHORTEN_LIMIT}")
    if not limit or len(text) <= limit:
        return text
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat

    room = limit - 2 * (len(_ELLIPSIS) + 1)  # an ellipsis and a space at each end
    sentences: list[str] = []
    for sentence in _SENTENCE_END.split(flat):
        sentences.extend(
            [sentence] if len(sentence) <= room else _pieces(sentence, (room - 1) // 2)
        )

    wanted = _stems(query)
    matched = [_stems(sentence) & wanted for sentence in sentences]
    spread = Counter(stem for found in matched for stem in found)
    score = [
        sum(1.0 / spread[stem] for stem in found)
        + (0.5 if found and _DEFINES.search(sentence) else 0.0)
        for sentence, found in zip(sentences, matched, strict=True)
    ]
    anchor = max(range(len(sentences)), key=lambda i: (score[i], -i))

    start, end = anchor, anchor + 1
    used = len(sentences[anchor])

    def fits(i: int) -> bool:
        return used + 1 + len(sentences[i]) <= room

    if start > 0 and fits(start - 1):
        start -= 1
        used += 1 + len(sentences[start])
    while end < len(sentences) and fits(end):
        used += 1 + len(sentences[end])
        end += 1
    while start > 0 and fits(start - 1):
        start -= 1
        used += 1 + len(sentences[start])

    return (
        (_ELLIPSIS + " " if start > 0 else "")
        + " ".join(sentences[start:end])
        + (" " + _ELLIPSIS if end < len(sentences) else "")
    )


def within_budget(
    passages: Sequence[Passage],
    query: str,
    *,
    budget_chars: int,
    reuse: Mapping[str, str],
) -> list[Passage]:
    """The passages that fit the budget, best first.

    The top passage is always kept: an over-long excerpt is better than none. Later ones lose
    the sentences already sent, then are cut to the room left rather than dropped whole, which
    had been the largest source of ungrounded answers in the POC. A passage is still dropped when
    what would be left is too short to be evidence, or when it came from `reuse`: re-cutting it
    would change the string and lose the prompt cache that `reuse` exists to keep.
    """
    kept: list[Passage] = []
    used = 0
    seen: set[str] = set()
    for passage in passages:
        text = passage.text
        if kept:
            text = " ".join(s for s in _sentences(text) if _overlap_key(s) not in seen)
            if len(text) < _MIN_PARTIAL_CHARS:
                continue
            room = budget_chars - used
            if len(text) > room:
                if passage.chunk_id in reuse:
                    continue
                if room < _MIN_PARTIAL_CHARS:
                    break
                text = shorten_passage(text, query, limit=room)
        kept.append(replace(passage, text=text))
        used += len(text)
        seen.update(k for k in map(_overlap_key, _sentences(text)) if len(k) >= _DEDUPE_MIN_CHARS)
    return kept


def format_excerpts(passages: Sequence[Passage]) -> str:
    """The excerpts as the model reads them, each labelled so it can point at the page."""
    blocks = []
    for number, passage in enumerate(passages, start=1):
        pages = (
            f"p. {passage.page_start}"
            if passage.page_start == passage.page_end
            else f"pp. {passage.page_start}-{passage.page_end}"
        )
        label = " - ".join(filter(None, [passage.title, passage.heading, pages]))
        blocks.append(f"[{number}] {label}\n{passage.text}")
    return "\n\n".join(blocks)


def written_from_elsewhere(answer: str, passages: Sequence[Passage]) -> bool:
    """The answer, in English, shares so few words with the pages sent that it cannot have been
    written from them. For an online answer that did not say which pages it used (#139)."""
    words = _stems(answer)
    if not passages or len(words) < _MIN_ANSWER_WORDS:
        return False
    read = _stems(" ".join(f"{passage.heading or ''} {passage.text}" for passage in passages))
    return len(words & read) / len(words) < _MIN_SHARED_WORDS


def _stems(text: str) -> set[str]:
    """Words of three letters and up, stop words out, a plural "s" dropped, cut to five letters,
    which joins "vibrate" and "vibration" where suffix stripping would not."""
    stems = set()
    for word in _WORD.findall(text.lower()):
        if len(word) < 3 or word in _STOPWORDS:
            continue
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
        stems.add(word[:5])
    return stems


def _pieces(sentence: str, size: int) -> list[str]:
    """A "sentence" longer than the room, split on spaces. Tables and exercise pages extract as
    one long run with no full stop."""
    pieces: list[str] = []
    current = ""
    for word in sentence.split(" "):
        while len(word) > size:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(word[:size])
            word = word[size:]
        if current and len(current) + 1 + len(word) > size:
            pieces.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        pieces.append(current)
    return pieces


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(" ".join(text.split())) if s.strip()]


def _overlap_key(sentence: str) -> str:
    return " ".join(sentence.replace(_ELLIPSIS, " ").split()).lower()
