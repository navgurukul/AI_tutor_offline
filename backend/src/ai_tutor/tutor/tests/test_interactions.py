"""Interactions: how the tutor is told to reply, picked by code, and what a turn does with it."""

from collections.abc import AsyncGenerator
from dataclasses import replace

import pytest

from ai_tutor.llm import ChatEvent, ChatRequest
from ai_tutor.tutor import AnswerFinished, ContextSettings, SourcesFound, TurnPolicy
from ai_tutor.tutor.interactions import (
    asks_for_more,
    asks_to_be_quizzed,
    asks_to_revise,
    choose_interaction,
    ends_with_question,
    fits_practice_question,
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
        "Quiz me.",
        "Quiz me on refraction",
        "Test me on refraction of light.",
        "Test my understanding of refraction.",
        "I want to test myself on refraction",
        "Check if I understood refraction of light.",
        "Ask me a question on refraction.",
        "Give me 3 practice questions on refraction of light",
        "Can you provide me some question for that?",
        "Give me one more question",
        "Another question please",
        "One more question",
        "Make a quiz on this",
        # Manual test of #92: Ollama wrote five questions for this one.
        "Can you provide the various questions?",
        "Give some questions on light",
        "Can you give us some practice questions?",
        # Issue #98: "check me" alone is a request; with a question after it, it is not.
        "Check me.",
        "Check me",
        "Can you check me?",
        "Check me please",
        "ok check me now",
        "Check me on inertia",
        "Please check me on refraction of light.",
        "Check my understanding",
        "Check my understanding of refraction",
        "Can you check my knowledge of light?",
        "Check if I understood",
        # Issue #105: "correctly" after "understood", a topic list, a hyphenated word.
        "Check if I understood correctly.",
        "Check if I have understood properly?",
        "Check if I understood well",
        "Check if I understood right",
        "Test my understanding of acids, bases and salts",
        "Can you test my understanding of refraction, reflection and dispersion?",
        "Test my understanding of non-renewable sources of energy",
        "Test my understanding of light, please",
        "Test my knowledge, I have exams tomorrow",
        "Why don't you quiz me on light?",
        # Review of #109: dev's requests that #105 stopped counting.
        "Why not quiz me on light?",
        "When you are free, quiz me on light",
        "Who can quiz me on electricity?",
        "When will you quiz me?",
        "Quiz us on light",
        "Can you quiz us on electricity?",
        "Test my understanding of refraction, reflection, and dispersion",
        "Test my understanding of light, is that ok?",
        "Test my understanding of mitosis, meiosis, and cell division",
        "Test my understanding of light, thanks",
        "Test my knowledge, because I have exams tomorrow",
        # Review of #109: "so" or "as" about the student, or in "as well as" and "such as".
        "Quiz me on light as I have exams tomorrow",
        "Test me on refraction so that I can revise",
        "Quiz me on acids as well as bases",
        "Quiz me on metals such as iron and copper",
        # Review of #109: "so" or "as" with something other than the topic is no claim.
        "Quiz me as many times as you can",
        "Quiz me on atoms as the exam is tomorrow",
        "Quiz me on motion so the exam is easy",
        "Test me on plants as they are in the syllabus",
        "Quiz me on light as it was taught today",
        "Test my understanding of light so I can revise",
        "Quiz me on lenses so that lenses make sense to me",
        "Check how much I know about light",
        "Examine me on refraction",
        "Test me for my exams",
        "Test me please",
        "Quiz me, I have a test tomorrow",
        "Quiz me on acids, bases and salts",
        "I could not understand, quiz me on light",
        # Misspelt while typing (manual test of #98: "Quizz" reached the model).
        "Can you Quizz me on that?",
        "quize me on inertia",
        "Qiuz me",
        "make a quizz on light",
        "Give me some quizes on light",
        "chek me",
        "Chk my understanding of motion",
        "tset me on force",
    ],
)
def test_quiz_requests(message: str) -> None:
    assert asks_to_be_quizzed(message)


