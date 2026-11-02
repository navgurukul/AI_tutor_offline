"""TurnService against the fakes: the turn's events, the gate, stopping, and its record."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from ai_tutor.common import logs
from ai_tutor.common.errors import (
    ModelTimeout,
    ModelUnavailable,
    ProfileNotFound,
    SessionNotFound,
    TranslationUnavailable,
    TurnInProgress,
)
from ai_tutor.common.telemetry import PromptCapture, TurnRecord
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm import ChatEvent, ChatRequest, Completed
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.rag import Passage
from ai_tutor.rag.testing import FakeKnowledgeBase
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.translation.testing import FakeTranslator
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    ProfileService,
    SessionService,
    SourcesFound,
    TurnEvent,
    TurnPolicy,
    TurnService,
    TurnStarted,
)
from ai_tutor.tutor.turns import AcceptedTurn

REPLY = "Inertia is the tendency of an object to keep doing what it is already doing."
INERTIA = Passage(
    chunk_id="cbse-2026-g9-science:116",
    text=(
        "The first law of motion is stated as: An object remains in a state of rest or of "
        "uniform motion in a straight line unless compelled to change that state by an applied "
        "force. In other words, all objects resist a change in their state of motion. In a "
        "qualitative way, the tendency of undisturbed objects to stay at rest or to keep moving "
        "with the same velocity is called inertia. This is why, the first law of motion is also "
        "known as the law of inertia. Clearly, heavier or more massive objects offer larger "
        "inertia. Quantitatively, the inertia of an object is measured by its mass. We may thus "
        "relate inertia and mass as follows: Inertia is the natural tendency of an object to "
        "resist a change in its state of motion or of rest. The mass of an object is a measure "
        "of its inertia."
    ),
    book_id="cbse-2026-g9-science",
    title="Science, Class 9",
    grade=9,
    subject="science",
    chapter="Force and Laws of Motion",
    heading="First Law of Motion",
    page_start=116,
    page_end=116,
    library="curated",
    distance=0.5,
)


class RecordingTurnLog:
    def __init__(self, captures_prompts: bool = False) -> None:
        self.captures_prompts = captures_prompts
        self.records: list[TurnRecord] = []
        self.logged_as: list[str | None] = []  # the turn id each record's log line carries
        self.captures: list[PromptCapture] = []

    def record(self, turn: TurnRecord) -> None:
        self.records.append(turn)
        self.logged_as.append(logs.turn_id.get())

    def capture(self, prompt: PromptCapture) -> None:
        self.captures.append(prompt)


class Tutor:
    """A TurnService on the fakes and an in-memory store, with one profile and session open."""

    def __init__(
        self,
        chat: FakeChatModel | None = None,
        passages: tuple[Passage, ...] = (INERTIA,),
        policy: TurnPolicy | None = None,
        captures_prompts: bool = False,
        translator: FakeTranslator | None = None,
    ) -> None:
        self.chat = chat or FakeChatModel(REPLY)
        self.knowledge = FakeKnowledgeBase(passages)
        self.store = SqliteTutorStore(":memory:")
        self.sessions = SessionService(self.store)
        self.log = RecordingTurnLog(captures_prompts)
        self.translator = translator
        self.service = TurnService(
            self.chat, self.knowledge, self.sessions, policy or TurnPolicy(), self.log, translator
        )
        self.profile = ProfileService(self.store).create("Asha", 9)
        self.session = self.sessions.create(self.profile.profile_id, "science")

    async def start(
        self,
        question: str,
        session_id: str | None = "",
        subject: str | None = None,
        language: str | None = None,
    ) -> AcceptedTurn:
        """In the open session unless another (or None, for a new one) is named."""
        return await self.service.start(
            self.profile.profile_id,
            self.session.session_id if session_id == "" else session_id,
            question,
            subject=subject,
            language=language,
        )

    def turn_count(self) -> int:
        return self.sessions.get(self.profile.profile_id, self.session.session_id).turn_count

    async def ask(self, question: str, language: str | None = None) -> list[TurnEvent]:
        turn = await self.start(question, language=language)
        return [event async for event in self.service.run(turn)]

    def sent(self, index: int = -1) -> tuple[str, str]:
        """The system and user message of a request the model received."""
        system, user = self.chat.requests[index].messages
        return system.content, user.content


async def test_a_turn_streams_started_then_sources_then_words_then_finished() -> None:
    events = await Tutor().ask("What is inertia?")

    started, found, *words, finished = events
    assert isinstance(started, TurnStarted)
    assert started.model == "fake:scripted"
    assert isinstance(found, SourcesFound)
    assert [p.chunk_id for p in found.sources] == [INERTIA.chunk_id]
    assert all(isinstance(word, AnswerDelta) for word in words)
    assert isinstance(finished, AnswerFinished)
    assert "".join(word.text for word in words if isinstance(word, AnswerDelta)) == REPLY
    assert finished.answer == REPLY
    assert finished.finish_reason == "stop"
    assert finished.timings.ttft_ms is not None
    assert finished.timings.total_ms >= finished.timings.ttft_ms


async def test_the_model_reads_the_excerpts_and_the_question() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    system, user = tutor.sent()
    assert system.startswith(
        "You are a patient, friendly, conversational teacher for a Class 9 student. "
        "Subject: Science."
    )
    assert "[1] Science, Class 9 - First Law of Motion - p. 116" in system
    assert user == "What is inertia?"
    request = tutor.chat.requests[0]
    assert (request.temperature, request.max_tokens) == (0.3, 400)


async def test_a_question_of_its_own_is_searched_and_asked_on_its_own() -> None:
    """Nothing from the last turn is carried: not its question, and never its answer."""
    tutor = Tutor()
    await tutor.ask("What is inertia?")

    found = (await tutor.ask("What is the second law of motion?"))[1]

    assert isinstance(found, SourcesFound) and not found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is the second law of motion?"
    system, user = tutor.sent()
    assert user == "What is the second law of motion?"
    assert REPLY not in system + user


async def test_a_follow_up_is_searched_and_asked_with_the_question_it_follows() -> None:
    """"Explain this simpler" searched alone matches any book; the last answer is never sent."""
    tutor = Tutor()
    await tutor.ask("What is inertia?")
    await tutor.ask("How is it related to mass?")

    found = (await tutor.ask("Can you explain this simpler?"))[1]

    assert isinstance(found, SourcesFound) and found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is inertia? Can you explain this simpler?"
    system, user = tutor.sent()
    assert user == "Earlier question: What is inertia?\nFollow-up: Can you explain this simpler?"
    assert REPLY not in system + user


async def test_a_passage_sent_last_turn_is_sent_again_word_for_word() -> None:
    """So the next prompt starts like the last one and the engine reuses its cache."""
    tutor = Tutor()
    first = (await tutor.ask("What is inertia?"))[1]

    second = (await tutor.ask("How is it related to mass?"))[1]

    assert isinstance(first, SourcesFound) and isinstance(second, SourcesFound)
    assert len(first.sources[0].text) <= 600  # shortened, so it could have been cut differently
    assert second.sources[0].text == first.sources[0].text


async def test_a_question_not_in_the_books_is_answered_without_the_model() -> None:
    """Asked without excerpts, a small model answers from its own knowledge, often wrongly."""
    tutor = Tutor(passages=())

    _, found, word, finished = await tutor.ask("Explain photosynthesis")

    assert isinstance(found, SourcesFound)
    assert (found.sources, found.context_chars) == ((), 0)
    said = (
        "I couldn’t find this in your Class 9 books. "
        "Try asking it another way, or ask your teacher."
    )
    assert isinstance(word, AnswerDelta) and word.text == said
    assert isinstance(finished, AnswerFinished) and finished.answer == said
    assert tutor.chat.requests == []
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert (stored.status, stored.answer) == ("completed", said)


async def test_a_follow_up_of_a_question_not_in_the_books_is_not_in_the_books_either() -> None:
    """Searched again, "explain this simpler" would find some page that says "simple"."""
    tutor = Tutor(passages=())
    await tutor.ask("hgfhgfh")
    tutor.knowledge.passages = (INERTIA,)

    _, found, word, finished = await tutor.ask("Can you explain this simpler?")

    assert isinstance(found, SourcesFound) and found.follow_up and found.sources == ()
    assert isinstance(word, AnswerDelta) and word.text.startswith("I couldn’t find this")
    assert isinstance(finished, AnswerFinished) and finished.answer == word.text
    assert len(tutor.knowledge.queries) == 1  # only the first question was searched
    assert tutor.chat.requests == []


async def test_a_follow_up_with_nothing_before_it_is_not_searched() -> None:
    tutor = Tutor()

    _, found, word, _ = await tutor.ask("Can you explain this simpler?")

    assert isinstance(found, SourcesFound) and found.sources == ()
    assert isinstance(word, AnswerDelta) and word.text.startswith("I couldn’t find this")
    assert tutor.knowledge.queries == []
    assert tutor.chat.requests == []


async def test_only_one_turn_runs_at_a_time() -> None:
    tutor = Tutor()
    turn = await tutor.start("What is inertia?")
    events = tutor.service.run(turn)
    await anext(events)  # running now

    with pytest.raises(TurnInProgress):
        await tutor.start("What is mass?")

    await events.aclose()
    assert len(await tutor.ask("What is mass?")) > 2


class SlowToCheck(FakeChatModel):
    async def health(self) -> ComponentHealth:
        await asyncio.sleep(0)  # lets a second start() run while this one checks
        return await super().health()


async def test_two_questions_sent_at_once_are_not_both_accepted() -> None:
    """The second is refused as a plain error, before its answer would have streamed."""
    tutor = Tutor(chat=SlowToCheck(REPLY))

    accepted, refused = await asyncio.gather(
        tutor.start("What is inertia?"),
        tutor.start("What does the ozone layer do?"),
        return_exceptions=True,
    )

    assert isinstance(refused, TurnInProgress)
    assert not isinstance(accepted, BaseException)
    assert tutor.turn_count() == 1
    assert isinstance([event async for event in tutor.service.run(accepted)][-1], AnswerFinished)


async def test_a_turn_that_never_starts_streaming_frees_the_tutor_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ai_tutor.tutor.turns._START_WITHIN_S", 0.0)
    tutor = Tutor()
    abandoned = await tutor.start("What is inertia?")

    turn = await tutor.start("What is mass?")

    with pytest.raises(TurnInProgress):
        await anext(tutor.service.run(abandoned))
    assert isinstance([event async for event in tutor.service.run(turn)][-1], AnswerFinished)


async def test_a_turn_that_never_starts_streaming_is_recorded_when_the_next_replaces_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ai_tutor.tutor.turns._START_WITHIN_S", 0.0)
    tutor = Tutor()
    # In a task of its own, as its request's would be, so its ids stay out of the next turn's.
    abandoned = await asyncio.create_task(
        tutor.start("What is inertia?")
    )

    await tutor.ask("What is mass?")

    cancelled, completed = tutor.log.records
    assert (cancelled.turn_id, cancelled.status, cancelled.last_stage) == (
        abandoned.turn_id,
        "cancelled",
        "accepted",
    )
    assert (cancelled.ttft_ms, cancelled.answer_chars) == (None, None)
    assert tutor.log.logged_as[0] == abandoned.turn_id
    assert completed.status == "completed"


async def test_a_turn_still_waiting_to_stream_at_shutdown_is_recorded_once() -> None:
    tutor = Tutor()
    await tutor.ask("What is inertia?")
    waiting = await tutor.start("What is mass?")

    tutor.service.close()
    tutor.service.close()

    completed, cancelled = tutor.log.records
    assert completed.status == "completed"
    assert (cancelled.turn_id, cancelled.status, cancelled.last_stage) == (
        waiting.turn_id,
        "cancelled",
        "accepted",
    )


async def test_stopping_an_answer_closes_the_model_stream_and_frees_the_tutor() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, delay_s=0.01))
    turn = await tutor.start("What is inertia?")
    events = tutor.service.run(turn)
    async for event in events:
        if isinstance(event, AnswerDelta):
            break

    await events.aclose()

    assert (tutor.chat.streams_opened, tutor.chat.streams_closed) == (1, 1)
    assert isinstance((await tutor.ask("What is inertia?"))[-1], AnswerFinished)


async def test_a_model_that_is_down_is_refused_before_anything_streams() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, available=False))

    with pytest.raises(ModelUnavailable):
        await tutor.start("What is inertia?")
    assert tutor.turn_count() == 0

    tutor.chat.available = True
    await tutor.start("What is inertia?")  # not left busy


async def test_a_failure_mid_answer_raises_after_the_words_so_far() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, fail_after_words=2))
    turn = await tutor.start("What is inertia?")
    words = []

    with pytest.raises(ModelTimeout):
        async for event in tutor.service.run(turn):
            if isinstance(event, AnswerDelta):
                words.append(event.text)

    assert words == ["Inertia", " is"]
    await tutor.start("Why?")  # the gate is free again


class EndsEarly(FakeChatModel):
    """An engine that closes the stream without saying it has finished."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        async for event in super().stream(request):
            if not isinstance(event, Completed):
                yield event


