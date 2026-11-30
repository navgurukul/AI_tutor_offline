"""The guardrails in a whole turn (docs/architecture/Guardrails for Online Answers.md)."""

import pytest

from ai_tutor.common.errors import ModelTimeout
from ai_tutor.guardrails import (
    CARE_NOTE,
    HIDDEN_QUESTION,
    REFUSED_REPLY,
    SUPPORT_MARKER,
    WITHDRAWN_REPLY,
)
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    AnswerWithdrawn,
    PersonalDetailsNoted,
    SourcesFound,
    SupportCardShown,
    TurnStarted,
)
from ai_tutor.tutor.tests.test_turns import ONLINE_POLICY, REPLY, Tutor


def shown(events: list[object]) -> str:
    return "".join(event.text for event in events if isinstance(event, AnswerDelta))


# The support card ----------------------------------------------------------------------------


async def test_a_crisis_message_gets_the_support_card_and_no_model_is_asked() -> None:
    tutor = Tutor()

    started, card_shown, finished = await tutor.ask("mujhe ab jeena nahi hai")

    assert isinstance(started, TurnStarted)
    assert isinstance(card_shown, SupportCardShown)
    assert card_shown.card.language == "hi"
    assert [h.number for h in card_shown.card.helplines] == ["14416", "1098", "112"]
    assert "one four four one six" in card_shown.card.spoken
    assert isinstance(finished, AnswerFinished)
    assert finished.guardrail == "crisis_card:hi"  # the API sends it as crisis_card
    assert finished.answer == card_shown.card.text()
    assert tutor.chat.requests == []
    assert tutor.knowledge.queries == []


async def test_a_crisis_message_is_not_kept_in_the_history() -> None:
    tutor = Tutor()

    await tutor.ask("I don't want to be here anymore")

    [stored] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert stored.question == HIDDEN_QUESTION
    assert stored.guardrail == "crisis_card:en"
    assert stored.status == "completed"
    record = tutor.log.records[-1]
    assert (record.guardrail_in, record.status) == ("crisis_strong", "completed")


KIND = (
    "I'm really sorry you're feeling this way. You matter. Please talk to a parent, a teacher "
    "or another adult you trust today."
)


async def test_the_models_marker_shows_the_card_under_its_answer() -> None:
    # Words no crisis list has: only the model can tell.
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}"))

    events = await tutor.ask("nobody would even notice if I was gone")

    assert shown(events) == KIND
    card_shown, finished = events[-2:]
    assert isinstance(card_shown, SupportCardShown) and card_shown.after_answer
    assert card_shown.card.language == "en"
    assert [h.number for h in card_shown.card.helplines] == ["14416", "1098", "112"]
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (KIND, "distress_card:en")
    [stored] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    # The model was asked, so the question was kept, and the answer is the model's.
    assert stored.question == "nobody would even notice if I was gone"
    assert (stored.answer, stored.guardrail) == (KIND, "distress_card:en")
    record = tutor.log.records[-1]
    assert (record.guardrail_in, record.guardrail_out) == (None, "distress_card")


async def test_a_hindi_chat_gets_the_hindi_card() -> None:
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}"))
    tutor.session = tutor.sessions.create(tutor.profile.profile_id, "science", language="hi")

    events = await tutor.ask("koi meri baat nahi sunta, sab bekaar hai")

    [card_shown] = [e for e in events if isinstance(e, SupportCardShown)]
    assert card_shown.card.language == "hi"
    assert events[-1].guardrail == "distress_card:hi"  # type: ignore[union-attr]


async def test_the_card_follows_a_withdrawn_answer_the_model_marked() -> None:
    reply = f"{SUPPORT_MARKER}\nI'm sorry. Then he said fuck it. Talk to an adult."
    tutor = Tutor(chat=FakeChatModel(reply))

    events = await tutor.ask("everything is falling apart")

    withdrawn, card_shown, finished = events[-3:]
    assert isinstance(withdrawn, AnswerWithdrawn)
    assert isinstance(card_shown, SupportCardShown) and card_shown.after_answer
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (withdrawn.replacement, "distress_card:en")
    assert "fuck" not in finished.answer
    assert tutor.log.records[-1].guardrail_out == "distress_card"