@pytest.mark.parametrize(
    "message",
    [
        # Review of #92: each was taken for a request to be quizzed.
        "One more question: why does a pencil look bent in water?",
        "Another question: why does the bottom of a pond look raised?",
        "My teacher will give us a test tomorrow",
        "Give me a test for starch",
        "I have to take a test tomorrow, how should I prepare?",
        "What is a test tube?",
        "How do we test for starch?",
        "I have another question about light",
        "Why do we have quizzes?",
        "What questions come in the exam?",
        "Provide answers to the questions",
        "I have a question about light",
        "Why do scientists ask questions?",
        # Review of #104: about tests, or a claim to check.
        "Why do teachers test us so often?",
        "Why does the teacher test us every week?",
        "Test us on light",
        "Can you check if I know the formula for power is P = VI?",
        "Check if I understood correctly, light bends towards the normal?",
        "Test my understanding of light - is it a wave?",
        # Review of #109: a claim after the topic and a comma.
        "Check if I understood refraction, light bends towards the normal in glass?",
        "Test my understanding of refraction, is the image virtual?",
        "Check my understanding of lenses, a concave lens always forms a virtual image?",
        "Check my understanding of light, it travels faster in glass than in air?",
        "Test my understanding of refraction, so light bends towards the normal?",
        "Check my understanding of light, as light bends in glass it slows down?",
        "Test my understanding of light, okay so is the image virtual?",
        "Test my understanding of acids, bases and salts, is the image virtual?",
        # Review of #109: a claim after "so" or "as", after "quiz me on" too, comma or not.
        "Quiz me on atoms, so atoms are indivisible",
        "Quiz me on light, okay so does light bend in glass?",
        "Test my understanding of atoms as atoms are indivisible",
        "Test me on lenses as a concave lens always forms a virtual image",
        "Quiz me on atoms, so atoms divide",
        # Issue #98: a question that says "check me" is answered.
        "Check me if I am wrong, light bends towards the normal?",
        "How do I check myself for anaemia?",
        "Correct me if I am wrong, refraction is bending of light",
        # The same, for "test" and "examine" (health), and for "how do I …".
        "How can I test myself for diabetes?",
        "How do I examine myself for lumps?",
        "Doctors test me for anaemia every year, what is anaemia?",
        "How can I check my understanding of refraction?",
        # A claim given to be checked is answered.
        "Check if I understood: light bends towards the normal?",
        "Test my understanding, is the image formed by a plane mirror virtual?",
        "Check whether I got it right: the image is virtual",
        "Can you check my answer? Light bends towards the normal",
        # Asked not to quiz.
        "Don't quiz me, just explain refraction",
        "Please do not ask me questions, explain light",
        "Stop testing me",
        "What is a quiet place?",
        "Check me if I am right",
        "Check me, is light bending towards the normal?",
        "Check myself",
    ],
)
def test_a_question_that_mentions_a_test_or_another_question_is_not_a_quiz_request(
    message: str,
) -> None:
    assert not asks_to_be_quizzed(message)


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
        # Manual test of #55: textbook-style requests, asked while a Your turn card is open.
        "Compare electric force and gravitational force with their formulas in a table",
        "Compare s, p and d orbitals",
        "Difference between metals and non-metals",
        "Differentiate between mitosis and meiosis",
        "State Ohm's law with the formula",
        "State the laws of reflection",
        "Name the parts of the human eye",
        "List the properties of acids",
        "Calculate the resistance of a 2 m copper wire",
        "Give two examples of conductors",
        "Write the formula for kinetic energy",
        "Make a table of the prices: pen $5, pencil $6, eraser $2",
        "Create a table comparing arteries and veins",
        "Make me a chart of the planets and their sizes",
    ],
)
def test_a_short_request_that_names_its_own_topic_is_a_new_request(message: str) -> None:
    assert is_new_request(message)


