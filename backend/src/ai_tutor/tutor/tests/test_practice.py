"""Your turn: "right" only when code proves it against a key checked against the book; never
"wrong"; and never a model's verdict."""

import json
from collections.abc import AsyncGenerator

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing.fakes import FakeChatModel
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.practice import (
    PracticeFilter,
    PracticeService,
    _ask_json,
    asked_in,
    practice_question,
    proves_right,
    same_word,
)

QUESTION = "Which has more inertia, a cat or an elephant?"
TUTOR = (
    "Inertia is how much an object resists a change in its motion. The more mass it has, the "
    "more inertia.\n\nPractice question: " + QUESTION
)
PAGE = Passage(
    "c1",
    "The inertia of an object is measured by its mass. An elephant has far more mass, and so "
    "more inertia, than a cat.",
    "cbse-2024-g9-science", "Science", 9, "science", "Force and Laws of Motion",
    "Inertia and Mass", 118, 118, "curated", 0.2,
)
KEY = {
    "answer": "An elephant, because it has much more mass than a cat.",
    "short_answer": "elephant",
}


@pytest.mark.parametrize(
    "reply",
    [
        '{"answer": "first"} {"answer": "second"}',
        '```json\n{"answer": "first"}\n```\n{"answer": "second"}',
        '{"answer": "first"} trailing text {not JSON}',
    ],
)
async def test_json_helper_reads_first_object_with_extra_output(reply: str) -> None:
    assert await _ask_json(FakeChatModel(reply), "system", "question", 60) == {
        "answer": "first"
    }


class DeepSeek:
    """The online model: replies by what it is asked to do, and records each kind of request."""

    def __init__(
        self, key: object = KEY, solved: object = None, online: bool = True
    ) -> None:
        self.key = key
        self.solved = solved if solved is not None else {"short_answer": "Elephant"}
        self.online = online
        self.asked: list[str] = []
        self.local = FakeChatModel("the laptop's model must never be asked")

    async def online_model(self) -> "DeepSeek | None":
        return self if self.online else None

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        system = request.messages[0].content
        is_key = system.startswith("You make the answer key")
        self.asked.append("key" if is_key else "solve")
        reply = self.key if is_key else self.solved
        yield TextDelta(reply if isinstance(reply, str) else json.dumps(reply))
        yield Completed(UsageReport(0, 0, None, None, None), "stop")


async def mark(chat: object, reply: str):  # type: ignore[no-untyped-def]
    return await PracticeService(chat).mark(  # type: ignore[arg-type]
        "t1", QUESTION, TUTOR, [PAGE], 9, reply
    )


def test_the_practice_question_is_the_answers_last_paragraph() -> None:
    assert practice_question(TUTOR) == QUESTION
    assert practice_question("Text.\n\n**Quick Practice Question:**\nWhy do we jerk forward?") == (
        "Why do we jerk forward?"
    )
    assert practice_question("Practice question: Why?\n\nMore text after it.") is None
    assert practice_question("No question here.") is None
    # A small model's given-away answer never reaches the student.
    assert practice_question(
        "Text.\n\n**Practice question:**\nWhat is its state at the top? (Short answer: **at rest**)"
    ) == "What is its state at the top?"
    assert practice_question("Practice question: Which is heavier? Answer: the elephant") == (
        "Which is heavier?"
    )
    assert asked_in("which has more INERTIA, a cat or an elephant?", TUTOR)
    assert not asked_in("Something the answer never asked?", TUTOR)


async def test_even_a_right_reply_gets_no_verdict_only_the_answer_to_compare() -> None:
    marking = await mark(DeepSeek(), "the Elephant")

    assert not marking.right  # never told right or wrong: the student compares
    assert marking.answer == KEY["answer"]


@pytest.mark.parametrize(
    "reply",
    [
        "not the elephant",
        "cat or elephant",
        "elephant? no wait, the cat",
        "both the cat and elephant",
        "maybe elephant",
        "the cat",
        "elefant",  # a slip is not proof: the answer is shown instead
        "the elephant is lighter than the cat so the cat",  # too long to prove
    ],
)
async def test_a_reply_code_cannot_prove_is_shown_the_answer_never_told_wrong(reply: str) -> None:
    marking = await mark(DeepSeek(), reply)

    assert not marking.right
    assert marking.answer == KEY["answer"]  # to compare with: no verdict


async def test_a_short_answer_not_written_in_the_pages_is_never_marked() -> None:
    key = {"answer": "A truck, because it is heavier.", "short_answer": "truck"}

    marking = await mark(DeepSeek(key=key, solved={"short_answer": "truck"}), "truck")

    assert not marking.right and marking.answer == key["answer"]


async def test_a_short_answer_deepseek_gives_differently_again_is_never_marked() -> None:
    marking = await mark(DeepSeek(solved={"short_answer": "cat"}), "elephant")

    assert not marking.right and marking.answer == KEY["answer"]


async def test_an_open_question_is_never_marked() -> None:
    key = {"answer": "It keeps moving forward with you, because of inertia.", "short_answer": None}

    marking = await mark(DeepSeek(key=key), "it keeps moving forward")

    assert not marking.right and marking.answer == key["answer"]


