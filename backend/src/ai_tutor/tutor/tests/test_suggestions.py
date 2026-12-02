"""What to ask next: online only, made once per turn, short, and only what the books cover."""

import json
from collections.abc import AsyncGenerator

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing.fakes import FakeChatModel
from ai_tutor.rag.ports import Passage, RetrievalQuery, RetrievalResult
from ai_tutor.tutor.suggestions import SuggestionService, usable

QUESTION = "What is force?"
ANSWER = "A force is a push or a pull on an object. It can change how the object moves."
PAGE = Passage(
    "c1",
    "A push or a pull on an object is called a force. Forces can be contact or non-contact.",
    "cbse-2024-g8-science", "Science", 8, "science", "Force and Pressure",
    "Force: A Push or a Pull", 101, 101, "curated", 0.2,
)
NEXT = {"questions": ["What are the types of force?", "What is friction?"]}


class Books:
    """The textbook search: finds a page for every question but those it is told it has not."""

    def __init__(self, missing: frozenset[str] = frozenset()) -> None:
        self.missing = missing
        self.asked: list[RetrievalQuery] = []

    async def retrieve(self, query: RetrievalQuery) -> RetrievalResult:
        self.asked.append(query)
        return RetrievalResult(() if query.text in self.missing else (PAGE,), 0)


def service(chat: object, books: Books | None = None) -> SuggestionService:
    return SuggestionService(chat, books or Books())  # type: ignore[arg-type]


class DeepSeek:
    def __init__(self, reply: object = NEXT, online: bool = True) -> None:
        self.reply = reply
        self.online = online
        self.asked: list[ChatRequest] = []
        self.local = FakeChatModel("the laptop's model must never be asked")

    async def online_model(self) -> "DeepSeek | None":
        return self if self.online else None

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        self.asked.append(request)
        reply = self.reply
        yield TextDelta(reply if isinstance(reply, str) else json.dumps(reply))
        yield Completed(UsageReport(0, 0, None, None, None), "stop")


async def suggest(service: SuggestionService) -> tuple[str, ...]:
    return await service.suggest("t1", QUESTION, ANSWER, [PAGE], 8, "science")


async def test_online_one_or_two_next_questions_from_the_answer() -> None:
    chat = DeepSeek()

    made = await suggest(service(chat))

    assert made == ("What are the types of force?", "What is friction?")
    prompt = chat.asked[0].messages
    assert "Class 8" in prompt[0].content
    assert QUESTION in prompt[1].content and ANSWER in prompt[1].content
    assert PAGE.text in prompt[1].content


async def test_offline_there_are_none_and_the_laptop_model_is_never_asked() -> None:
    chat = DeepSeek(online=False)

    assert await suggest(service(chat)) == ()
    assert chat.asked == [] and chat.local.requests == []


async def test_a_turns_questions_are_made_once_and_kept() -> None:
    chat = DeepSeek()
    suggestions = service(chat)

    await suggest(suggestions)
    await suggest(suggestions)

    assert len(chat.asked) == 1


async def test_asked_while_offline_they_are_made_once_online() -> None:
    chat = DeepSeek(online=False)
    suggestions = service(chat)
    assert await suggest(suggestions) == ()

    chat.online = True

    assert len(await suggest(suggestions)) == 2


async def test_only_questions_the_books_cover_are_shown() -> None:
    chat = DeepSeek({"questions": [
        "What is a black hole?", "What are the types of force?", "What is friction?",
        "What is pressure?",
    ]})
    books = Books(missing=frozenset({"What is a black hole?"}))

    made = await suggest(service(chat, books))

    assert made == ("What are the types of force?", "What is friction?")
    assert {(q.grade, q.subject) for q in books.asked} == {(8, "science")}
    system = chat.asked[0].messages[0].content
    assert "only about ideas the textbook excerpts name or explain" in system


async def test_none_are_shown_when_the_books_cover_none() -> None:
    books = Books(missing=frozenset(NEXT["questions"]))

    assert await suggest(service(DeepSeek(), books)) == ()


async def test_a_message_about_feelings_gets_none_and_is_not_asked_again() -> None:
    """"I am nervous about my test" found an English chapter, and DeepSeek suggested "Why do
    I feel nervous before a test?" (demo of 1 Dec 2026). It is told to suggest nothing there;
    the empty list is kept like any other, so the gateway is not asked again for that turn."""
    chat = DeepSeek({"questions": []})
    books = Books()
    suggestions = service(chat, books)

    assert await suggest(suggestions) == ()
    assert await suggest(suggestions) == ()
    assert len(chat.asked) == 1 and books.asked == []
    system = chat.asked[0].messages[0].content
    assert "feelings, worries or life rather than a school topic" in system


async def test_a_reply_that_is_not_json_gives_none() -> None:
    assert await suggest(service(DeepSeek("Sure! Here you go."))) == ()


async def test_a_phone_number_or_email_in_the_question_or_answer_never_reaches_deepseek() -> None:
    """As in the answer's own prompt (L1). An answer the laptop's model wrote from the question
    as typed can repeat the number."""
    chat = DeepSeek()
    books = Books()
    question = f"My number is 98765 43210 and my email is asha.k@example.com. {QUESTION}"
    answer = f"Please keep 98765 43210 to yourself. {ANSWER}"

    made = await service(chat, books).suggest("t1", question, answer, [PAGE], 8, "science")

    sent = chat.asked[0].messages[1].content
    assert "98765" not in sent and "43210" not in sent and "asha.k@example.com" not in sent
    assert "[phone]" in sent and "[email]" in sent
    assert QUESTION in sent and ANSWER in sent and PAGE.text in sent
    # DeepSeek's questions are still searched in the books, as written.
    assert made == ("What are the types of force?", "What is friction?")
    assert [q.text for q in books.asked] == NEXT["questions"]


async def test_a_name_the_student_gave_earlier_in_the_chat_never_reaches_deepseek() -> None:
    chat = DeepSeek()
    asked = ["Hi, my name is Amit", QUESTION]

    await service(chat).suggest(
        "t1", QUESTION, f"Good question, Amit! {ANSWER}", [PAGE], 8, "science", asked
    )

    sent = chat.asked[0].messages[1].content
    assert "Amit" not in sent and "[name]" in sent


@pytest.mark.parametrize(
    ("questions", "kept"),
    [
        (["What is friction?", "What is friction?"], ["What is friction?"]),  # a repeat
        (["What is force?", "What is friction?"], ["What is friction?"]),  # the one asked
        (["Friction", "What is friction?"], ["What is friction?"]),  # not a question
        (
            ["Why do some objects in our daily life keep moving for a very long time after?"],
            [],
        ),  # too long
        (["What is mass?", "What is weight?", "What is pressure?"], ["What is mass?", "What is weight?"]),
        ("What is friction?", []),  # not a list
    ],
)
def test_only_short_new_questions_are_shown(questions: object, kept: list[str]) -> None:
    assert list(usable(questions, QUESTION)) == kept