async def test_an_answer_the_engine_cut_short_is_a_timeout() -> None:
    with pytest.raises(ModelTimeout):
        await Tutor(chat=EndsEarly(REPLY)).ask("What is inertia?")


async def test_an_unknown_session_is_refused() -> None:
    with pytest.raises(SessionNotFound):
        await Tutor().start("What is inertia?", session_id="0" * 32)


async def test_an_unknown_profile_is_refused() -> None:
    tutor = Tutor()

    with pytest.raises(ProfileNotFound):
        await tutor.service.start("0" * 32, None, "What is inertia?")
    with pytest.raises(ProfileNotFound):
        await tutor.service.start("0" * 32, tutor.session.session_id, "What is inertia?")
    other = ProfileService(tutor.store).create("Ravi", 7)
    with pytest.raises(SessionNotFound):  # a session is only found under its own profile
        await tutor.service.start(other.profile_id, tutor.session.session_id, "What is inertia?")


async def test_a_question_without_a_session_starts_one_in_the_profiles_class() -> None:
    tutor = Tutor()

    turn = await tutor.start("What is inertia?", session_id=None)
    events = [event async for event in tutor.service.run(turn)]

    assert turn.new_session
    assert turn.session.session_id != tutor.session.session_id
    assert (turn.session.class_level, turn.session.subject) == (9, None)
    assert isinstance(events[-1], AnswerFinished)
    stored = tutor.sessions.get(tutor.profile.profile_id, turn.session.session_id)
    assert (stored.turn_count, stored.title) == (1, "What is inertia?")


