"""Questions asked in quick succession stay within the gateway's limits (issue #38).

A fake gateway refuses calls as tutor-llm's tutor_reserve does: 'busy' when too many of the
laptop's calls are open at once, 'too_fast' when it made too many in the last minute. Its limits
are read from the Supabase migrations, so these tests follow what the gateway really allows.

Each question makes the calls the app makes for it: the answer, then, as the answer ends and
before the gateway has settled it, the answer key (_KEY and _SOLVE together), Ask next and
memory, all at once. Memory is counted though the installers have it off, so turning it on
later does not break the limits.
"""

import asyncio
import json
import re
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from ai_tutor.common.errors import ModelUnavailable
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm import ChatEvent, ChatMessage, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.ports import ChatCapabilities
from ai_tutor.llm.providers.hybrid import HybridChatModel, HybridSettings
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult
from ai_tutor.tutor.memory.extractor import MemoryExtractor
from ai_tutor.tutor.practice import PracticeService
from ai_tutor.tutor.suggestions import SuggestionService

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"

PAGE = Passage(
    "c1",
    "A force that opposes motion between two surfaces in contact is called friction. "
    "Friction is a contact force.",
    "cbse-2024-g8-science", "Science", 8, "science", "Force and Pressure",
    "Friction", 101, 101, "curated", 0.2,
)
PRACTICE = "Which force opposes motion between two surfaces in contact?"
ANSWER = (
    "Friction is a force that opposes motion between surfaces that touch. It slows a rolling "
    f"ball down. Your turn: {PRACTICE}"
)
# Asked 16 and 37 seconds apart, as three questions were on 2026-12-08 when the third one's
# answer key was refused.
ASKED_AT = (0.0, 16.0, 37.0)


def gateway_limit(column: str) -> int:
    """The column's default after every migration has run: the last one that sets it."""
    found: list[int] = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        found += [
            int(n)
            for n in re.findall(
                rf"\b{column}\s+(?:integer\s+not\s+null\s+|set\s+)default\s+(\d+)", sql, re.I
            )
        ]
    assert found, f"no migration sets {column}"
    return found[-1]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Gateway:
    """tutor-llm with DeepSeek behind it: refuses as tutor_reserve does, and answers each kind
    of call with what DeepSeek would send for it."""

    id = "openai_compat:deepseek-flash"

    def __init__(self, clock: Clock, per_minute: int, open_at_once: int) -> None:
        self.capabilities = ChatCapabilities(
            streaming=True, prefix_cache_reuse=True, max_context_tokens=128_000,
            reports_prefill_timing=False,
        )
        self._clock = clock
        self._per_minute = per_minute
        self._open_at_once = open_at_once
        self._started: list[float] = []
        self._open = 0
        self.calls: list[str] = []  # the kind of each call let through
        self.refused: list[str] = []  # "<kind>: busy" or "<kind>: too_fast"
        self.most_open = 0

    async def warm(self) -> None:
        pass

    async def prime(self, system_prefix: str) -> bool:
        return False

    async def online_ready(self) -> bool:
        return True

    async def health(self) -> ComponentHealth:
        return ComponentHealth("ready")

    async def aclose(self) -> None:
        pass

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        kind, reply = _reply(request)
        now = self._clock()
        # In tutor_reserve's order: open answers first, then calls in the last minute.
        if self._open >= self._open_at_once:
            self.refused.append(f"{kind}: busy")
            raise ModelUnavailable("this laptop already has an answer on the way")
        if sum(1 for t in self._started if t > now - 60) >= self._per_minute:
            self.refused.append(f"{kind}: too_fast")
            raise ModelUnavailable("this laptop is asking too many questions a minute")
        self._started.append(now)
        self.calls.append(kind)
        self._open += 1
        self.most_open = max(self.most_open, self._open)
        try:
            # Takes a moment, so calls asked together are open together.
            await asyncio.sleep(0.02)
            yield TextDelta(reply)
            yield Completed(UsageReport(100, 20, None, None, None), "stop")
        finally:
            # Settled: no longer open.
            self._open -= 1


def _reply(request: ChatRequest) -> tuple[str, str]:
    system = request.messages[0].content
    if system.startswith("You make the answer key"):
        return "key", json.dumps({
            "answer": "Friction opposes motion between surfaces in contact.",
            "short_answer": "friction",
            "hint": "Think of what slows a rolling ball.",
        })
    if system.startswith("Answer this practice question"):
        return "solve", json.dumps({"short_answer": "friction"})
    if system.startswith("You suggest what"):
        return "next", json.dumps({"questions": ["What is a contact force?", "What is force?"]})
    if system.startswith("You extract a few safe"):
        return "memory", json.dumps({"candidates": []})
    return "answer", ANSWER


