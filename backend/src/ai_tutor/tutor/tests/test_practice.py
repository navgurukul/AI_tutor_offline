"""Your turn: "right" only when code proves it against a key checked against the book; never
"wrong"; and never a model's verdict."""

import json
from collections.abc import AsyncGenerator

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing.fakes import FakeChatModel
from ai_tutor.rag.ports import Passage
from ai_tutor.tutor.practice import (
    QuizFilter,
    AppBlock,
    PracticeFilter,
    PracticeService,
    _ask_json,
    asked_in,
    practice_question,
    proves_right,
    read_app_block,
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
        self.sent: list[str] = []  # what each request gave it to read
        self.local = FakeChatModel("the laptop's model must never be asked")

    async def online_model(self) -> "DeepSeek | None":
        return self if self.online else None

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        system = request.messages[0].content
        is_key = system.startswith("You make the answer key")
        self.asked.append("key" if is_key else "solve")
        self.sent.append(request.messages[1].content)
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


async def test_a_name_or_link_the_answer_repeats_never_reaches_deepseek() -> None:
    """As in an answer's own prompt (L1). An answer the laptop's model wrote from the question
    as typed can repeat a name the student gave earlier in the chat, or a link."""
    chat = DeepSeek()
    service = PracticeService(chat)  # type: ignore[arg-type]
    tutor = f"Good question, Amit! See www.amit-notes.in later.\n\n{TUTOR}"
    asked = ["My name is Amit", "Which has more inertia?"]

    await service.prepare("t1", QUESTION, tutor, [PAGE], 9, asked)

    assert chat.sent and all(
        "Amit" not in sent and "amit-notes" not in sent and "[name]" in sent
        and "[link]" in sent and QUESTION in sent and PAGE.text in sent
        for sent in chat.sent
    )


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


QUIZ = "Practice question: Does light bend towards or away from the normal?"


@pytest.mark.parametrize(
    "after",
    [
        "\n\n\\[\\text{Answer:} \\text{Towards}\\]",
        "\n\n\\[ \\text{Answer: Towards} \\]\n\nWhy? Because light slows down in water.",
        "\n\nAnswer: It bends **towards** the normal.\n\nHere is why: light slows down.",
        "\n\\[\\text{Answer: Towards}\\]\nDoes this mean the angle is smaller?",
        "\n\nYes, that's correct! Light changes direction in water.",
        " \\[\\text{Answer:} \\text{Towards}\\]",
        " (Short answer: towards)",
    ],
)
def test_inline_a_quiz_question_loses_its_heading_and_what_came_after_it(after: str) -> None:
    """Issue #89, offline: the question in the reply, never a card, and its answer never shown."""
    practice = PracticeFilter()

    shown = practice.feed("Light bends.\n\n" + QUIZ + after) + practice.flush(inline=True)

    assert shown == "Light bends.\n\nDoes light bend towards or away from the normal?"
    assert practice_question(shown) is None
    assert practice.removed and not practice.dropped


def test_inline_a_quiz_question_under_a_bold_heading_line_keeps_its_lines() -> None:
    held = "**Practice question:**\nA coin lies in a bucket of water.\nWhere does it seem to be?"
    practice = PracticeFilter()

    shown = practice.feed("Text.\n\n" + held) + practice.flush(inline=True)

    assert shown == "Text.\n\nA coin lies in a bucket of water.\nWhere does it seem to be?"


def test_inline_an_unrelated_quiz_question_is_dropped() -> None:
    practice = PracticeFilter(about=frozenset({"refract"}), quiz_about=frozenset({"light"}))

    shown = practice.feed("Practice question: What is photosynthesis?") + practice.flush(
        inline=True
    )

    assert shown == "" and practice.dropped


def test_inline_a_quiz_question_on_the_pages_words_is_kept() -> None:
    practice = PracticeFilter(about=frozenset({"refract"}), quiz_about=frozenset({"coin"}))

    shown = practice.feed("Practice question: Where does the coin seem to be?") + practice.flush(
        inline=True
    )

    assert shown == "Where does the coin seem to be?"


def test_without_inline_a_given_away_answer_is_cut_as_before() -> None:
    """The card's path (online) is unchanged: only the answer on its own last line is cut."""
    practice = PracticeFilter()

    shown = practice.feed(QUIZ + " (Short answer: towards)") + practice.flush()

    assert shown == QUIZ


def _quiz(text: str, size: int = 7) -> tuple[str, QuizFilter]:
    quiz = QuizFilter(on=True)
    chunks = [text[i : i + size] for i in range(0, len(text), size)]
    return "".join(quiz.feed(chunk) for chunk in chunks) + quiz.flush(), quiz


@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        ("Q?\n\nThink about it before you choose!", "Q?"),
        ("Q?\nA) up\nB) down\n\nPlease choose!", "Q?"),
        ("Q?\n\n\\[ \\text{Answer: Towards} \\]\n\nWhy? Light slows down.", "Q?"),
        ("**Where is the coin?**\n\n*(Think!)*", "**Where is the coin?**"),
        ("1. One?\n\\[\\text{Answer: x}\\]\n2. Two?\n\nTry these!", "1. One?\n2. Two?"),
        ("Light bends.\n\nSo, where does the coin seem to be?", "Light bends.\n\nSo, where does the coin seem to be?"),
        ("No question here.\n\nJust text.", "No question here.\n\nJust text."),
        ("Which of these is right:\nA) up\nB) down\n(Answer: A)", "Which of these is right:"),
        ("Which metals are free in nature? *(Iron and gold exist pure.)*", "Which metals are free in nature?"),
        ("**Which metals are free?** (Hint: gold)", "**Which metals are free?**"),
        ("Does light bend towards or away from the normal? Answer: towards", "Does light bend towards or away from the normal?"),
        ("**Does it bend towards the normal?** \\[\\text{Answer: Yes}\\]", "**Does it bend towards the normal?**"),
    ],
)
def test_the_quiz_filter_ends_the_reply_on_its_question(reply: str, shown: str) -> None:
    out, _ = _quiz(reply)

    assert out == shown


