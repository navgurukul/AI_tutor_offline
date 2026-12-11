"""Interactions: how the tutor is told to reply, picked by code, and what a turn does with it."""

from collections.abc import AsyncGenerator
from dataclasses import replace

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest
from ai_tutor.tutor import AnswerFinished, ContextSettings, SourcesFound, TurnPolicy
from ai_tutor.tutor.interactions import (
    asks_for_more,
    asks_for_several,
    asks_to_be_quizzed,
    asks_to_be_quizzed_on_the_lesson,
    asks_to_revise,
    choose_interaction,
    ends_with_question,
    is_greeting,
    is_new_request,
)
from ai_tutor.tutor.tests.test_turns import INERTIA, ONLINE_POLICY, REPLY, AnsweredOnline, Tutor
from ai_tutor.tutor.turns import NOT_IN_BOOKS, PromptSettings

V2_POLICY = replace(
    ONLINE_POLICY, online=replace(ONLINE_POLICY.online, prompts=PromptSettings("deepseek-v2"))
)


@pytest.mark.parametrize(
    "message",
    ["hi", "Hello!", "good morning sir", "thank you so much", "Thanks", "bye", "namaste didi"],
)
def test_greetings_and_thanks_are_greetings(message: str) -> None:
    assert is_greeting(message)


@pytest.mark.parametrize(
    "message",
    ["no", "ok", "yes", "hi, what is friction?", "Thank you, now explain inertia", ""],
)
def test_a_reply_or_a_question_is_not_a_greeting(message: str) -> None:
    assert not is_greeting(message)


@pytest.mark.parametrize(
    "message", ["Can you revise this chapter?", "a quick recap please", "Summarise friction"]
)
def test_revision_requests(message: str) -> None:
    assert asks_to_revise(message)


@pytest.mark.parametrize(
    "message",
    [
        "Quiz me on refraction.",
        "quiz me",
        "Test me on refraction of light.",
        "Can you test my understanding of refraction?",
        "Check if I understood refraction of light.",
        "Ask me a question on refraction.",
        "Ask me some questions on refraction to check if I understood",
        "Give me 3 practice questions on refraction of light",
        "I want to test myself on refraction",
        "Give me a quick test on lenses",
        "And give me quiz for that.",
        "Can you provide me some question for that?",
        "Give me one more question",
        "Another question please",
        "Can you ask me more questions?",
        "Make a quiz on this",
    ],
)
def test_quiz_requests(message: str) -> None:
    assert asks_to_be_quizzed(message)


@pytest.mark.parametrize(
    "message",
    [
        "What is a test tube?",
        "How do we test for starch?",
        "Why do we have quizzes in school?",
        "What is refraction?",
        "Tell me what the question means",
        "I have a test tomorrow on light",
        "I have another question about light",
        "I have more questions",
        "towards the normal",
        "am I right?",
    ],
)
def test_a_question_that_only_mentions_a_test_is_not_a_quiz_request(message: str) -> None:
    assert not asks_to_be_quizzed(message)


@pytest.mark.parametrize(
    ("message", "on_the_lesson"),
    [
        ("Quiz me.", True),
        ("just quiz me", True),
        ("test me", True),
        ("Another question please", True),
        ("Can you provide me some question for that?", True),
        ("Give me 3 practice questions", True),
        ("Quiz me on metals", False),
        ("Test me on refraction of light.", False),
        ("Give me 3 practice questions on refraction", False),
    ],
)
def test_a_quiz_request_naming_no_topic_is_about_the_lesson(
    message: str, on_the_lesson: bool
) -> None:
    assert asks_to_be_quizzed_on_the_lesson(message) is on_the_lesson


@pytest.mark.parametrize(
    ("message", "several"),
    [
        ("Quiz me on refraction", False),
        ("Ask me a question on refraction", False),
        ("Ask me some questions on refraction", True),
        ("Give me 3 practice questions on lenses", True),
    ],
)
def test_a_quiz_request_for_more_than_one_question(message: str, several: bool) -> None:
    assert asks_for_several(message) is several


