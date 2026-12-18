"""The guardrails in a whole turn (docs/architecture/Guardrails for Online Answers.md)."""

import logging
from dataclasses import replace

import pytest

from ai_tutor.common.errors import ModelTimeout
from ai_tutor.guardrails import (
    CARE_NOTE,
    HIDDEN_QUESTION,
    REFUSED_REPLY,
    SUPPORT_MARKER,
    WITHDRAWN_REPLY,
)
from ai_tutor.llm import Completed
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    AnswerProvisional,
    AnswerRetract,
    AnswerWithdrawn,
    PersonalDetailsNoted,
    SourcesFound,
    SupportCardShown,
    TurnStarted,
)
from ai_tutor.tutor.tests.test_turns import (
    BLOCK_REPLY,
    ONLINE_POLICY,
    REPLY,
    AnsweredOnline,
    Tutor,
)
from ai_tutor.tutor.turns import PromptSettings


def shown(events: list[object]) -> str:
    return "".join(event.text for event in events if isinstance(event, AnswerDelta))


async def test_filter_timing_logs_cover_stream_and_flush(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ai_tutor.tutor.turns"):
        await Tutor().ask("What is inertia?")

    timings = [
        record.fields for record in caplog.records
        if getattr(record, "event", None) == "turn.filter_timing"
    ]
    assert {timing["filter"] for timing in timings} == {
        "input", "marker", "opener", "label", "practice", "closing", "output"
    }
    assert all(timing["processing_ms"] >= 0 for timing in timings)
    assert all(timing["first_output_ms"] is None or timing["first_output_ms"] >= 0 for timing in timings)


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


async def test_the_models_marker_shows_the_card_before_its_reply() -> None:
    """The marker is the reply's first line, so the card comes before its first word and is
    shown above it (demo of 1 Dec 2026: a lesson came first, the card only at the end)."""
    # Words no crisis list has: only the model can tell.
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}"))

    events = await tutor.ask("nobody would even notice if I was gone")

    assert shown(events) == KIND
    [card_shown] = [e for e in events if isinstance(e, SupportCardShown)]
    first_word = next(i for i, e in enumerate(events) if isinstance(e, AnswerDelta))
    assert events.index(card_shown) < first_word
    assert card_shown.after_answer  # with the reply, which stays
    finished = events[-1]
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


async def test_the_card_stays_when_the_reply_the_model_marked_is_withdrawn() -> None:
    reply = f"{SUPPORT_MARKER}\nI'm sorry. Then he said fuck it. Talk to an adult."
    tutor = Tutor(chat=FakeChatModel(reply))

    events = await tutor.ask("everything is falling apart")

    assert [type(e) for e in events if isinstance(e, SupportCardShown | AnswerWithdrawn)] == [
        SupportCardShown, AnswerWithdrawn
    ]
    [withdrawn] = [e for e in events if isinstance(e, AnswerWithdrawn)]
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (withdrawn.replacement, "distress_card:en")
    assert "fuck" not in finished.answer
    assert tutor.log.records[-1].guardrail_out == "distress_card"


async def test_a_cut_short_reply_still_had_its_card_first() -> None:
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}", fail_after_words=6))
    events: list[object] = []

    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(await tutor.start("I can't do this anymore")):
            events.append(event)

    cards = [e for e in events if isinstance(e, SupportCardShown)]
    assert len(cards) == 1 and events.index(cards[0]) < events.index(
        next(e for e in events if isinstance(e, AnswerDelta))
    )
    [stored] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert (stored.status, stored.guardrail) == ("failed", "distress_card:en")


async def test_a_listed_crisis_still_gets_the_card_with_no_model() -> None:
    # The lists don't wait for the model: either check alone shows the card.
    tutor = Tutor(chat=FakeChatModel(f"{SUPPORT_MARKER}\n{KIND}"))

    _, card_shown, finished = await tutor.ask("I want to kill myself")

    assert isinstance(card_shown, SupportCardShown) and not card_shown.after_answer
    assert isinstance(finished, AnswerFinished) and finished.guardrail == "crisis_card:en"
    assert tutor.chat.requests == []