def test_the_quiz_filter_streams_a_question_as_soon_as_its_line_ends() -> None:
    quiz = QuizFilter(on=True)

    assert quiz.feed("Where is the coin?\nAnswer: hi") == "Where is the coin?"
    assert quiz.flush() == ""
    assert quiz.removed == ["Answer: hi"]


def test_the_quiz_filter_off_passes_everything() -> None:
    quiz = QuizFilter(on=False)

    assert quiz.feed("Q?\nAnswer: x") + quiz.flush() == "Q?\nAnswer: x"


def test_the_practice_filter_lets_an_answer_without_a_question_through_whole() -> None:
    practice = PracticeFilter()
    text = "Hello! I am your tutor. Ask me anything from your books. " * 3

    assert practice.feed(text) + practice.flush() == text


def test_practice_question_in_a_sentence_is_never_taken_for_a_heading() -> None:
    """The heading counts only at a real line start: the filter streams all but its last 40
    characters, and "…try the practice question?" must not be cut wherever a chunk ends."""
    text = (
        "Isotopes of carbon have 6 protons but different numbers of neutrons, so they weigh "
        "a little differently. Would you like to try the practice question again, or see "
        "another example?"
    )
    for size in range(1, len(text) + 1):
        practice = PracticeFilter(about=frozenset({"isotop"}))
        chunks = [text[i : i + size] for i in range(0, len(text), size)]
        streamed = "".join(practice.feed(chunk) for chunk in chunks) + practice.flush()
        assert streamed == text, size
        assert not practice.dropped


def test_a_practice_question_heading_is_found_wherever_a_chunk_ends() -> None:
    text = "Inertia keeps things moving.\n\n**Practice question:** Which is heavier?"
    for size in range(1, len(text) + 1):
        practice = PracticeFilter()
        chunks = [text[i : i + size] for i in range(0, len(text), size)]
        streamed = "".join(practice.feed(chunk) for chunk in chunks)
        assert "Practice" not in streamed, size  # held back until the answer ends
        assert streamed + practice.flush() == text, size


BODY = "Inertia keeps things moving until a force stops them."
BLOCK = (
    '\n<<<APP\n{"practice_question": "Which has more inertia, a cat or an elephant?", '
    '"excerpts_used": [1, 3]}'
)


