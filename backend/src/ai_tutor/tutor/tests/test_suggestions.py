"""What to ask next: online only, made once per turn, and only short questions are shown."""

import json
from collections.abc import AsyncGenerator

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest, Completed, TextDelta, UsageReport
from ai_tutor.llm.testing.fakes import FakeChatModel
from ai_tutor.rag.ports import Passage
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
    return await service.suggest("t1", QUESTION, ANSWER, [PAGE], 8)


async def test_online_one_or_two_next_questions_from_the_answer() -> None:
    chat = DeepSeek()

    made = await suggest(SuggestionService(chat))  # type: ignore[arg-type]

    assert made == ("What are the types of force?", "What is friction?")
    prompt = chat.asked[0].messages
    assert "Class 8" in prompt[0].content
    assert QUESTION in prompt[1].content and ANSWER in prompt[1].content
    assert PAGE.text in prompt[1].content


async def test_offline_there_are_none_and_the_laptop_model_is_never_asked() -> None:
    chat = DeepSeek(online=False)

    assert await suggest(SuggestionService(chat)) == ()  # type: ignore[arg-type]
    assert chat.asked == [] and chat.local.requests == []


async def test_a_turns_questions_are_made_once_and_kept() -> None:
    chat = DeepSeek()
    service = SuggestionService(chat)  # type: ignore[arg-type]

    await suggest(service)
    await suggest(service)

    assert len(chat.asked) == 1


async def test_asked_while_offline_they_are_made_once_online() -> None:
    chat = DeepSeek(online=False)
    service = SuggestionService(chat)  # type: ignore[arg-type]
    assert await suggest(service) == ()

    chat.online = True

    assert len(await suggest(service)) == 2


async def test_a_reply_that_is_not_json_gives_none() -> None:
    assert await suggest(SuggestionService(DeepSeek("Sure! Here you go."))) == ()  # type: ignore[arg-type]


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