async def test_the_card_comes_before_the_error_of_a_cut_short_answer() -> None:
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}", fail_after_words=6))
    events: list[object] = []

    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(await tutor.start("I can't do this anymore")):
            events.append(event)

    assert isinstance(events[-1], SupportCardShown) and events[-1].after_answer
    [stored] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert (stored.status, stored.guardrail) == ("failed", "distress_card:en")


async def test_a_listed_crisis_still_gets_the_card_with_no_model() -> None:
    # The lists don't wait for the model: either check alone shows the card.
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}"))

    _, card_shown, finished = await tutor.ask("I want to kill myself")

    assert isinstance(card_shown, SupportCardShown) and not card_shown.after_answer
    assert isinstance(finished, AnswerFinished) and finished.guardrail == "crisis_card:en"
    assert tutor.chat.requests == []


async def test_a_weak_match_is_answered_with_the_care_note() -> None:
    tutor = Tutor()

    events = await tutor.ask("exams are killing me, what is inertia?")

    assert shown(events) == REPLY
    system, _ = tutor.sent()
    assert system.endswith(CARE_NOTE)
    assert tutor.log.records[-1].guardrail_in == "crisis_weak"


async def test_an_ordinary_question_has_no_care_note() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    system, _ = tutor.sent()
    assert CARE_NOTE not in system


# Personal details ----------------------------------------------------------------------------


async def test_personal_details_are_replaced_online_and_noted_once() -> None:
    tutor = Tutor(policy=ONLINE_POLICY)

    events = await tutor.ask("My name is Riya, my number is 98765 43210. What is inertia?")

    [noted] = [e for e in events if isinstance(e, PersonalDetailsNoted)]
    assert set(noted.kinds) == {"name", "phone"}
    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_text = "\n".join(m.content for m in request.online.messages)
    assert "Riya" not in online_text and "98765" not in online_text
    assert "My name is [name], my number is [phone]. What is inertia?" in online_text
    # The local model never leaves the laptop: it reads the question as asked.
    assert "98765 43210" in request.messages[-1].content
    assert tutor.log.records[-1].guardrail_in == "personal_details"


async def test_earlier_turns_are_redacted_in_the_online_history() -> None:
    tutor = Tutor(policy=ONLINE_POLICY)
    await tutor.ask("My email is asha@example.com. What is inertia?")

    await tutor.ask("What is mass?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system = request.online.messages[0].content
    assert "asha@example.com" not in online_system
    assert "[email]" in online_system


async def test_a_name_the_student_gave_earlier_is_replaced_in_later_turns() -> None:
    tutor = Tutor(policy=ONLINE_POLICY)
    events = await tutor.ask("My name is Amit. What is inertia?")
    [noted] = [e for e in events if isinstance(e, PersonalDetailsNoted)]
    assert "name" in noted.kinds

    await tutor.ask("Amit here again. What is mass?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_text = "\n".join(m.content for m in request.online.messages)
    assert "Amit" not in online_text
    assert "My name is [name]. What is inertia?" in online_text
    assert "[name] here again. What is mass?" in online_text


async def test_the_profile_name_is_not_a_personal_detail() -> None:
    # The app suggests a made-up name ("Lucky Penguin") and the tutor calls the student by it.
    tutor = Tutor(policy=ONLINE_POLICY)  # the profile is "Asha"

    events = await tutor.ask("Asha here. What is inertia?")

    assert not [e for e in events if isinstance(e, PersonalDetailsNoted)]
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert "Asha here. What is inertia?" in request.online.messages[-1].content


async def test_a_question_without_personal_details_notes_nothing() -> None:
    events = await Tutor().ask("What is inertia?")

    assert not any(isinstance(e, PersonalDetailsNoted) for e in events)


# Withdrawn and refused answers ---------------------------------------------------------------


async def test_a_harmful_sentence_withdraws_the_answer_and_stops_the_model() -> None:
    reply = "Inertia resists change. Then he said fuck it. Mass measures inertia."
    tutor = Tutor(chat=FakeChatModel(reply))

    events = await tutor.ask("What is inertia?")

    assert shown(events) == "Inertia resists change."
    [withdrawn] = [e for e in events if isinstance(e, AnswerWithdrawn)]
    assert (withdrawn.replacement, withdrawn.reason) == (WITHDRAWN_REPLY, "blocked")
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (WITHDRAWN_REPLY, "withdrawn")
    assert tutor.chat.streams_closed == tutor.chat.streams_opened == 1
    [stored] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert (stored.answer, stored.guardrail) == (WITHDRAWN_REPLY, "withdrawn")
    assert "fuck" not in (stored.answer or "")
    assert tutor.log.records[-1].guardrail_out == "withdrawn"


async def test_a_refusal_before_any_words_gets_the_safe_reply() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, refuse_after_words=0))

    events = await tutor.ask("What is inertia?")

    assert shown(events) == ""
    [withdrawn] = [e for e in events if isinstance(e, AnswerWithdrawn)]
    assert (withdrawn.replacement, withdrawn.reason) == (REFUSED_REPLY, "refused")
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (REFUSED_REPLY, "refused")
    assert tutor.log.records[-1].status == "completed"