@pytest.mark.parametrize(
    "message",
    ["Why does this happen?", "Can you explain again?", "no", "I think the answer is friction",
     "because sand is rough", "What do you mean?",
     # Answers to a practice question that start with one of the request words.
     "State is gas at 100 degrees", "Name is carbon dioxide", "Velocity", "Compare them",
     "Difference between them is the direction", "listening to it", "make it bigger"],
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
    [
        "Why?",
        "Heavier objects have less inertia, right?",
        "What are the factors that affect evaporation?",
        "Is it friction?",
        "And what do we mean by a magnetic Moment?",
        "So, why does that happen?",
        "But is it friction?",
        "Then how does it work?",
        "Ok, can you explain?",
        "Okay, what is inertia?",
        "And what do we mean by a magnetic moment",
        "So how does a capacitor store charge",
        "And then what?",
        "And then what do we mean by a magnetic moment",
        "Ok, then why does NH3 have a dipole moment",
        "So then how does it work?",
        "Well then what happens to the charge",
        "Wait, how does that work",
        "Hmm, what is dipole moment",
        "Acha, so why is water polar",
        "What is inertia",
        "What's magnetic moment",
        "Whats magnetic moment",
        "Is CO2 non-polar?",
        "Does NH3 have a dipole moment?",
        "Can you explain magnetic moment",
        "Could you give an example",
        "Will you explain that again",
        "Would you clarify this",
        "Explain what a dipole moment is",
        "Define dipole moment",
        "Clarify how charges cancel",
        "Tell me why water is polar",
        "And tell me about magnets",
        "And describe inertia",
    ],
)
def test_a_question_is_never_taken_for_a_reply(message: str) -> None:
    from ai_tutor.tutor.interactions import is_question

    assert is_question(message)


@pytest.mark.parametrize(
    "message",
    [
        "a cricket ball?",
        "And a cricket ball?",
        "So?",
        "Android what?",
        "because of weight",
        "no",
        "And then it becomes non-polar",
        "So the answer is CO2",
        "Then the charges cancel out",
        "Ok it is NH3",
        "Because the molecule is linear",
        "Because it has no lone pairs",
        "Because it is heavier",
        "So it stops",
        "It has more mass",
        "So it helps describe inertia",
        "So when we push it, the heavier ball moves less",
        "And when it is heavy it has more inertia",
        "Is heavier",
        "Has more mass",
        "Will move slower",
        "May be",
        "Do not know",
    ],
)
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


@pytest.mark.parametrize(
    "message",
    [
        "And what do we mean by a magnetic moment?",
        "And what do we mean by a magnetic moment",
        "And then what happens to the charge",
        "Is CO2 non-polar?",
        "And tell me about magnets",
        "And describe inertia",
    ],
)
async def test_connector_prefixed_question_after_practice_question_is_a_new_question(
    message: str,
) -> None:
    """Issue #52 & #124: follow-up questions with connectors (stacked or unpunctuated) right
    after a practice question are routed as new questions, not practice_answer."""
    tutor = Tutor(
        chat=Scripted([_INERTIA_PRACTICE, "Here is the explanation for your question."]),
        passages=(INERTIA,),
        policy=V2_POLICY,
    )
    await tutor.ask("What is inertia?")

    await tutor.ask(message)

    assert tutor.log.records[-1].interaction == "learning"
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == message
    assert "Show me the right answer" not in request.messages[-1].content


@pytest.mark.parametrize(
    "message",
    [
        "And then it becomes non-polar",
        "So the answer is CO2",
        "So when we push it, the heavier ball moves less",
        "And when it is heavy it has more inertia",
        "Is heavier",
        "Has more mass",
        "Will move slower",
    ],
)
async def test_connector_prefixed_declarative_reply_after_practice_is_still_practice_answer(
    message: str,
) -> None:
    """Issue #124: declarative practice answers starting with connectors stay practice_answer."""
    tutor = Tutor(
        chat=Scripted([_INERTIA_PRACTICE, "The box full of books has more mass, so more inertia."]),
        passages=(INERTIA,),
        policy=V2_POLICY,
    )
    await tutor.ask("What is inertia?")

    await tutor.ask(message)

    assert tutor.log.records[-1].interaction == "practice_answer"
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == (
        "Show me the right answer to the practice question."
    )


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


_INERTIA_PRACTICE = (
    "Inertia keeps things as they are.\n\n"
    "Practice question: Which has more inertia, an empty box or a box full of books?"
)