async def test_a_refused_first_question_leaves_no_empty_session() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, available=False))

    with pytest.raises(ModelUnavailable):
        await tutor.start("What is inertia?", session_id=None)

    sessions = tutor.sessions.list(tutor.profile.profile_id, limit=10).items
    assert [session.session_id for session in sessions] == [tutor.session.session_id]


async def test_without_a_subject_the_prompt_names_none_and_retrieval_is_not_narrowed() -> None:
    tutor = Tutor()
    tutor.session = tutor.sessions.create(tutor.profile.profile_id)

    await tutor.ask("What is inertia?")

    system, _ = tutor.sent()
    assert system.startswith(
        "You are a patient, friendly, conversational teacher for a Class 9 student."
    )
    assert "Subject:" not in system
    assert tutor.knowledge.queries[-1].subject is None


async def test_a_question_can_name_its_own_subject() -> None:
    tutor = Tutor()
    tutor.session = tutor.sessions.create(tutor.profile.profile_id)

    turn = await tutor.start("What is inertia?", subject="science")
    [event async for event in tutor.service.run(turn)]

    assert tutor.knowledge.queries[-1].subject == "science"
    assert turn.past.subject == "science"
    assert tutor.sessions.get(tutor.profile.profile_id, tutor.session.session_id).subject is None