@pytest.mark.parametrize(
    ("message", "flags", "expected"),
    [
        ("Show me the answer", {"practice_answer": True}, "practice_answer"),
        ("Recap this", {"follow_up": True}, "revision"),
        ("hi", {"follow_up": True}, "greeting"),
        ("Explain simpler", {"follow_up": True}, "follow_up"),
        ("An example from cricket", {"keep_pages": True}, "follow_up"),
        ("What is friction?", {}, "learning"),
        ("a cricket ball", {"follow_up": True, "replies_to": "practice"}, "practice_answer"),
        ("we fall forward", {"follow_up": True, "replies_to": "check_in"}, "follow_up"),
    ],
)
def test_the_interaction_is_chosen_in_order(
    message: str, flags: dict[str, object], expected: str
) -> None:
    told = {"practice_answer": False, "follow_up": False, "keep_pages": False, **flags}
    assert choose_interaction(message, **told) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "message",
    [
        "Explain gravity in simple words",
        "Change the topic to friction",
        "What is Newton's second law?",
        "hi, can you teach me about gravity?",
        "Just tell me the formula for force",
    ],
)
def test_a_short_request_that_names_its_own_topic_is_a_new_request(message: str) -> None:
    assert is_new_request(message)


@pytest.mark.parametrize(
    "message",
    ["Why does this happen?", "Can you explain again?", "no", "I think the answer is friction",
     "because sand is rough", "What do you mean?"],
)
def test_a_reply_or_a_pointing_follow_up_is_not_a_new_request(message: str) -> None:
    assert not is_new_request(message)


def test_an_answer_ends_with_a_question_only_in_its_last_paragraph() -> None:
    assert ends_with_question("Friction slows things.\n\nCan you guess why?")
    assert not ends_with_question("Why? Because of friction.\n\nThat is all.")
    assert not ends_with_question(None)


async def test_a_greeting_is_not_searched_and_the_model_still_answers() -> None:
    tutor = Tutor()

    events = await tutor.ask("Hello!")

    assert tutor.knowledge.queries == []
    finished = events[-1]
    assert isinstance(finished, AnswerFinished) and finished.answer == REPLY
    assert finished.answer != NOT_IN_BOOKS.format(grade=9)
    assert tutor.log.records[-1].interaction == "greeting"


async def test_online_v2_tells_the_model_how_to_reply_to_a_new_question() -> None:
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,), policy=V2_POLICY)

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system, user = (m.content for m in request.online.messages)
    # A new question taught: the chat's first lesson ends with a practice question too.
    assert '<how_to_reply>\nReply type: "learning_practice".' in system
    assert user == "What is inertia?" and "What is inertia?" not in system
    # The laptop's prompt is the short poc-v1 one, without interactions.
    assert "<how_to_reply>" not in request.messages[0].content
    assert tutor.log.records[-1].interaction == "learning_practice"


async def test_a_short_reply_to_the_tutors_question_is_a_follow_up() -> None:
    reply = "Inertia keeps things as they are.\n\nCan you guess what happens when a bus stops?"
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA,), policy=V2_POLICY)
    await tutor.ask("What is inertia?")

    found = (await tutor.ask("we fall forward"))[1]

    assert isinstance(found, SourcesFound) and found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is inertia? we fall forward"
    system = tutor.chat.requests[-1].online.messages[0].content  # type: ignore[union-attr]
    assert "the student's answer to your question" in system
    assert tutor.log.records[-1].interaction == "follow_up"