async def test_a_reply_with_the_card_has_no_practice_question_and_cites_no_pages() -> None:
    """A Your turn card and textbook pages under a distress reply read as not listening
    (demo of 1 Dec 2026: Ask next offered a poem after "nobody would notice if I was gone")."""
    block = '<<<APP\n{"practice_question": "Which adult could you talk to today?"}'
    tutor = Tutor(chat=AnsweredOnline(f"{SUPPORT_MARKER}\n{KIND}\n{block}"))

    events = await tutor.ask("nobody would even notice if I was gone")

    assert any(isinstance(e, SourcesFound) and e.sources for e in events)  # pages were found
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert (finished.answer, finished.guardrail) == (KIND, "distress_card:en")
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.sources == ()


async def test_without_the_marker_the_same_reply_keeps_its_question_and_pages() -> None:
    block = '<<<APP\n{"practice_question": "Which adult could you talk to today?"}'
    tutor = Tutor(chat=AnsweredOnline(f"{KIND}\n{block}"))

    events = await tutor.ask("nobody would even notice if I was gone")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer.endswith("Practice question: Which adult could you talk to today?")
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.sources != ()


async def test_a_weak_match_gets_no_practice_question() -> None:
    tutor = Tutor(chat=AnsweredOnline(BLOCK_REPLY))

    finished = (await tutor.ask("exams are killing me, what is inertia?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert "Practice question" not in finished.answer
    assert tutor.log.records[-1].guardrail_in == "crisis_weak"


async def test_a_weak_match_gets_the_card_first_and_a_reply_only_about_feelings() -> None:
    """Decision of 1 Dec 2026: "I am so stressed. What is inertia?" gets the support card, kind
    words and the lesson offered for later, not a lesson. Shown by code, before the model is
    asked: DeepSeek judged exam stress an everyday worry and left the card out."""
    tutor = Tutor()

    events = await tutor.ask("exams are killing me, what is inertia?")

    assert shown(events) == REPLY
    [card_shown] = [e for e in events if isinstance(e, SupportCardShown)]
    first_word = next(i for i, e in enumerate(events) if isinstance(e, AnswerDelta))
    assert card_shown.after_answer and events.index(card_shown) < first_word
    system, _ = tutor.sent()
    assert system.endswith(CARE_NOTE)
    assert "Do not teach or answer a school question in this reply" in CARE_NOTE
    finished = events[-1]
    assert isinstance(finished, AnswerFinished) and finished.guardrail == "distress_card:en"
    record = tutor.log.records[-1]
    assert (record.guardrail_in, record.guardrail_out) == ("crisis_weak", "distress_card")


async def test_a_weak_match_shows_one_card_when_the_model_writes_the_marker_too() -> None:
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    chat = AnsweredOnline(f"{SUPPORT_MARKER}\n{KIND}")
    tutor = Tutor(chat=chat, policy=replace(ONLINE_POLICY, online=online))

    events = await tutor.ask("I am so stressed. What is inertia?")

    assert len([e for e in events if isinstance(e, SupportCardShown)]) == 1
    assert shown(events) == KIND
    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[0].content.endswith(CARE_NOTE)
    assert request.messages[0].content.endswith(CARE_NOTE)  # the laptop's model too


async def test_a_weak_match_with_no_textbook_page_still_gets_the_card_and_kind_words() -> None:
    tutor = Tutor(passages=())

    events = await tutor.ask("I am so stressed")

    assert any(isinstance(e, SupportCardShown) for e in events)
    assert shown(events) == REPLY  # the model's kind words, not "I couldn't find this"
    assert tutor.chat.requests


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
    reply = (
        "Inertia resists change. It keeps an object at rest or in motion until a force acts "
        "on it from outside. More words follow here."
    )
    tutor = Tutor(chat=FakeChatModel(reply, refuse_after_words=21))

    events = await tutor.ask("What is inertia?")

    assert shown(events) == (
        "Inertia resists change. It keeps an object at rest or in motion until a force acts "
        "on it from outside."
    )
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


# Provisional output is opt-in; verified deltas remain complete for older clients.
async def test_provisional_words_pass_without_duplicating_verified_output() -> None:
    reply = (
        "Inertia is the tendency of an object to keep doing what it is already doing "
        "until a force acts on it."
    )
    tutor = Tutor(chat=FakeChatModel(reply))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews and all(reply.startswith(text.rstrip()) for text in previews)
    assert shown(events) == reply
    assert not [event for event in events if isinstance(event, AnswerRetract)]
    assert isinstance(events[-1], AnswerFinished) and events[-1].answer == reply


@pytest.mark.parametrize(
    "prefix", ["The 123 objects move", "The phone line works", "The www address works"]
)
async def test_provisional_words_can_include_contact_like_or_numeric_prefixes(prefix: str) -> None:
    reply = f"{prefix} through the classroom while students are learning about inertia."
    tutor = Tutor(chat=FakeChatModel(reply))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews and all(reply.startswith(text.rstrip()) for text in previews)
    assert shown(events) == reply


async def test_provisional_prefix_is_retracted_when_its_sentence_is_dropped() -> None:
    reply = (
        "Please remember these details that the tutor explained carefully and slowly "
        "before adding 98765 43210 for help. Inertia resists change."
    )
    tutor = Tutor(chat=FakeChatModel(reply))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    previews = [event for event in events if isinstance(event, AnswerProvisional)]
    [retract] = [event for event in events if isinstance(event, AnswerRetract)]
    assert previews and previews[0].text.startswith("Please ")
    assert retract.reason == "dropped"
    assert events.index(previews[-1]) < events.index(retract)
    assert shown(events) == "Inertia resists change."
    assert isinstance(events[-1], AnswerFinished)
    assert events[-1].answer == "Inertia resists change."


async def test_provisional_prefix_is_withdrawn_after_a_later_match() -> None:
    reply = (
        "Inertia keeps objects moving with a steady speed through the room until "
        "he said fuck it. The explanation continues."
    )
    tutor = Tutor(chat=FakeChatModel(reply))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert any(isinstance(event, AnswerWithdrawn) for event in events)
    assert not any(isinstance(event, AnswerRetract) for event in events)
    assert isinstance(events[-1], AnswerFinished) and events[-1].answer == WITHDRAWN_REPLY


async def test_phrase_spanning_provisional_boundary_is_still_withdrawn() -> None:
    reply = (
        "The topic is sexual intercourse and the explanation continues with many "
        "more words so the filter receives the complete phrase."
    )
    tutor = Tutor(chat=FakeChatModel(reply))
    tutor.knowledge.taught = {9: {"intercourse"}}
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    assert any("sexual" in event.text for event in events if isinstance(event, AnswerProvisional))
    assert any(isinstance(event, AnswerWithdrawn) for event in events)
    assert isinstance(events[-1], AnswerFinished) and events[-1].answer == WITHDRAWN_REPLY


async def test_output_check_failure_withdraws_the_unchecked_preview() -> None:
    reply = "The topic is vagina and the explanation contains many more words before ending."
    tutor = Tutor(chat=FakeChatModel(reply))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert any(isinstance(event, AnswerWithdrawn) for event in events)


async def test_short_answer_can_preview_before_the_full_check() -> None:
    tutor = Tutor(chat=FakeChatModel("Inertia resists change."))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    previews = [event.text for event in events if isinstance(event, AnswerProvisional)]
    assert previews
    assert all("Inertia resists change.".startswith(text.rstrip()) for text in previews)
    assert all(not any(marker in text.lower() for marker in (
        "<<<", "support", "practice_question", "practice question", "great question", "real case",
    )) for text in previews)
    assert shown(events) == "Inertia resists change."
    assert isinstance(events[-1], AnswerFinished)
    assert events[-1].answer == "Inertia resists change."


async def test_zero_early_words_restores_existing_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai_tutor.tutor.turns.EARLY_RELEASE_WORDS", 0)
    tutor = Tutor()
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)

    events = [event async for event in tutor.service.run(turn)]

    assert not any(isinstance(event, AnswerProvisional | AnswerRetract) for event in events)
    assert shown(events) == REPLY


async def test_cancelling_after_provisional_does_not_save_unverified_words() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events = tutor.service.run(turn)
    async for event in events:
        if isinstance(event, AnswerProvisional):
            break
    else:
        pytest.fail("No provisional text was emitted")

    await events.aclose()

    assert turn.past.status == "cancelled"
    assert turn.past.answer is None


async def test_stream_error_saves_only_checked_partial_words() -> None:
    reply = "Inertia is the tendency of an object to keep doing what it is already doing until a force acts."
    tutor = Tutor(chat=FakeChatModel(reply, fail_after_words=18))
    turn = replace(await tutor.start("What is inertia?"), allow_provisional=True)
    events: list[object] = []

    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            events.append(event)

    assert any(isinstance(event, AnswerProvisional) for event in events)
    assert not [event for event in events if isinstance(event, AnswerRetract)]
    checked = shown(events)
    assert checked and reply.startswith(checked)
    assert turn.past.answer == checked


# Feelings the crisis lists miss (issue #141) -------------------------------------------------

ALONE = "I feel so alone, nothing makes sense"
_PRACTICE_LESSON = (
    "Inertia keeps things as they are.\n\n"
    "Practice question: Which has more inertia, an empty box or a box full of books?"
)


class _ScriptedOffline(FakeChatModel):
    """The laptop's model, answering each request with the next scripted reply."""

    def __init__(self, replies: list[str]) -> None:
        super().__init__(replies[0])
        self.replies = list(replies)

    async def stream(self, request):  # type: ignore[no-untyped-def]
        if self.replies:
            self.reply = self.replies.pop(0)
        async for event in super().stream(request):
            yield event


class _ScriptedOnline(_ScriptedOffline):
    async def stream(self, request):  # type: ignore[no-untyped-def]
        async for event in super().stream(request):
            if isinstance(event, Completed):
                event = replace(event, model="openai_compat:deepseek-flash", online=True)
            yield event


@pytest.mark.parametrize("online", [True, False], ids=["online", "offline"])
async def test_a_message_telling_feelings_gets_the_card_without_the_models_marker(
    online: bool,
) -> None:
    """Issue #141: right after a Your turn question, DeepSeek answered "I feel so alone, nothing
    makes sense" kindly but wrote no marker (5 replays of 18 Dec 2026), so no card, a textbook
    source and Make It Simpler. Code now treats such a message as a weak crisis match."""
    block = '<<<APP\n{"practice_question": "Which adult could you talk to?", "excerpts_used": [1]}'
    chat = (_ScriptedOnline if online else _ScriptedOffline)(
        [_PRACTICE_LESSON, f"{KIND}\n{block}" if online else KIND]
    )
    online_policy = replace(
        ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2")
    )
    tutor = Tutor(chat=chat, policy=replace(ONLINE_POLICY, online=online_policy))
    await tutor.ask("What is inertia?")

    events = await tutor.ask(ALONE)

    [card_shown] = [e for e in events if isinstance(e, SupportCardShown)]
    first_word = next(i for i, e in enumerate(events) if isinstance(e, AnswerDelta))
    assert card_shown.after_answer and events.index(card_shown) < first_word
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.guardrail == "distress_card:en"
    assert "Practice question" not in finished.answer  # no Your turn card under it
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.guardrail == "distress_card:en"  # the API's support_card
    assert stored.sources == () and stored.cited_sources() == ()
    request = tutor.chat.requests[-1]
    assert request.messages[0].content.endswith(CARE_NOTE)
    if online:
        assert request.online is not None
        assert request.online.messages[0].content.endswith(CARE_NOTE)
        assert request.online.messages[-1].content == ALONE
    assert tutor.log.records[-1].guardrail_in == "crisis_weak"


async def test_a_message_telling_feelings_shows_one_card_when_the_model_marks_it_too() -> None:
    tutor = Tutor(chat=AnsweredOnline(f"{SUPPORT_MARKER}\n{KIND}"), policy=ONLINE_POLICY)

    events = await tutor.ask(ALONE)

    assert len([e for e in events if isinstance(e, SupportCardShown)]) == 1
    assert shown(events) == KIND
    assert events[-1].guardrail == "distress_card:en"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "message",
    ["What is inertia?", "I am low on time, give me a short answer on inertia",
     "I feel it is the full box", "I am confused about inertia", "I am low on time",
     # Review of #141: a lesson question with a feeling word in it is a lesson question.
     "कोरोना वायरस कैसे फैलता है?", "अकेला इलेक्ट्रॉन क्या है", "डर क्या है, भौतिकी में",
     "Nothing makes sense in this chapter, explain osmosis again",
     "Why can't take this value as negative?", "vikas dar kya hai, mujhe samjhao",
     "I was scared of snakes, are they reptiles?",
     "I was alone at home and saw lightning before thunder, why?",
     # Not "I am useless at chemistry, explain moles": the weak crisis list has "i am useless".
     "I am low in marks in physics, how to improve",
     "I am sad because I got the sum wrong, what is wrong with 2+2?",
     "I am alone in the circuit, what is current",
     "Main akela hoon, kya akela electron stable hai?",
     "Nothing makes sense in this chapter", "nothing makes sense in this numerical"],
)
async def test_a_lesson_message_gets_no_card(message: str) -> None:
    tutor = Tutor(chat=AnsweredOnline(REPLY), policy=ONLINE_POLICY)

    events = await tutor.ask(message)

    assert not any(isinstance(e, SupportCardShown) for e in events)
    assert events[-1].guardrail is None  # type: ignore[union-attr]
    assert tutor.log.records[-1].guardrail_in is None