async def test_a_finished_turn_is_stored_with_its_answer_and_sources() -> None:
    tutor = Tutor()

    turn = await tutor.start("What is inertia?")
    [event async for event in tutor.service.run(turn)]

    stored = tutor.sessions.turn(tutor.profile.profile_id, tutor.session.session_id, turn.turn_id)
    assert (stored.seq, stored.status, stored.answer) == (1, "completed", REPLY)
    assert (stored.profile_id, stored.class_level) == (tutor.profile.profile_id, 9)
    assert [source.chunk_id for source in stored.sources] == [INERTIA.chunk_id]


class SlowHealth(FakeChatModel):
    async def health(self) -> ComponentHealth:
        await asyncio.sleep(0.06)  # Windows timers can wake a few ms early; the test asserts 50
        return await super().health()


async def test_a_completed_turn_leaves_one_record_of_timings_and_sizes() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    [record] = tutor.log.records
    assert (record.status, record.last_stage, record.finish_reason) == ("completed", "done", "stop")
    assert (record.session_id, record.chat_model) == (tutor.session.session_id, "fake:scripted")
    assert (record.template_set, record.error_code) == ("poc-v1", None)
    assert record.question_chars == len("What is inertia?")
    assert record.answer_chars == len(REPLY)
    assert (record.sources, record.passages_read, record.history_msgs) == (1, 1, 0)
    assert (
        record.context_chars and record.prompt_chars and record.prompt_chars > record.context_chars
    )
    assert record.completion_tokens == len(REPLY.split())
    assert record.ttft_ms is not None and record.total_ms is not None
    assert record.accept_ms <= record.ttft_ms <= record.total_ms
    assert record.max_gap_ms is not None
    assert record.idle_s is None  # the first turn since start