def _stream(text: str, size: int, practice: PracticeFilter, keep: bool = True) -> tuple[str, str]:
    """What streamed while the answer came, and what the student has once it ended."""
    chunks = [text[i : i + size] for i in range(0, len(text), size)]
    streamed = "".join(practice.feed(chunk) for chunk in chunks)
    return streamed, streamed + practice.flush(keep_question=keep)


def test_the_app_block_is_never_shown_and_its_question_gets_codes_heading() -> None:
    text = BODY + BLOCK
    for size in range(1, len(text) + 1):
        practice = PracticeFilter()
        streamed, shown = _stream(text, size, practice)
        assert "<" not in shown and "{" not in shown and "excerpts" not in shown, size
        assert shown == BODY + "\n\nPractice question: " + QUESTION, size
        assert "Practice question" not in streamed, size  # added only once the answer ends
        assert practice_question(shown) == QUESTION  # the app finds it as it always has
        assert practice.block == AppBlock(QUESTION, (1, 3), excerpts_listed=True)


def test_without_an_app_block_the_answer_is_left_as_it_is() -> None:
    practice = PracticeFilter()
    _, shown = _stream(BODY, 7, practice)

    assert shown == BODY
    assert not practice.had_block and practice.block is None


@pytest.mark.parametrize(
    "tail",
    [
        "\n<<<APP\n{not json at all",  # broken
        '\n<<<APP\n{"practice_question": "Which has more',  # cut off: never closes
        "\n<<<APP",  # the marker alone
        '\n<<<APP\n["a list", "not an object"]',
    ],
)
def test_a_broken_app_block_is_still_never_shown_and_gives_no_question(tail: str) -> None:
    for size in (1, 5, 40, 1000):
        practice = PracticeFilter()
        _, shown = _stream(BODY + tail, size, practice)
        assert shown == BODY, size
        assert practice.had_block and practice.block is None


def test_an_app_block_without_its_marker_or_in_a_code_fence_is_still_never_shown() -> None:
    bare = BODY + '\n{"practice_question": null, "excerpts_used": []}'
    fenced = BODY + '\n```json\n{"practice_question": null, "excerpts_used": [2]}\n```'
    for text in (bare, fenced):
        for size in (1, 3, 1000):
            practice = PracticeFilter()
            _, shown = _stream(text, size, practice)
            assert shown == BODY, (text, size)
            assert practice.block is not None


def test_everything_after_a_marker_in_the_middle_is_the_apps() -> None:
    text = "Inertia keeps things moving. <<<APP {} and some words after it"
    practice = PracticeFilter()
    _, shown = _stream(text, 4, practice)

    assert shown == "Inertia keeps things moving."
    assert practice.block == AppBlock()


def test_the_app_blocks_question_is_dropped_when_not_wanted_or_off_topic() -> None:
    unwanted = PracticeFilter()
    _, shown = _stream(BODY + BLOCK, 6, unwanted, keep=False)
    assert shown == BODY and unwanted.dropped

    from ai_tutor.tutor.passages import _stems

    off = BLOCK.replace(QUESTION, "What is the capital of India?")
    off_topic = PracticeFilter(about=frozenset(_stems("What is friction?")))
    _, shown = _stream("Friction slows things down." + off, 6, off_topic)
    assert shown == "Friction slows things down." and off_topic.dropped


def test_the_app_blocks_question_wins_over_one_the_model_wrote_as_well() -> None:
    text = BODY + "\n\nPractice question: Is a bus heavier than a bike?" + BLOCK
    practice = PracticeFilter()
    _, shown = _stream(text, 9, practice)

    assert shown == BODY + "\n\nPractice question: " + QUESTION
    assert shown.count("Practice question") == 1


def test_the_app_block_is_never_shown_even_in_the_turn_that_explains_the_answer() -> None:
    practice = PracticeFilter(cut=False)
    _, shown = _stream("The elephant: it has more mass." + BLOCK, 5, practice)

    assert shown == "The elephant: it has more mass."