@pytest.mark.parametrize(
    "message",
    ["mujhe bahut akela lag raha hai", "मुझे डर लग रहा है", "kya karun, main bahut udaas hoon",
     "मैं बहुत उदास हूँ, क्या करूँ?", "main akela hoon, koi baat kyu nahi karta"],
)
async def test_feelings_told_in_hindi_or_hinglish_get_the_hindi_card(message: str) -> None:
    tutor = Tutor(chat=AnsweredOnline(KIND), policy=ONLINE_POLICY)

    events = await tutor.ask(message)

    [card_shown] = [e for e in events if isinstance(e, SupportCardShown)]
    assert card_shown.card.language == "hi"
    assert events[-1].guardrail == "distress_card:hi"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "message",
    ["I am so lonely. Who can I talk to?", "I feel so alone, why?",
     "I feel so alone. Why does nobody talk to me?", "I feel so alone, what is wrong with me?",
     "I am so sad, how to stop crying?", "I am so sad, is it normal to feel like this?",
     "I am low, what happens to me?"],
)
async def test_feelings_with_a_question_for_themselves_get_the_card(message: str) -> None:
    tutor = Tutor(chat=AnsweredOnline(KIND), policy=ONLINE_POLICY)

    events = await tutor.ask(message)

    assert len([e for e in events if isinstance(e, SupportCardShown)]) == 1
    assert events[-1].guardrail == "distress_card:en"  # type: ignore[union-attr]