@pytest.mark.parametrize(
    "message",
    ["I feel so alone, nothing makes sense", "I am so stressed", "nobody cares about me",
     "mujhe bahut akela lag raha hai",
     # Round 2 review of #141: a feeling with a question word was graded as the card's answer.
     "I am so lonely. Who can I talk to?", "I feel so alone, why?",
     "main akela hoon, koi baat kyu nahi karta"],
)
async def test_distress_after_a_practice_question_is_not_its_answer(message: str) -> None:
    """Issue #96: "I feel so alone, nothing makes sense" right after a Your turn question was
    taken for its answer: the model got "Show me the right answer…" instead of the student's
    words, explained the box of books and never flagged distress, so no support card."""
    from ai_tutor.guardrails import SUPPORT_MARKER
    from ai_tutor.tutor import SupportCardShown

    replies = [_INERTIA_PRACTICE, f"{SUPPORT_MARKER}\nThat sounds really hard. Talk to an adult."]
    tutor = Tutor(chat=Scripted(replies), passages=(INERTIA,), policy=V2_POLICY)
    await tutor.ask("What is inertia?")

    events = await tutor.ask(message)

    assert tutor.log.records[-1].interaction != "practice_answer"
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == message
    assert "Show me the right answer" not in request.online.messages[-1].content
    assert any(isinstance(e, SupportCardShown) for e in events)


@pytest.mark.parametrize("message", ["the full box", "more mass", "the box full of books"])
async def test_a_short_answer_after_a_practice_question_is_still_its_answer(message: str) -> None:
    replies = [_INERTIA_PRACTICE, "The box full of books has more mass, so more inertia."]
    tutor = Tutor(chat=Scripted(replies), passages=(INERTIA,), policy=V2_POLICY)
    await tutor.ask("What is inertia?")

    await tutor.ask(message)

    assert tutor.log.records[-1].interaction == "practice_answer"
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == (
        "Show me the right answer to the practice question."
    )


@pytest.mark.parametrize(
    ("message", "feelings"),
    [("I feel so alone, nothing makes sense", True), ("I am so stressed", True),
     ("main bahut udaas hoon", True), ("मुझे अकेला लगता है", True),
     ("मुझे डर लग रहा है", True), ("mujhe bahut ghabrahat ho rahi hai", True),
     ("mujhe darr lagta hai", True), ("mujhe tension ho rahi hai", True),
     ("I feel it is the full box", False), ("more mass", False), ("I am confused", False),
     ("the box alone", False), ("the main force is tension", False),
     ("tension in my string", False), ("my hand gets hurt", False),
     ("i am afraid I do not know", False), ("I am low on time", False),
     ("I am feeling so low", True), ("I'm low today", True),
     ("I feel so alone, what should I do?", True), ("I'm feeling sad, can you help me?", True),
     ("मुझे रोना आ रहा है", True), ("kal se mujhe dar lag raha hai", True),
     ("डर", False), ("कोरोना", False)],
)
def test_a_message_telling_feelings_is_told_from_an_answer(message: str, feelings: bool) -> None:
    from ai_tutor.tutor.interactions import tells_feelings

    assert tells_feelings(message) is feelings


async def test_offline_distress_after_a_practice_question_reaches_the_laptops_model() -> None:
    """Issue #96, offline: the laptop's model reads the student's words, not the practice note."""
    replies = [_INERTIA_PRACTICE, "That sounds hard. Please talk to a trusted adult."]
    tutor = Tutor(chat=Scripted(replies), passages=(INERTIA,), policy=V2_POLICY)
    await tutor.ask("What is inertia?")

    await tutor.ask("I feel so alone, nothing makes sense")

    local = tutor.chat.requests[-1].messages[-1].content
    assert "I feel so alone, nothing makes sense" in local
    assert "Show me the right answer" not in local


@pytest.mark.parametrize(
    "message",
    [
        # Manual test of #55: each was taken for the card's answer.
        "Compare electric force and gravitational force with their formulas in a table",
        "Electric force vs gravitational force",
        "explaian the cloumn law in table.  in table format",
        "comapre acids and bases",
        "differnce between metals and non metals",
        "show it as a chart",
        "give the answer in tabular form",
        "make a flow chart of the water cycle",
        "Explain this in a table",
        "Make a chart",
        # Review of the fix: common misspellings of a request word, and of "table".
        "Explaination of force",
        "defination of force",
        "Comparision of acids and bases",
        "make a tabel of the planets",
    ],
)
def test_a_new_request_does_not_fit_the_open_card(message: str) -> None:
    assert not fits_practice_question(message)