async def test_the_clock_starts_when_the_question_arrives_so_the_health_check_counts() -> None:
    tutor = Tutor(chat=SlowHealth(REPLY))

    finished = (await tutor.ask("What is inertia?"))[-1]

    [record] = tutor.log.records
    assert record.accept_ms >= 50
    assert isinstance(finished, AnswerFinished)
    assert finished.timings.ttft_ms is not None and finished.timings.ttft_ms >= record.accept_ms
    assert finished.timings.ttft_ms == record.ttft_ms


async def test_a_later_turn_records_how_long_the_tutor_was_idle() -> None:
    tutor = Tutor()
    await tutor.ask("What is inertia?")

    await tutor.ask("What is mass?")

    assert tutor.log.records[-1].idle_s is not None and tutor.log.records[-1].idle_s >= 0


async def test_a_stopped_answer_is_recorded_as_cancelled_where_it_stopped() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, delay_s=0.01))
    turn = await tutor.start("What is inertia?")
    events = tutor.service.run(turn)
    async for event in events:
        if isinstance(event, AnswerDelta):
            break

    await events.aclose()

    [record] = tutor.log.records
    assert (record.status, record.last_stage) == ("cancelled", "streaming")
    assert record.ttft_ms is not None
    assert (record.total_ms, record.finish_reason, record.completion_tokens) == (None, None, None)


async def test_a_failure_mid_answer_is_recorded_with_its_code() -> None:
    tutor = Tutor(chat=FakeChatModel(REPLY, fail_after_words=2))

    with pytest.raises(ModelTimeout):
        await tutor.ask("What is inertia?")

    [record] = tutor.log.records
    assert (record.status, record.last_stage, record.error_code) == (
        "failed",
        "streaming",
        "LLM_TIMEOUT",
    )


async def test_a_bug_is_recorded_as_an_internal_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    tutor = Tutor()

    async def broken(query: object) -> object:
        raise RuntimeError("a bug in retrieval")

    monkeypatch.setattr(tutor.knowledge, "retrieve", broken)

    with pytest.raises(RuntimeError):
        await tutor.ask("What is inertia?")

    [record] = tutor.log.records
    assert (record.status, record.last_stage, record.error_code) == (
        "failed",
        "accepted",
        "INTERNAL",
    )
    assert record.retrieval_ms is None


async def test_a_question_refused_before_it_started_leaves_no_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="ai_tutor")
    tutor = Tutor(chat=FakeChatModel(REPLY, available=False))

    with pytest.raises(ModelUnavailable):
        await tutor.start("What is inertia?")

    assert tutor.log.records == []
    [refused] = [r for r in caplog.records if getattr(r, "event", None) == "turn.refused"]
    assert refused.__dict__["fields"] == {"code": "LLM_UNAVAILABLE"}


async def test_prompts_are_handed_over_only_to_a_log_that_captures_them() -> None:
    quiet, capturing = Tutor(), Tutor(captures_prompts=True)

    await quiet.ask("What is inertia?")
    await capturing.ask("What is inertia?")

    assert quiet.log.captures == []
    [prompt] = capturing.log.captures
    assert prompt.messages[-1] == ("user", "What is inertia?")
    assert (prompt.answer, prompt.status, prompt.max_tokens) == (REPLY, "completed", 400)


def hindi_tutor(
    reply: str = REPLY, english: str | None = "What is inertia?", **translator: Any
) -> Tutor:
    return Tutor(FakeChatModel(reply), translator=FakeTranslator(english, **translator))