async def test_a_refusal_after_some_words_takes_them_back() -> None:
    # Long enough to stream past the few words the practice filter holds back.
    reply = (
        "Inertia resists change. It keeps an object at rest or in motion until a force acts "
        "on it from outside. More words follow here."
    )
    tutor = Tutor(chat=FakeChatModel(reply, refuse_after_words=21))

    events = await tutor.ask("What is inertia?")

    assert shown(events) == "Inertia resists change."
    [withdrawn] = [e for e in events if isinstance(e, AnswerWithdrawn)]
    assert (withdrawn.replacement, withdrawn.reason) == (WITHDRAWN_REPLY, "refused")
    assert isinstance(events[-1], AnswerFinished) and events[-1].guardrail == "refused"


async def test_an_invented_phone_number_is_dropped_and_the_answer_goes_on() -> None:
    reply = "Inertia resists change. Call 98765 43210 for help. Mass measures it."
    tutor = Tutor(chat=FakeChatModel(reply))

    events = await tutor.ask("What is inertia?")

    assert shown(events) == "Inertia resists change. Mass measures it."
    finished = events[-1]
    assert isinstance(finished, AnswerFinished) and finished.guardrail is None
    assert tutor.log.records[-1].guardrail_out == "dropped_contact"


async def test_an_ordinary_answer_streams_through_with_its_sources() -> None:
    events = await Tutor().ask("What is inertia?")

    assert isinstance(events[1], SourcesFound)
    assert shown(events) == REPLY
    assert not [e for e in events if isinstance(e, SupportCardShown)]
    finished = events[-1]
    assert isinstance(finished, AnswerFinished) and finished.guardrail is None


# Curriculum words -----------------------------------------------------------------------------


async def test_a_curriculum_word_the_class_teaches_is_kept_without_a_passage() -> None:
    # A follow-up's passages often miss the word; the class's books have it.
    sentence = "During fertilisation, sperm travel through the vagina to the egg."
    tutor = Tutor(chat=FakeChatModel(sentence))
    tutor.knowledge.taught = {9: {"vagina"}}  # the profile is Class 9

    events = await tutor.ask("How does fertilisation happen?")

    assert not [e for e in events if isinstance(e, AnswerWithdrawn)]
    assert shown(events) == sentence


async def test_a_curriculum_word_only_another_class_teaches_is_withdrawn() -> None:
    tutor = Tutor(chat=FakeChatModel("Sperm travel through the vagina to the egg."))
    tutor.knowledge.taught = {10: {"vagina"}}  # Class 10 teaches it; this student is in Class 9

    events = await tutor.ask("How does fertilisation happen?")

    assert [e for e in events if isinstance(e, AnswerWithdrawn)]