async def test_online_a_practice_question_is_kept_only_when_code_asked_for_one() -> None:
    reply = "Hello! Ask me anything.\n\nPractice question: What is inertia?"
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA,), policy=V2_POLICY)

    finished = (await tutor.ask("hi"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert "Practice question" not in finished.answer


async def test_older_answers_in_the_history_are_trimmed_and_the_last_is_kept_whole() -> None:
    long_reply = "Inertia keeps things as they are. " * 20
    online = replace(
        V2_POLICY.online,
        context=ContextSettings(history_turns=2, history_answer_max_chars=100),
    )
    tutor = Tutor(
        chat=AnsweredOnline(long_reply), passages=(INERTIA,),
        policy=replace(V2_POLICY, online=online),
    )
    await tutor.ask("What is inertia?")
    await tutor.ask("What is the inertia of rest?")

    await tutor.ask("What is the inertia of motion?")

    system = tutor.chat.requests[-1].online.messages[0].content  # type: ignore[union-attr]
    history = system.split("<conversation_history>\n")[1].split("</conversation_history>")[0]
    first, last = history.split("Student: What is the inertia of rest?")
    assert first.rstrip().endswith("…") and len(first) < 200
    assert long_reply.strip() in last


def test_a_too_small_history_limit_is_refused() -> None:
    from ai_tutor.common.profile import ProfileError

    with pytest.raises(ProfileError, match="history_answer_max_chars"):
        ContextSettings(history_answer_max_chars=10)


def test_the_default_policy_trims_nothing() -> None:
    assert TurnPolicy().context.history_answer_max_chars is None


class Scripted(AnsweredOnline):
    """The online model, answering each request with the next scripted reply."""

    def __init__(self, replies: list[str]) -> None:
        super().__init__(replies[0])
        self.replies = list(replies)

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        if self.replies:
            self.reply = self.replies.pop(0)
        async for event in super().stream(request):
            yield event


async def test_a_whole_lesson_picks_the_right_interaction_at_each_step() -> None:
    """Greet, teach, a reply to the check-in, a new question with a practice question, its answer
    typed in the chat, a new short request right after the tutor asked something, then a
    follow-up that points back."""
    script = [
        ("hi", "Hello! What would you like to learn today?", "greeting"),
        ("What is inertia?",
         "Inertia keeps things as they are.\n\nCan you guess what happens when a bus stops?",
         "learning_practice"),
        ("we fall forward", "Exactly! Your body keeps moving forward.", "follow_up"),
        ("What is the inertia of rest?",
         ("An object at rest stays at rest.\n\nPractice question: Which has more inertia, a "
          "cricket ball or a tennis ball?"), "learning_practice"),
        ("a cricket ball", "The cricket ball has more mass, so more inertia. Want another one?",
         "practice_answer"),
        ("Explain gravity in simple words", "Gravity is the pull of the Earth.",
         "learning_practice"),
        ("Why does this happen?", "Because every mass pulls every other mass.", "follow_up"),
    ]
    tutor = Tutor(chat=Scripted([reply for _, reply, _ in script]), passages=(INERTIA,),
                  policy=V2_POLICY)

    answers = []
    for message, _, _ in script:
        finished = (await tutor.ask(message))[-1]
        assert isinstance(finished, AnswerFinished)
        answers.append(finished.answer)

    assert [r.interaction for r in tutor.log.records] == [step for _, _, step in script]
    # The practice question of a teaching turn reaches the student; the typed answer to it is
    # explained, never marked; the new request is searched on its own.
    assert answers[3].endswith("a cricket ball or a tennis ball?")
    replied = tutor.chat.requests[4].online.messages[0].content  # type: ignore[union-attr]
    assert "Do not say whether their answer is right or wrong" in replied
    queries = [q.text for q in tutor.knowledge.queries]
    assert "Explain gravity in simple words" in queries
    assert queries[-1].endswith("Why does this happen?")


@pytest.mark.parametrize(
    "message", ["Give an example from cricket", "Explain step by step", "explain it in points"]
)
def test_a_request_for_more_of_the_same_is_a_follow_up(message: str) -> None:
    assert asks_for_more(message, ["cricket"])


@pytest.mark.parametrize(
    "message", ["Give an example of photosynthesis", "Explain gravity step by step", "no"]
)
def test_a_request_naming_a_topic_is_not_more_of_the_same(message: str) -> None:
    assert not asks_for_more(message, ["cricket"])


@pytest.mark.parametrize(
    "message",
    ["Why?", "Heavier objects have less inertia, right?",
     "What are the factors that affect evaporation?", "Is it friction?"],
)
def test_a_question_is_never_taken_for_a_reply(message: str) -> None:
    from ai_tutor.tutor.interactions import is_question

    assert is_question(message)


@pytest.mark.parametrize("message", ["a cricket ball?", "because of weight", "no"])
def test_a_tentative_answer_is_not_a_question(message: str) -> None:
    from ai_tutor.tutor.interactions import is_question

    assert not is_question(message)


async def test_after_a_practice_question_a_question_is_still_a_question() -> None:
    """The eval of 23 Nov 2026: "Why?" right after a practice question was taken for its answer."""
    replies = [
        "Mass measures inertia.\n\nCan you guess which is harder to push?",
        "Inertia keeps things as they are.\n\nPractice question: Which has more inertia?",
        "Because mass resists a change in motion.",
    ]
    tutor = Tutor(chat=Scripted(replies), passages=(INERTIA,), policy=V2_POLICY)
    await tutor.ask("What is mass?")
    await tutor.ask("What is inertia?")

    await tutor.ask("Why?")

    assert [r.interaction for r in tutor.log.records] == [
        "learning_practice", "learning_practice", "follow_up",
    ]


async def test_deepseek_gets_only_the_students_words_and_its_profile_in_the_system() -> None:
    from ai_tutor.tutor import ProfileService

    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,), policy=V2_POLICY)
    tutor.privacy("agreed")
    ProfileService(tutor.store).update(
        tutor.profile.profile_id, interests=["cricket"], explain_style="steps"
    )

    await tutor.ask("What is inertia?")
    await tutor.ask("thank you")

    lesson, thanks = (r.online.messages for r in tutor.chat.requests)  # type: ignore[union-attr]
    assert lesson[1].content == "What is inertia?" and thanks[1].content == "thank you"
    assert "Teaching style: Step by step." in lesson[0].content
    assert "Interests: cricket." in lesson[0].content