def answer_of(events: list[TurnEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, AnswerDelta))


async def test_a_devanagari_question_is_searched_and_asked_in_english() -> None:
    tutor = hindi_tutor()

    await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    assert tutor.translator is not None
    assert tutor.translator.to_english_calls == ["जड़त्व क्या है?"]
    assert tutor.knowledge.queries[-1].text == "What is inertia?"
    assert tutor.sent()[1] == "What is inertia?"
    assert len(tutor.chat.requests) == 1  # the translation model did it, not the chat model


async def test_only_a_hindi_turn_asks_the_model_for_sentences_that_translate_well() -> None:
    tutor = hindi_tutor()

    await tutor.ask("What is inertia?", language="en-IN")
    english = tutor.sent()[0]
    await tutor.ask("जड़त्व क्या है?", language="hi-IN")
    hindi = tutor.sent()[0]

    assert "machine-translated" not in english
    assert "machine-translated" in hindi


async def test_the_answer_reaches_the_student_in_hindi_as_it_is_written() -> None:
    tutor = hindi_tutor("Inertia is a tendency. It resists change.")

    events = await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    pieces = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert pieces == ["[hi] Inertia is a tendency. ", "[hi] It resists change."]
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == "".join(pieces)


async def test_the_turn_keeps_what_the_student_read_and_what_the_model_wrote() -> None:
    tutor = hindi_tutor("Inertia is a tendency.")

    await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    [past] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert (past.question, past.answer) == ("जड़त्व क्या है?", "[hi] Inertia is a tendency.")
    assert (past.question_en, past.answer_en) == ("What is inertia?", "Inertia is a tendency.")
    assert past.language == "hi-IN"


async def test_the_next_question_reads_the_last_turn_in_english() -> None:
    tutor = hindi_tutor("Inertia is a tendency.")
    await tutor.ask("जड़त्व क्या है?", language="hi-IN")
    assert tutor.translator is not None
    tutor.translator.english = "What is mass?"

    await tutor.ask("द्रव्यमान क्या है?", language="hi-IN")

    system, user = tutor.sent()
    assert user == "What is mass?"
    assert "Student: What is inertia?\nAssistant: Inertia is a tendency." in system
    assert "[hi]" not in system and "जड़त्व" not in system


async def test_a_hindi_follow_up_is_searched_with_the_question_it_follows() -> None:
    tutor = hindi_tutor("Inertia is a tendency.")
    await tutor.ask("जड़त्व क्या है?", language="hi-IN")
    assert tutor.translator is not None
    tutor.translator.english = "Explain this simpler"

    found = (await tutor.ask("इसे आसान करके समझाइए", language="hi-IN"))[1]

    assert isinstance(found, SourcesFound) and found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is inertia? Explain this simpler"
    assert tutor.sent()[1] == "Earlier question: What is inertia?\nFollow-up: Explain this simpler"


async def test_roman_hinglish_is_put_into_english_by_the_chat_model() -> None:
    tutor = hindi_tutor("What is inertia?\nExtra line")

    await tutor.ask("Inertia kya hota hai?", language="hi-IN")

    assert tutor.translator is not None
    assert tutor.translator.to_english_calls == []
    translating, answering = tutor.chat.requests
    assert translating.messages[1].content == "Inertia kya hota hai?"
    assert (translating.temperature, translating.max_tokens) == (0.0, 80)
    assert tutor.knowledge.queries[-1].text == "What is inertia?"
    assert answering.messages[1].content == "What is inertia?"
    assert tutor.chat.streams_closed == 2


async def test_an_english_question_with_hindi_chosen_goes_straight_through() -> None:
    tutor = hindi_tutor("Inertia is a tendency.")

    events = await tutor.ask("What is inertia?", language="hi-IN")

    assert tutor.translator is not None
    assert tutor.translator.to_english_calls == []
    assert len(tutor.chat.requests) == 1
    assert answer_of(events) == "[hi] Inertia is a tendency."
    [past] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert past.question_en is None
    assert tutor.log.records[-1].question_translate_ms is None