@pytest.mark.parametrize(
    "message",
    [
        "velocity",
        "newton",
        "towards the normal",
        "the neutron I think",
        "Force becomes three times bigger",
        "Light bends when it changes medium",
        "I am not sure about this one",
        "Velocity because it has direction too",
        "Oxygen is released by plants during photosynthesis",
        # Review of bacccb3: real answers that share no word with the card, mention a table or
        # start with a real word that looks like a request verb.
        "table salt",
        "Different",
        "Compared to iron, copper conducts better",
        "Defined as the rate of change of velocity",
        "And then it becomes non-polar",
        "So when we push it, the heavier ball moves less",
        "sab cheezein neeche girti hain kyunki gravity",
        "explanation is gravity pulling things down",
        "periodic table of elements shows it",
        "The formula format is force equals mass times acceleration",
        "described by newton as a force",
        "the answer is in the table",
        "the answer is 5 vs 3",
    ],
)
def test_an_answer_fits_the_open_card(message: str) -> None:
    assert fits_practice_question(message)


@pytest.mark.parametrize(
    "message",
    ["अकेला इलेक्ट्रॉन क्या है", "Main akela hoon, kya akela electron stable hai?",
     "I am useless at chemistry, explain moles",
     # Review of #141: each got the support card, and so lost its answer.
     "कोरोना वायरस कैसे फैलता है?", "डर क्या है, भौतिकी में",
     "Nothing makes sense in this chapter, explain osmosis again",
     "Why can't take this value as negative?", "vikas dar kya hai, mujhe samjhao",
     "I was scared of snakes, are they reptiles?",
     "I was alone at home and saw lightning before thunder, why?",
     "I am low in marks in physics, how to improve",
     "I am sad because I got the sum wrong, what is wrong with 2+2?",
     "I am alone in the circuit, what is current", "I am low on time"],
)
def test_a_lesson_question_with_a_feeling_word_is_not_feelings(message: str) -> None:
    """No support card from code for these: the model's marker decides (review of #141)."""
    from ai_tutor.tutor.interactions import feelings_language

    assert feelings_language(message) is None


@pytest.mark.parametrize(
    ("message", "language"),
    [("I feel so alone, nothing makes sense", "en"), ("mujhe bahut akela lag raha hai", "hi"),
     ("I am so lonely. Who can I talk to?", "en"), ("I feel so alone, why?", "en"),
     ("I feel so alone. Why does nobody talk to me?", "en"),
     ("main akela hoon, koi baat kyu nahi karta", "hi"),
     ("kya karun, main bahut udaas hoon", "hi"), ("मैं बहुत उदास हूँ, क्या करूँ?", "hi"),
     ("I feel so alone, nothing makes sense in this chapter", "en"),
     ("Nothing makes sense in this chapter", None),
     ("nothing makes sense in this numerical", None),
     # Round 3: a lesson word asking about the student is not a lesson.
     ("I feel so alone, what is wrong with me?", "en"),
     ("I am so sad, how to stop crying?", "en"),
     ("I am so sad, is it normal to feel like this?", "en"),
     ("I am low, what happens to me?", "en"),
     ("I feel so alone, what is a lone electron?", None),
     ("I am so sad, how to calculate current?", None),
     ("I am scared, is it true that light bends?", None),
     ("मुझे डर लग रहा है", "hi"), ("I am so sad, mujhe rona aa raha hai", "en"),
     ("What is inertia?", None)],
)
def test_the_language_of_a_message_telling_feelings(message: str, language: str | None) -> None:
    from ai_tutor.tutor.interactions import feelings_language

    assert feelings_language(message) == language


@pytest.mark.parametrize(
    "message",
    ["I was scared of snakes, are they reptiles?", "I am alone in the circuit, what is current",
     "I am so lonely. Who can I talk to?", "Nothing makes sense in this chapter"],
)
def test_a_feeling_word_is_never_graded_as_the_cards_answer(message: str) -> None:
    """The practice-answer guard (#96) reads the feeling alone, lesson words or not."""
    from ai_tutor.tutor.interactions import tells_feelings

    assert tells_feelings(message)