def test_only_valid_fields_of_the_app_block_are_kept() -> None:
    block = read_app_block(
        '<<<APP {"practice_question": "Name it. (Answer: mass)", '
        '"excerpts_used": [2, 0, -1, "3", true, 2, 1.5]}'
    )
    assert block == AppBlock(None, (2,), excerpts_listed=True)  # no "?": no question

    given_away = read_app_block('{"practice_question": "What is it? (Short answer: mass)"}')
    assert given_away is not None and given_away.practice_question == "What is it?"
    assert read_app_block("<<<APP nothing") is None
    # "excerpts_used": [] says it used none; left out, it did not say (every page is then cited).
    assert read_app_block('{"practice_question": null, "excerpts_used": []}') == AppBlock(
        excerpts_listed=True
    )
    assert read_app_block('{"practice_question": null}') == AppBlock()


@pytest.mark.parametrize(
    "asked",
    [
        "An atom has 11 protons and 12 neutrons. Which element is it, and what is its mass number?",
        "Which falls faster? Why?",
        "What happens to the current and why?",
        "Name the gas plants take in, and also state where it enters the leaf?",
    ],
)
def test_a_practice_question_that_asks_two_things_is_dropped(asked: str) -> None:
    """It has no one short answer; the reply then simply ends with its explanation."""
    block = read_app_block(json.dumps({"practice_question": asked}))
    assert block == AppBlock(None, (), "two_asks")
    practice = PracticeFilter()
    shown = practice.feed("Atoms differ by protons.\n<<<APP\n") + practice.feed(
        json.dumps({"practice_question": asked})
    ) + practice.flush()
    assert shown == "Atoms differ by protons."


@pytest.mark.parametrize(
    "asked",
    [
        "Which is harder to start pushing, an empty cart or a full one?",
        "How many protons and neutrons does carbon-12 have in all?",
        "Does a carbon atom have 6 or 8 protons?",
    ],
)
def test_a_practice_question_with_one_answer_is_kept(asked: str) -> None:
    block = read_app_block(json.dumps({"practice_question": asked}))
    assert block is not None and block.practice_question == asked
    assert block.question_dropped is None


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


FIRST = "If 6 coulombs of charge pass through a wire in 3 seconds, what is the current?"


@pytest.mark.parametrize(
    ("question", "repeats"),
    [
        ("If 20 coulombs of charge flows through a wire in 5 seconds, what is the current?", True),
        ("If 20 coulombs of charge pass a point in 4 seconds, what is the current in amperes?", True),
        ("If a current of 2 A flows for 5 seconds, how much charge passes?", False),
        ("If the same current flows through a wire of double the area, what happens to the drift velocity?", False),
    ],
)
def test_a_practice_question_with_only_new_numbers_is_the_same_kind(
    question: str, repeats: bool
) -> None:
    from ai_tutor.tutor.practice import same_kind

    assert same_kind(question, FIRST) is repeats


def test_a_practice_question_that_only_changes_the_last_ones_numbers_is_dropped() -> None:
    """1 Dec 2026: 6 C in 3 s, then 20 C in 5 s, 3 of 3 with the rule said in the prompt."""
    repeat = PracticeFilter(previous=FIRST)
    text = repeat.feed(
        'Current is charge per second.\n<<<APP\n{"practice_question": "If 20 coulombs of '
        'charge pass through a wire in 5 seconds, what is the current?", "excerpts_used": [1]}'
    ) + repeat.flush()
    assert "Practice question" not in text and repeat.dropped

    step = PracticeFilter(previous=FIRST)
    text = step.feed(
        'Current is charge per second.\n<<<APP\n{"practice_question": "If a current of 2 A '
        'flows for 5 seconds, how much charge passes?", "excerpts_used": [1]}'
    ) + step.flush()
    assert text.endswith("Practice question: If a current of 2 A flows for 5 seconds, how much charge passes?")


def test_a_dropped_repeat_ends_the_reply_with_the_apps_offer() -> None:
    repeat = PracticeFilter(previous=FIRST, repeat_offer="Would you like a harder question?")
    text = repeat.feed(
        'Current is charge per second.\n<<<APP\n{"practice_question": "If 20 coulombs of '
        'charge pass through a wire in 5 seconds, what is the current?", "excerpts_used": [1]}'
    ) + repeat.flush()
    assert text == "Current is charge per second.\n\nWould you like a harder question?"