async def test_nothing_in_the_books_is_said_in_hindi() -> None:
    tutor = Tutor(passages=(), translator=FakeTranslator("What is inertia?"))

    events = await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    assert "कक्षा 9" in answer_of(events)
    assert tutor.translator is not None and tutor.translator.to_hindi_calls == []
    [past] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert past.answer_en is not None and "Class 9" in past.answer_en


async def test_a_new_chat_takes_the_language_of_its_first_question() -> None:
    tutor = hindi_tutor()

    turn = await tutor.start("जड़त्व क्या है?", session_id=None, language="hi-IN")
    [event async for event in tutor.service.run(turn)]

    assert turn.session.language == "hi-IN"


async def test_a_question_keeps_its_chats_language_unless_it_asks_for_another() -> None:
    tutor = hindi_tutor()
    chat = tutor.sessions.create(tutor.profile.profile_id, "science", "hi-IN")

    in_hindi = await tutor.start("जड़त्व क्या है?", session_id=chat.session_id)
    [event async for event in tutor.service.run(in_hindi)]
    in_english = await tutor.start("What is mass?", session_id=chat.session_id, language="en-IN")
    english = [event async for event in tutor.service.run(in_english)]

    assert in_hindi.past.language == "hi-IN"
    assert in_english.past.language == "en-IN"
    assert answer_of(english) == REPLY


async def test_an_english_turn_never_touches_the_translator() -> None:
    tutor = hindi_tutor()

    events = await tutor.ask("What is inertia?")

    assert answer_of(events) == REPLY
    assert tutor.translator is not None
    assert (tutor.translator.to_english_calls, tutor.translator.to_hindi_calls) == ([], [])
    assert tutor.log.records[-1].language == "en-IN"
    assert tutor.log.records[-1].answer_translate_ms is None


@pytest.mark.parametrize(
    "translator", [None, FakeTranslator(available=False)], ids=["not configured", "models missing"]
)
async def test_hindi_without_translation_is_refused_before_anything_starts(
    translator: FakeTranslator | None,
) -> None:
    tutor = Tutor(translator=translator)

    with pytest.raises(TranslationUnavailable):
        await tutor.start("जड़त्व क्या है?", language="hi-IN")

    assert tutor.turn_count() == 0
    assert tutor.chat.requests == []
    await tutor.ask("What is inertia?")  # the tutor is not left claimed, and English still works


async def test_a_translator_failing_mid_answer_fails_the_turn_with_what_came_before() -> None:
    tutor = hindi_tutor("First sentence here. Second sentence here.", fail_to_hindi_after=1)
    turn = await tutor.start("जड़त्व क्या है?", language="hi-IN")

    parts = []
    with pytest.raises(TranslationUnavailable):
        async for event in tutor.service.run(turn):
            if isinstance(event, AnswerDelta):
                parts.append(event.text)

    assert parts == ["[hi] First sentence here. "]
    assert tutor.chat.streams_closed == 1
    [past] = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert (past.status, past.error_code) == ("failed", "TRANSLATION_UNAVAILABLE")
    assert past.answer == "[hi] First sentence here. "


async def test_stopping_a_hindi_answer_closes_the_models_stream() -> None:
    tutor = hindi_tutor("First sentence here. Second sentence here. Third sentence here.")
    turn = await tutor.start("जड़त्व क्या है?", language="hi-IN")

    stream = tutor.service.run(turn)
    async for event in stream:
        if isinstance(event, AnswerDelta):
            break
    await stream.aclose()

    assert tutor.chat.streams_closed == 1
    assert tutor.log.records[-1].status == "cancelled"


async def test_the_turn_record_says_what_translation_cost() -> None:
    tutor = hindi_tutor("Inertia is a tendency.")

    await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    record = tutor.log.records[-1]
    assert record.language == "hi-IN"
    assert record.question_translate_ms is not None
    assert record.answer_translate_ms is not None
    assert record.last_stage == "done"


async def test_a_prompt_capture_has_the_models_answer_and_the_students() -> None:
    tutor = Tutor(
        FakeChatModel("Inertia is a tendency."),
        captures_prompts=True,
        translator=FakeTranslator("What is inertia?"),
    )

    await tutor.ask("जड़त्व क्या है?", language="hi-IN")

    capture = tutor.log.captures[-1]
    assert capture.answer == "Inertia is a tendency."
    assert capture.translated_answer == "[hi] Inertia is a tendency."