async def test_offline_the_tutor_explains_and_the_laptop_model_is_never_asked() -> None:
    chat = DeepSeek(online=False)

    marking = await mark(chat, "elephant")

    assert (marking.right, marking.answer) == (False, None)
    assert chat.asked == [] and chat.local.requests == []


async def test_pages_that_cannot_answer_give_no_key() -> None:
    marking = await mark(DeepSeek(key={"answer": None}), "elephant")

    assert (marking.right, marking.answer) == (False, None)


async def test_a_reply_that_is_not_json_gives_no_key() -> None:
    marking = await mark(DeepSeek(key="I cannot do that."), "elephant")

    assert (marking.right, marking.answer) == (False, None)


async def test_a_turns_key_is_made_once_and_kept() -> None:
    chat = DeepSeek()
    service = PracticeService(chat)  # type: ignore[arg-type]

    await service.prepare("t1", QUESTION, TUTOR, [PAGE], 9)
    await service.mark("t1", QUESTION, TUTOR, [PAGE], 9, "elephant")
    await service.mark("t1", QUESTION, TUTOR, [PAGE], 9, "the elephant")

    assert chat.asked.count("key") == 1


async def test_a_key_asked_for_while_offline_is_made_once_online() -> None:
    chat = DeepSeek(online=False)
    service = PracticeService(chat)  # type: ignore[arg-type]
    assert await service.prepare("t1", QUESTION, TUTOR, [PAGE], 9) is None

    chat.online = True

    assert await service.prepare("t1", QUESTION, TUTOR, [PAGE], 9) is not None


def test_the_same_word_ignores_case_and_a_plural_but_not_spelling() -> None:
    assert same_word("Leaves", "leaf") and same_word(" Cells", "cell")
    assert not same_word("call", "cell")
    assert proves_right("Mass", "mass") and not proves_right("not mass", "mass")


def test_the_practice_filter_streams_the_answer_and_cuts_a_given_away_answer() -> None:
    words = ["Inertia keeps", " things moving.", "\n\n**Practice", " question:**\nWhich is",
             " heavier? (Short", " answer: the elephant)"]
    practice = PracticeFilter()

    streamed = [practice.feed(word) for word in words]
    tail = practice.flush()

    assert "".join(streamed) + tail == (
        "Inertia keeps things moving.\n\n**Practice question:**\nWhich is heavier?"
    )
    assert "elephant" not in "".join(streamed) + tail
    assert practice.removed.startswith("(Short answer")


def test_the_practice_filter_lets_an_answer_without_a_question_through_whole() -> None:
    practice = PracticeFilter()
    text = "Hello! I am your tutor. Ask me anything from your books. " * 3

    assert practice.feed(text) + practice.flush() == text


def test_the_turn_that_explains_the_answer_is_never_cut() -> None:
    practice = PracticeFilter(cut=False)
    text = "Practice question: Which is heavier?\n\nAnswer: the elephant, it has more mass."

    assert practice.feed(text) + practice.flush() == text


def test_a_practice_question_about_something_else_is_dropped() -> None:
    from ai_tutor.tutor.passages import _stems

    about = frozenset(_stems("What is friction? Force of Friction"))
    on_topic, off_topic = PracticeFilter(about=about), PracticeFilter(about=about)
    body = "Friction slows things down.\n\n"

    kept = on_topic.feed(body + "Practice question: Is friction more on a rough road?")
    kept += on_topic.flush()
    gone = off_topic.feed(body + "Practice question: What is the capital of India?")
    gone += off_topic.flush()

    assert kept.endswith("Is friction more on a rough road?")
    assert gone.strip() == body.strip()
    assert off_topic.dropped and not on_topic.dropped


def test_the_book_hint_is_the_pages_sentence_closest_to_the_question() -> None:
    from ai_tutor.tutor.practice import book_hint

    found = book_hint("What measures the inertia of an object?", [PAGE])

    assert found is not None
    assert found[0] == "The inertia of an object is measured by its mass."
    assert found[1] is PAGE
    assert book_hint("What is photosynthesis?", [PAGE]) is None


async def test_online_the_hint_is_the_keys_unless_it_gives_the_answer_away() -> None:
    good = DeepSeek(key={**KEY, "hint": "Think about which one is heavier."})
    leaky = DeepSeek(key={**KEY, "hint": "It is the elephant."})

    hint = await PracticeService(good).hint("t1", QUESTION, TUTOR, [PAGE], 9)  # type: ignore[arg-type]
    fallback = await PracticeService(leaky).hint("t1", QUESTION, TUTOR, [PAGE], 9)  # type: ignore[arg-type]

    assert hint is not None and hint.text == "Think about which one is heavier."
    assert hint.passage is None
    assert fallback is not None and fallback.passage is PAGE  # the book's sentence instead


async def test_offline_the_hint_is_from_the_book() -> None:
    chat = DeepSeek(online=False)

    hint = await PracticeService(chat).hint("t1", QUESTION, TUTOR, [PAGE], 9)  # type: ignore[arg-type]

    assert hint is not None and hint.passage is PAGE
    assert chat.local.requests == []