class Books:
    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        return RetrievalResult((PAGE,), 0)


class Laptop:
    """The tutor's services on the hybrid model, as composition wires them."""

    def __init__(self, gateway: Gateway, clock: Clock) -> None:
        local = FakeChatModel("The laptop's model answered.")
        local.id = "ollama:qwen3.5:2b-q4_K_M"
        self.chat = HybridChatModel(gateway, local, HybridSettings(), clock=clock)
        self.practice = PracticeService(self.chat)
        self.suggestions = SuggestionService(self.chat, Books())  # type: ignore[arg-type]
        self.memory = MemoryExtractor()

    async def ask(self, turn_id: str, question: str) -> dict[str, object]:
        """One question and everything made for it online; what each part came back with."""
        request = ChatRequest(
            [ChatMessage("system", "You are a CBSE tutor."), ChatMessage("user", question)],
            temperature=0.3, max_tokens=400,
        )
        answer = self.chat.stream(request)
        text: list[str] = []
        async for event in answer:
            if isinstance(event, TextDelta):
                text.append(event.text)
            else:
                done = event
                break
        # The app asks for the extras as the answer ends, before the gateway has settled it.
        key, nexts, memory = await asyncio.gather(
            self.practice.prepare(turn_id, PRACTICE, "".join(text), [PAGE], 8),
            self.suggestions.suggest(turn_id, question, "".join(text), [PAGE], 8, "science"),
            self._remember(f"I love football. {question}", "".join(text)),
            return_exceptions=True,
        )
        await answer.aclose()
        return {"model": done.model, "key": key, "next": nexts, "memory": memory}

    async def _remember(self, message: str, answer: str) -> str | None:
        # As the memory service does: only when the online model may be asked.
        model = await self.chat.online_model()
        return None if model is None else await self.memory.extract(model, message, answer)


async def ask_three_within_a_minute(per_minute: int, open_at_once: int) -> tuple[Gateway, list]:
    clock = Clock()
    gateway = Gateway(clock, per_minute, open_at_once)
    laptop = Laptop(gateway, clock)
    made = []
    for n, at in enumerate(ASKED_AT):
        clock.now = at
        made.append(await laptop.ask(f"t{n}", f"What is friction, part {n}?"))
    return gateway, made


def test_the_limits_are_read_from_the_migrations() -> None:
    assert gateway_limit("max_questions_per_minute") == 20
    assert gateway_limit("max_open_answers_per_device") == 5


async def test_a_question_with_memory_on_fits_both_limits_three_times_a_minute() -> None:
    per_minute = gateway_limit("max_questions_per_minute")
    open_at_once = gateway_limit("max_open_answers_per_device")
    clock = Clock()
    gateway = Gateway(clock, per_minute, open_at_once)

    await Laptop(gateway, clock).ask("t1", "What is friction?")

    assert sorted(gateway.calls) == ["answer", "key", "memory", "next", "solve"]
    assert gateway.refused == []
    assert gateway.most_open == 5 <= open_at_once
    assert 3 * len(gateway.calls) <= per_minute


async def test_three_questions_within_a_minute_all_get_their_full_online_answer() -> None:
    gateway, made = await ask_three_within_a_minute(
        gateway_limit("max_questions_per_minute"),
        gateway_limit("max_open_answers_per_device"),
    )

    assert gateway.refused == []
    assert len(gateway.calls) == 15
    for each in made:
        assert each["model"] == Gateway.id  # not the laptop's model
        key = each["key"]
        assert key is not None and not isinstance(key, BaseException)
        assert key.short_answer == "friction"  # type: ignore[union-attr]
        assert each["next"] == ("What is a contact force?", "What is force?")
        assert json.loads(each["memory"]) == {"candidates": []}  # type: ignore[arg-type]


@pytest.mark.parametrize(("per_minute", "open_at_once"), [(6, 2), (6, 5), (20, 2)])
async def test_the_old_limits_refused_part_of_these_questions(
    per_minute: int, open_at_once: int
) -> None:
    # The fake gateway really refuses: with either old limit, some of the same calls fail.
    gateway, made = await ask_three_within_a_minute(per_minute, open_at_once)

    assert gateway.refused
    assert any(each["key"] is None for each in made)
