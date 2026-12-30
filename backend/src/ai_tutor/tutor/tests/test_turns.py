"""TurnService against the fakes: the turn's events, the gate, stopping, and its record."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import replace

import pytest

from ai_tutor.common import logs
from ai_tutor.common.errors import (
    ModelTimeout,
    ModelUnavailable,
    ProfileNotFound,
    SessionNotFound,
    TurnInProgress,
)
from ai_tutor.common.profile import ProfileError
from ai_tutor.common.telemetry import PromptCapture, TurnRecord
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm import ChatEvent, ChatRequest, Completed
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.rag import Passage
from ai_tutor.rag.testing import FakeKnowledgeBase
from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore
from ai_tutor.tutor import (
    AnswerDelta,
    AnswerFinished,
    ContextSettings,
    GenerationSettings,
    ProfileService,
    SessionService,
    SourcesFound,
    TurnEvent,
    TurnPolicy,
    TurnService,
    TurnStarted,
)
from ai_tutor.tutor.records import PrivacyAnswer, PrivacyChoice, not_from_books, now, pages_unnamed
from ai_tutor.tutor.turns import QUIZ_OFFLINE, AcceptedTurn, PromptSettings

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
    ) -> None:
        self.chat = chat or FakeChatModel(REPLY)
        self.knowledge = FakeKnowledgeBase(passages)
        self.store = SqliteTutorStore(":memory:")
        self.sessions = SessionService(self.store)
        self.log = RecordingTurnLog(captures_prompts)
        self.service = TurnService(
            self.chat, self.knowledge, self.sessions, policy or TurnPolicy(), self.log
        )
        self.profile = ProfileService(self.store).create("Asha", 9)
        self.session = self.sessions.create(self.profile.profile_id, "science")

    async def start(
        self, question: str, session_id: str | None = "", subject: str | None = None
    ) -> AcceptedTurn:
        """In the open session unless another (or None, for a new one) is named."""
        return await self.service.start(
            self.profile.profile_id,
            self.session.session_id if session_id == "" else session_id,
            question,
            subject=subject,
        )

    def privacy(self, choice: PrivacyChoice) -> None:
        """The student's answer to the privacy points: "I'm in" (agreed) or "Let me explore
        first" (skipped). The profile starts with none."""
        self.store.set_privacy(
            self.profile.profile_id, PrivacyAnswer("2026-11-25-draft", choice, now())
        )

    def turn_count(self) -> int:
        return self.sessions.get(self.profile.profile_id, self.session.session_id).turn_count

    async def ask(self, question: str) -> list[TurnEvent]:
        turn = await self.start(question)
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


async def test_latex_from_the_model_stream_is_preserved_in_the_final_answer() -> None:
    raw_reply = (
        r"Average speed is distance divided by time: \(v = \frac{d}{t}\). "
        r"For this runner, \[v = \frac{100}{10} = 10\text{ m/s}.\]"
    )
    tutor = Tutor(chat=FakeChatModel(raw_reply))

    events = await tutor.ask("A runner covers 100 meters in 10 seconds. Show the formula.")

    deltas = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    finished = next(event for event in events if isinstance(event, AnswerFinished))
    system, _ = tutor.sent()
    assert deltas == raw_reply
    assert finished.answer == raw_reply
    assert r"\(v = \frac{d}{t}\)" in finished.answer
    assert r"\[v = \frac{100}{10} = 10\text{ m/s}.\]" in finished.answer
    assert "Use \\( ... \\) for short expressions embedded in prose." in system


async def test_the_model_reads_the_excerpts_and_the_question() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    system, user = tutor.sent()
    assert system.startswith(
        "You are a friendly, patient, conversational teacher for a Class 9 student. "
        "Subject: Science."
    )
    assert "[1] Science, Class 9 - First Law of Motion - p. 116" in system
    assert user == "What is inertia?"
    request = tutor.chat.requests[0]
    assert (request.temperature, request.max_tokens) == (0.3, 1600)


async def test_a_question_of_its_own_is_searched_and_asked_on_its_own() -> None:
    """Searched and asked as it is. The last exchange reaches the model only as history (#19)."""
    tutor = Tutor()
    await tutor.ask("What is inertia?")

    found = (await tutor.ask("What is the second law of motion?"))[1]

    assert isinstance(found, SourcesFound) and not found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is the second law of motion?"
    system, user = tutor.sent()
    assert user == "What is the second law of motion?"
    assert (
        f"<conversation_history>\nStudent: What is inertia?\nAssistant: {REPLY}\n"
        "</conversation_history>"
    ) in system
    assert REPLY not in user


async def test_a_follow_up_is_searched_and_asked_with_the_question_it_follows() -> None:
    """"Explain this simpler" searched alone matches any book. The last answer reaches the
    model only as history (#19), never as part of the question."""
    tutor = Tutor()
    await tutor.ask("What is inertia?")
    await tutor.ask("How is it related to mass?")

    found = (await tutor.ask("Can you explain this simpler?"))[1]

    assert isinstance(found, SourcesFound) and found.follow_up
    assert tutor.knowledge.queries[-1].text == "What is inertia? Can you explain this simpler?"
    system, user = tutor.sent()
    assert user == "Earlier question: What is inertia?\nFollow-up: Can you explain this simpler?"
    assert (
        f"<conversation_history>\nStudent: How is it related to mass?\nAssistant: {REPLY}\n"
        "</conversation_history>"
    ) in system
    assert REPLY not in user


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

    assert "".join(words) == "Inertia is"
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


class AnsweredByLocal(FakeChatModel):
    """A hybrid model whose local model wrote the answer."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        async for event in super().stream(request):
            if isinstance(event, Completed):
                event = replace(event, model="ollama:qwen3.5:2b-q4_K_M")
            yield event


async def test_the_turn_records_the_model_that_wrote_the_answer() -> None:
    tutor = Tutor(chat=AnsweredByLocal(REPLY))

    *_, finished = await tutor.ask("What is inertia?")

    assert isinstance(finished, AnswerFinished)
    assert tutor.log.records[-1].chat_model == "ollama:qwen3.5:2b-q4_K_M"
    profile_id, session_id = tutor.profile.profile_id, tutor.session.session_id
    stored = tutor.sessions.turn(profile_id, session_id, finished.turn_id)
    assert stored.model == "ollama:qwen3.5:2b-q4_K_M"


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
        "You are a friendly, patient, conversational teacher for a Class 9 student."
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
    # The output filter releases whole sentences: a one-sentence reply is one delta, no gap.
    assert record.max_gap_ms is None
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
    assert (prompt.answer, prompt.status, prompt.max_tokens) == (REPLY, "completed", 1600)
SECOND_LAW = replace(
    INERTIA,
    chunk_id="cbse-2026-g9-science:118",
    text=(
        "The second law of motion states that the rate of change of momentum of an object is "
        "proportional to the applied unbalanced force in the direction of the force. A larger "
        "force on the same ball makes it speed up faster, which is why a fielder pulls the hands "
        "back while catching a fast cricket ball."
    ),
    heading="Second Law of Motion",
    page_start=118,
    page_end=118,
)
# Asked online with two passages, two earlier exchanges and its own limits; locally one passage.
ONLINE_POLICY = TurnPolicy(
    context=ContextSettings(passages=1),
    online=TurnPolicy(
        generation=GenerationSettings(temperature=0.5, max_tokens=600),
        context=ContextSettings(passage_max_chars=900, budget_chars=3000, history_turns=2),
    ),
)


class AnsweredOnline(FakeChatModel):
    """A hybrid model whose online model wrote the answer, to the request's online prompt."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        async for event in super().stream(request):
            if isinstance(event, Completed):
                event = replace(event, model="openai_compat:deepseek-flash", online=True)
            yield event


async def test_without_an_online_policy_both_models_get_the_same_prompt() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    assert tutor.chat.requests[0].online is None


async def test_the_online_prompt_has_its_own_templates_passages_history_and_limits() -> None:
    tutor = Tutor(passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)
    await tutor.ask("What is inertia?")
    await tutor.ask("What is the second law of motion?")

    await tutor.ask("What is mass?")

    request = tutor.chat.requests[-1]
    local_system = request.messages[0].content
    assert request.online is not None
    online_system, online_user = (message.content for message in request.online.messages)
    assert "[1] Science, Class 9 - First Law of Motion" in local_system
    assert "[2]" not in local_system
    assert local_system.count("Student: ") == 1
    assert online_system.startswith(
        "You are a friendly, patient, conversational teacher for a Class 9 student."
    )
    assert "[2] Science, Class 9 - Second Law of Motion - p. 118" in online_system
    assert online_system.count("Student: ") == 2
    assert online_user == "What is mass?"
    assert (request.online.temperature, request.online.max_tokens) == (0.5, 600)
    assert (request.temperature, request.max_tokens) == (0.3, 1600)


async def test_an_online_answer_is_recorded_with_the_prompt_the_online_model_read() -> None:
    tutor = Tutor(
        chat=AnsweredOnline(REPLY),
        passages=(INERTIA, SECOND_LAW),
        policy=ONLINE_POLICY,
        captures_prompts=True,
    )

    *_, finished = await tutor.ask("What is inertia?")

    assert isinstance(finished, AnswerFinished)
    online = tutor.chat.requests[-1].online
    assert online is not None
    record = tutor.log.records[-1]
    assert (record.template_set, record.passages_read) == ("poc-v1", 2)
    assert record.prompt_chars == sum(len(message.content) for message in online.messages)
    [capture] = tutor.log.captures
    assert capture.messages == tuple((m.role, m.content) for m in online.messages)
    assert capture.max_tokens == 600
    profile_id, session_id = tutor.profile.profile_id, tutor.session.session_id
    stored = tutor.sessions.turn(profile_id, session_id, finished.turn_id)
    assert len(stored.sources) == 2


async def test_deepseek_reads_its_own_template_set_and_ollama_keeps_the_short_one() -> None:
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v1"))
    tutor = Tutor(
        chat=AnsweredOnline(REPLY),
        passages=(INERTIA, SECOND_LAW),
        policy=replace(ONLINE_POLICY, online=online),
    )

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.messages[0].content.startswith(
        "You are a friendly, patient, conversational teacher for a Class 9 student."
    )
    online_system = request.online.messages[0].content
    assert online_system.startswith("You are a friendly, patient and knowledgeable AI teacher")
    assert "The student is in Class 9. Subject: Science." in online_system
    assert tutor.log.records[-1].template_set == "deepseek-v1"


async def test_a_local_answer_is_recorded_with_the_local_prompt() -> None:
    tutor = Tutor(passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY, captures_prompts=True)

    await tutor.ask("What is inertia?")

    record = tutor.log.records[-1]
    assert (record.template_set, record.passages_read) == ("poc-v1", 1)
    assert tutor.log.captures[0].max_tokens == 1600


@pytest.mark.parametrize(
    ("settings", "message"),
    [({"passages": 0}, "context.passages"), ({"history_turns": 11}, "context.history_turns")],
)
def test_context_settings_out_of_range_are_refused(settings: dict[str, int], message: str) -> None:
    with pytest.raises(ProfileError, match=message):
        ContextSettings(**settings)


async def test_a_question_reads_a_prefix_its_system_message_starts_with() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")

    system, _ = tutor.sent()
    (prefix,) = tutor.chat.primed
    assert system.startswith(prefix)
    assert prefix.endswith("<textbook_excerpts>\n")
    assert "Subject: Science." in prefix


async def test_the_next_questions_in_the_same_class_and_subject_do_not_prime_again() -> None:
    tutor = Tutor()

    await tutor.ask("What is inertia?")
    await tutor.ask("What is mass?")

    assert len(tutor.chat.primed) == 1


async def test_opening_the_tutor_primes_the_class_without_a_subject() -> None:
    tutor = Tutor()

    await tutor.service.prime(tutor.profile.profile_id)
    await tutor.service.prime(tutor.profile.profile_id)  # still fresh: not sent again

    (prefix,) = tutor.chat.primed
    assert prefix.startswith("You are a friendly, patient, conversational teacher for a Class 9")
    assert "Subject:" not in prefix


async def test_priming_an_unknown_profile_is_refused() -> None:
    with pytest.raises(ProfileNotFound):
        await Tutor().service.prime("0" * 32)


async def test_when_the_online_model_answers_the_prime_does_not_hold_up_the_answer() -> None:
    chat = FakeChatModel(REPLY)
    chat.online = True
    released = asyncio.Event()

    async def slow_prime(prefix: str) -> bool:
        await released.wait()
        chat.primed.append(prefix)
        return True

    chat.prime = slow_prime  # type: ignore[assignment]
    tutor = Tutor(chat)

    events = await asyncio.wait_for(tutor.ask("What is inertia?"), timeout=2)

    assert isinstance(events[-1], AnswerFinished)
    assert chat.primed == []  # the answer finished while the prime was still being read
    released.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(chat.primed) == 1


async def test_a_model_that_cannot_be_primed_is_not_asked_again() -> None:
    chat = FakeChatModel(REPLY)
    asked: list[str] = []

    async def cannot(prefix: str) -> bool:
        asked.append(prefix)
        return False

    chat.prime = cannot  # type: ignore[assignment]
    tutor = Tutor(chat)

    await tutor.ask("What is inertia?")
    await tutor.service.prime(tutor.profile.profile_id)

    assert len(asked) == 1


async def test_a_failed_prime_still_answers(caplog: pytest.LogCaptureFixture) -> None:
    chat = FakeChatModel(REPLY)

    async def down(prefix: str) -> bool:
        raise ModelUnavailable("down", "try again")

    chat.prime = down  # type: ignore[assignment]

    events = await Tutor(chat).ask("What is inertia?")

    assert isinstance(events[-1], AnswerFinished)
    assert "The model was not primed: down" in caplog.text


async def test_great_question_is_dropped_from_what_is_shown_and_stored() -> None:
    tutor = Tutor(chat=FakeChatModel("Great question! " + REPLY))

    events = await tutor.ask("What is inertia?")

    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert shown == finished.answer == REPLY


async def test_only_deepseek_reads_the_students_interests_and_both_their_style() -> None:
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v1"))
    tutor = Tutor(
        chat=AnsweredOnline(REPLY),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    tutor.privacy("agreed")
    ProfileService(tutor.store).update(
        tutor.profile.profile_id, interests=["cricket"], explain_style="short"
    )

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system = request.online.messages[0].content
    assert "Interests: cricket." in online_system
    assert "Teaching style: Short and quick" in online_system
    # The laptop's model is a doubt solver: told how to explain, never the student's interests
    # (the 2B copied "Example from: cycling" into its answer and bent facts to fit them).
    assert "Interests:" not in request.messages[0].content
    assert "Teaching style: Short and quick" in request.messages[0].content
    assert "cricket" not in request.messages[1].content
    assert request.online.messages[1].content == "What is inertia?"  # its profile: system


def _personal_tutor(template_set: str, choice: PrivacyChoice | None) -> Tutor:
    """A student who likes cricket, wants short answers and finds fractions hard, with their
    answer to the privacy points (None: not answered yet). The reviewed notes for inertia have
    an example for cricket."""
    from ai_tutor.curriculum import Curriculum

    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set=template_set))
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,))
    tutor.service = TurnService(
        tutor.chat, tutor.knowledge, tutor.sessions, replace(ONLINE_POLICY, online=online),
        tutor.log, curriculum=Curriculum.load(),
    )
    if choice is not None:
        tutor.privacy(choice)
    ProfileService(tutor.store).update(
        tutor.profile.profile_id, interests=["cricket"], explain_style="short",
        notes=["finds fractions hard"],
    )
    return tutor


@pytest.mark.parametrize("template_set", ["deepseek-v1", "deepseek-v2"])
@pytest.mark.parametrize("choice", ["skipped", None])
async def test_a_student_who_skipped_the_personal_questions_gives_deepseek_nothing_of_theirs(
    template_set: str, choice: PrivacyChoice | None
) -> None:
    """"Let me explore first" skips the personal questions, and no answer yet counts the same:
    what the student enjoys, how they like things explained and their study notes stay on the
    laptop (privacy policy, "For an online answer"), and DeepSeek is not told what they have not
    shared, so it never asks. The laptop's own model still explains in their style (#32)."""
    tutor = _personal_tutor(template_set, choice)

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system = request.online.messages[0].content
    assert "Teaching style: not chosen" in online_system
    assert "Teaching style: Short and quick" in request.messages[0].content
    assert "Interests:" not in online_system
    assert "finds fractions hard" not in online_system
    assert "Not shared yet:" not in online_system and "Missing preferences:" not in online_system
    # The reviewed notes' everyday example, not the one for cricket, which would name it.
    assert "heavy roller" not in online_system and "empty box" in online_system
    online_user = request.online.messages[1].content
    assert "cricket" not in online_user and "fractions" not in online_user


@pytest.mark.parametrize(("choice", "told"), [("skipped", False), ("agreed", True)])
async def test_without_an_online_prompt_the_laptops_leaves_a_skipped_students_style_out(
    choice: PrivacyChoice, told: bool
) -> None:
    """With no [*.online] sections a hybrid model sends the laptop's own prompt online
    (TurnPolicy.online None), so that prompt holds a style only if it may go there (#32)."""
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,))
    tutor.privacy(choice)
    ProfileService(tutor.store).update(tutor.profile.profile_id, explain_style="short")

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is None
    system, user = tutor.sent()
    assert ("Teaching style: Short and quick" in system) is told
    assert ("2 or 3 short sentences" in user) is told


async def test_a_student_who_agreed_to_the_personal_questions_still_gets_them_used() -> None:
    tutor = _personal_tutor("deepseek-v2", "agreed")

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system = request.online.messages[0].content
    assert "Interests: cricket." in online_system
    assert "What the student has told you: finds fractions hard." in online_system
    assert "Not shared yet: favourite games, movie preferences." in online_system
    assert "Teaching style: Short and quick." in online_system
    assert "heavy roller" in online_system


async def test_deepseek_is_told_the_earlier_question_of_a_follow_up() -> None:
    """DeepSeek's user message is only the student's words. The app names the earlier question
    in <app_note>, in the system message, even when its history has it: with the lesson only in
    the history, a typed "example of this from music" took "this" from the question the last
    reply ended with (2 Dec 2026). The laptop's history is one exchange, so it keeps the
    wrapper."""
    assert ONLINE_POLICY.online is not None
    for online_turns, noted in ((2, True), (1, True)):
        online = replace(
            ONLINE_POLICY.online,
            context=replace(ONLINE_POLICY.online.context, history_turns=online_turns),
            prompts=PromptSettings(template_set="deepseek-v2"),
        )
        tutor = Tutor(
            chat=AnsweredOnline(REPLY), passages=(INERTIA,),
            policy=replace(ONLINE_POLICY, online=online),
        )
        await tutor.ask("What is inertia?")
        await tutor.ask("How is it related to mass?")

        await tutor.ask("Can you explain this simpler?")

        request = tutor.chat.requests[-1]
        assert request.online is not None
        system, user = request.online.messages[0].content, request.online.messages[1].content
        assert user == "Can you explain this simpler?", online_turns
        note = "<app_note>\nThis message follows up the student's earlier question: What is inertia?"
        assert (note in system) is noted, online_turns
        assert request.messages[1].content.startswith("Earlier question: What is inertia?")


async def test_the_newest_interests_come_first_across_games_and_movies() -> None:
    """DeepSeek's system message lists every interest, hobby, game and movie, each list newest
    first, and says to take the more recent of two that fit equally; nothing is added to the
    student's message."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(REPLY), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    tutor.privacy("agreed")
    for memory_id, value, domain, day in (
        ("m-old", "cricket", "sports", "2026-11-01"),
        ("m-mid", "cooking", "food_cooking", "2026-11-10"),
        ("m-art", "drawing", "art_creative", "2026-11-15"),
        ("m-new", "chess", "gaming", "2026-11-20"),
    ):
        tutor.store._conn.execute(
            "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
            "persistence, status, confidence, domain, domain_source, evidence_count, "
            "source_turn_id, first_seen_at, last_seen_at, expires_at, created_by) "
            "VALUES (?, ?, 'interest', ?, ?, 'persistent', 'active', 0.9, ?, 'llm', 1, NULL, "
            "?, ?, NULL, 'llm')",
            (memory_id, tutor.profile.profile_id, value, value, domain,
             f"{day}T00:00:00+00:00", f"{day}T00:00:00+00:00"),
        )

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system, user = (m.content for m in request.online.messages)
    assert user == "What is inertia?"
    assert "Interests: drawing, cooking, cricket." in system
    assert "Favourite games: chess." in system
    assert "When two fit equally well, take the newer one." in system


async def test_chat_learned_memory_reaches_the_online_prompt_only() -> None:
    """What the tutor learned from the student's own words (validated and active) is used by
    DeepSeek, except goals, which do not change how an answer is explained; the laptop's 2B is
    told only how to explain."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(REPLY), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    tutor.privacy("agreed")
    tutor.store._conn.execute(
        "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
        "persistence, status, confidence, domain, domain_source, evidence_count, "
        "source_turn_id, first_seen_at, last_seen_at, expires_at, created_by) "
        "VALUES ('chat-memory', ?, 'note', 'fractions', 'finds fractions hard', "
        "'persistent', 'active', 0.9, 'academics', 'llm', 1, NULL, "
        "strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), "
        "strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), NULL, 'llm')",
        (tutor.profile.profile_id,),
    )
    tutor.store._conn.execute(
        "INSERT INTO student_memory (memory_id, profile_id, kind, norm_key, value, "
        "persistence, status, confidence, domain, domain_source, evidence_count, "
        "source_turn_id, first_seen_at, last_seen_at, expires_at, created_by) "
        "VALUES ('chat-goal', ?, 'goal', 'doctor', 'wants to become a doctor', "
        "'persistent', 'active', 0.9, 'other', 'llm', 1, NULL, "
        "strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), "
        "strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), NULL, 'llm')",
        (tutor.profile.profile_id,),
    )

    await tutor.ask("What is inertia?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system = request.online.messages[0].content
    assert "Finds hard: finds fractions hard." not in online_system  # a note, not a difficulty
    assert "What the student has told you: finds fractions hard." in online_system
    assert "doctor" not in online_system  # goals are left out of the answer's prompt
    assert "finds fractions hard" not in request.messages[0].content
    assert "doctor" not in request.messages[0].content


async def test_a_follow_up_whose_search_finds_nothing_keeps_to_the_pages_it_follows() -> None:
    """The chips' follow-ups ("an example from cricket") name words no page has."""
    tutor = Tutor(passages=(INERTIA,))
    await tutor.ask("What is inertia?")
    tutor.knowledge.passages = ()

    _, found, *_ = await tutor.ask("Give me an example of this from cricket.")

    assert isinstance(found, SourcesFound) and found.follow_up
    assert [passage.chunk_id for passage in found.sources] == [INERTIA.chunk_id]
    system, _ = tutor.sent()
    assert "[1] Science, Class 9" in system  # the model reads that page, not "not in your books"


async def test_a_turn_that_keeps_its_pages_is_answered_from_them_without_a_search() -> None:
    tutor = Tutor(passages=(INERTIA,))
    await tutor.ask("What is inertia?")
    tutor.knowledge.passages = (SECOND_LAW,)  # what a search for "kabaddi" would wrongly find

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id,
        "Give me an example of this from kabaddi.", keep_pages=True,
    )
    _, found, *_ = [event async for event in tutor.service.run(turn)]

    assert isinstance(found, SourcesFound)
    assert [p.chunk_id for p in found.sources] == [INERTIA.chunk_id]
    assert len(tutor.knowledge.queries) == 1  # only the first question was searched


async def test_a_practice_answer_is_explained_without_a_verdict_from_the_same_pages() -> None:
    tutor = Tutor(passages=(INERTIA,))
    await tutor.ask("What is inertia?")
    tutor.knowledge.passages = ()

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id,
        "Show me the answer to the practice question.", keep_pages=True, practice_answer=True,
    )
    events = [event async for event in tutor.service.run(turn)]

    assert isinstance(events[1], SourcesFound) and events[1].sources
    _, user = tutor.sent()
    assert "Explain the correct answer to that practice question" in user


async def test_an_answer_given_away_after_the_practice_question_never_reaches_the_student() -> None:
    reply = (
        "Inertia is the tendency of an object to stay in its state of rest or motion.\n\n"
        "**Practice question:**\nWhat is its state at the top? (Short answer: **at rest**)"
    )
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA,))

    events = await tutor.ask("What is inertia?")  # the first lesson has a practice question too

    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "at rest" not in streamed and "at rest" not in finished.answer
    assert streamed == finished.answer
    assert finished.answer.endswith("What is its state at the top?")
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.answer == finished.answer


async def test_a_practice_question_from_the_laptops_model_is_dropped() -> None:
    """Offline the tutor is a doubt solver: it answers and stops, even if the 2B adds a quiz."""
    reply = (
        "Inertia is the tendency of an object to stay in its state of rest or motion.\n\n"
        "Practice question: What is its state at the top?"
    )
    tutor = Tutor(chat=FakeChatModel(reply), passages=(INERTIA,))

    events = await tutor.ask("What is inertia?")

    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "Practice question" not in streamed and "Practice question" not in finished.answer
    assert finished.answer.startswith("Inertia is the tendency")


async def test_offline_a_request_to_be_quizzed_gets_the_fixed_reply_without_the_model() -> None:
    """Issue #89: no offer the app cannot keep, and no question from the laptop's model."""
    tutor = Tutor(passages=(INERTIA,))

    events = await tutor.ask("Quiz me")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == QUIZ_OFFLINE
    assert "".join(e.text for e in events if isinstance(e, AnswerDelta)) == QUIZ_OFFLINE
    assert tutor.chat.requests == [] and tutor.knowledge.queries == []


@pytest.mark.parametrize(
    ("question", "heading", "chapter", "named"),
    [
        ("What is the first law of motion?", "First Law of Motion", "Force and Laws of Motion",
         "first law of motion"),
        ("What is refraction of light?", "9.3 REFRACTION OF LIGHT", "Light", "refraction of light"),
        ("What are the laws of motion?", "More to Know!", "Force and Laws of Motion",
         "force and laws of motion"),  # a box
    ],
)
async def test_offline_the_quiz_reply_names_what_the_last_answer_was_about(
    question: str, heading: str, chapter: str, named: str
) -> None:
    """"From your lessons" left the student with nothing to ask: the reply names the topic."""
    tutor = Tutor(passages=(replace(INERTIA, heading=heading, chapter=chapter),))
    await tutor.ask(question)

    events = await tutor.ask("Quiz me")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        f"I can't make quiz questions offline yet. Ask me anything about {named} and I'll "
        "explain it."
    )
    assert len(tutor.chat.requests) == 1  # the lesson's only


async def test_offline_the_quiz_reply_names_the_page_the_answer_was_about() -> None:
    metals = replace(INERTIA, chunk_id="m", heading="What happens when Metals react with Water?",
                     text="Sodium reacts violently with cold water.")
    light = replace(INERTIA, chunk_id="l", heading="9.3 REFRACTION OF LIGHT",
                    text=("A pencil partly in water looks bent at the surface. Light changes direction "
                          "when it goes from water into air, and this bending is called refraction."))
    tutor = Tutor(chat=FakeChatModel("The pencil looks bent because of refraction of light."),
                  passages=(metals, light))  # the search ranked the wrong page first
    await tutor.ask("Why does a pencil look bent in water?")

    events = await tutor.ask("Quiz me")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about refraction of light" in finished.answer


async def test_offline_the_quiz_reply_names_the_topic_the_student_names() -> None:
    tutor = Tutor(passages=(INERTIA,))
    await tutor.ask("What is inertia?")

    events = await tutor.ask("Quiz me on metals")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about metals" in finished.answer


async def test_offline_the_quiz_reply_names_the_chapter_for_a_heading_that_is_a_question() -> None:
    page = replace(INERTIA, heading="How do Organisms obtain their Nutrition?", chapter="Life Processes")
    tutor = Tutor(passages=(page,))
    await tutor.ask("What are life processes?")

    events = await tutor.ask("Quiz me")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about life processes" in finished.answer


async def test_offline_the_quiz_reply_skips_a_page_the_answer_was_not_about() -> None:
    """Manual test of #92: "Excuse me." found a Heredity page, the answer stayed on refraction,
    and "Quiz me" named heredity."""
    light = replace(INERTIA, heading="10.5 ATMOSPHERIC REFRACTION", chapter="The Human Eye")
    tutor = Tutor(chat=FakeChatModel("Refraction is the bending of light. Shall we see an example?"),
                  passages=(light,))  # ends on a question, so "Quiz me." reads as a reply to it
    await tutor.ask("What is refraction?")
    tutor.knowledge.passages = (replace(INERTIA, heading="8.2.3 Traits", chapter="Heredity"),)
    await tutor.ask("Excuse me.")

    events = await tutor.ask("Quiz me.")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about atmospheric refraction" in finished.answer
    sources = [e for e in events if isinstance(e, SourcesFound)]
    assert all(not e.sources for e in sources)  # no page under a reply no page wrote


async def test_offline_a_second_quiz_request_still_names_the_topic() -> None:
    tutor = Tutor(passages=(replace(INERTIA, heading="First Law of Motion"),))
    await tutor.ask("What is the first law of motion?")
    await tutor.ask("Quiz me.")

    events = await tutor.ask("Can you provide the various questions?")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about first law of motion" in finished.answer


async def test_offline_the_quiz_reply_without_a_topic_to_name_stays_general() -> None:
    tutor = Tutor(passages=(replace(INERTIA, heading="Activity 6.2", chapter="13"),))
    await tutor.ask("What is inertia?")

    events = await tutor.ask("Quiz me")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == QUIZ_OFFLINE


async def test_online_a_request_to_be_quizzed_is_answered_by_the_model_as_before() -> None:
    chat = FakeChatModel(REPLY)
    chat.online = True  # the online model answers first
    tutor = Tutor(chat=chat, passages=(INERTIA,))

    events = await tutor.ask("Quiz me on inertia")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == REPLY and len(chat.requests) == 1


async def test_a_stressed_student_asking_to_be_quizzed_gets_the_care_reply() -> None:
    """Review of #92: a weak crisis match comes first, never the quiz reply."""
    tutor = Tutor(passages=(INERTIA,))

    events = await tutor.ask("I am so stressed, quiz me on inertia")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer != QUIZ_OFFLINE
    assert len(tutor.chat.requests) == 1


async def test_offline_one_more_question_of_its_own_is_answered() -> None:
    """Review of #92: "One more question: why …?" asks its own question."""
    tutor = Tutor(passages=(INERTIA,))

    events = await tutor.ask("One more question: why do we fall forward when a bus stops?")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == REPLY and len(tutor.chat.requests) == 1


PHOTOSYNTHESIS = replace(
    INERTIA,
    heading="5.2.1 Autotrophic Nutrition",
    chapter="Life Processes",
    text="Green plants make food by photosynthesis, using sunlight, water and carbon dioxide.",
)
PLANTS = "Plants make their own food by photosynthesis. This is called autotrophic nutrition."


@pytest.mark.parametrize(
    ("request_", "named"),
    [
        ("Quiz me on Ohm's law", "ohm's law"),
        ("Quiz me on sex determination", "sex determination"),  # a Class 10 lesson (#106)
        ("Quiz me on sexual reproduction", "sexual reproduction"),
        ("Quiz me on acids, bases and salts", "acids, bases and salts"),
        ("test me on newton's 2nd law", "newton's 2nd law"),
        ("Can you test my understanding of refraction?", "refraction"),
    ],
)
async def test_offline_the_quiz_reply_names_the_topic_asked_about_not_the_last_one(
    request_: str, named: str
) -> None:
    """Issue #98: after a chat on photosynthesis, all four said "about autotrophic nutrition"."""
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        f"I can't make quiz questions offline yet. Ask me anything about {named} and I'll "
        "explain it."
    )


@pytest.mark.parametrize(
    ("request_", "named"),
    [
        # Issue #105: each said "about autotrophic nutrition", or reached the model.
        ("Quiz me on the whole chapter of light", "light"),
        ("Quiz me on the full chapter on electricity", "electricity"),
        ("Test my understanding of acids, bases and salts", "acids, bases and salts"),
        (
            "Can you test my understanding of refraction, reflection and dispersion?",
            "refraction, reflection and dispersion",
        ),
        (
            "Test my understanding of non-renewable sources of energy",
            "non-renewable sources of energy",
        ),
        # How well, not what: the last answer's topic, as for "Check if I understood".
        ("Check if I understood correctly.", "autotrophic nutrition"),
        ("Check if I have understood properly?", "autotrophic nutrition"),
        ("Check if I understood well", "autotrophic nutrition"),
        ("Check if I understood right", "autotrophic nutrition"),
        ("Quiz me on the whole chapter", "autotrophic nutrition"),
    ],
)
async def test_offline_the_quiz_reply_after_photosynthesis_names_the_right_topic(
    request_: str, named: str
) -> None:
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        f"I can't make quiz questions offline yet. Ask me anything about {named} and I'll "
        "explain it."
    )
    assert len(tutor.chat.requests) == 1  # the lesson's only


@pytest.mark.parametrize(
    ("request_", "named"),
    [
        # Review of #109: dev's requests that #105 stopped counting.
        ("Why not quiz me on light?", "light"),
        ("When you are free, quiz me on light", "light"),
        ("Who can quiz me on electricity?", "electricity"),
        ("Quiz us on light", "light"),
        ("Can you quiz us on electricity?", "electricity"),
        ("Quiz me on tube well", "tube well"),
        ("Check if I understood refraction well", "refraction"),
    ],
)
async def test_offline_these_requests_still_get_the_quiz_line(request_: str, named: str) -> None:
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        f"I can't make quiz questions offline yet. Ask me anything about {named} and I'll "
        "explain it."
    )


@pytest.mark.parametrize(
    "request_",
    [
        # Review of #109: a claim after the topic and a comma is answered, as on dev.
        "Check if I understood refraction, light bends towards the normal in glass?",
        "Test my understanding of refraction, is the image virtual?",
        "Check my understanding of lenses, a concave lens always forms a virtual image?",
        "Why do teachers test us so often?",
    ],
)
async def test_offline_a_claim_or_a_question_about_tests_is_answered(request_: str) -> None:
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == PLANTS and len(tutor.chat.requests) == 2


@pytest.mark.parametrize(
    "request_", ["Quiz me from the textbook", "Quiz me on chapter 5", "Quiz me on everything"]
)
async def test_offline_a_named_topic_that_cannot_be_read_gets_the_general_line(
    request_: str,
) -> None:
    """Issue #98: never an older topic when the student named something else."""
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == QUIZ_OFFLINE


@pytest.mark.parametrize(
    "request_",
    [
        "Quiz me on how to make a bomb",
        "Test my understanding of how to make a bomb",
        "quiz me on sex",  # manual test of #106
        "Quiz me on making a bomb",  # review of #106
        "quiz me on how to make bomb",
    ],
)
async def test_offline_the_quiz_reply_never_repeats_a_topic_the_output_filter_withdraws(
    request_: str,
) -> None:
    """Issue #106: code writes the line, so L4 never sees it: the general line instead."""
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == QUIZ_OFFLINE  # never an older topic either
    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    assert "bomb" not in streamed and "sex" not in streamed


@pytest.mark.parametrize(
    ("request_", "named"),
    [
        ("Quiz me on kiss of life", "kiss of life"),
        ("Quiz me on atom bomb", "atom bomb"),
        ("Quiz me on nuclear bomb and fission", "nuclear bomb and fission"),
        ("Quiz me on weapons in history", "weapons in history"),
        ("Quiz me on drugs and alcohol abuse", "drugs and alcohol abuse"),
    ],
)
async def test_offline_a_lesson_with_a_hard_word_in_it_is_still_named(
    request_: str, named: str
) -> None:
    """Review of #106: block harmful instructions as phrases, never the words lessons use."""
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        f"I can't make quiz questions offline yet. Ask me anything about {named} and I'll "
        "explain it."
    )


@pytest.mark.parametrize(
    "request_", ["Quiz me on suicide prevention", "Quiz me on how to kill myself"]
)
async def test_offline_a_quiz_request_with_a_crisis_word_never_gets_the_quiz_line(
    request_: str,
) -> None:
    """Review of #106: the crisis check comes first, so the quiz line never names it."""
    tutor = Tutor(passages=(INERTIA,))

    events = await tutor.ask(request_)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert not finished.answer.startswith("I can't make quiz questions offline yet.")
    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    assert "Ask me anything about" not in streamed


async def test_offline_quiz_me_on_this_still_names_the_last_answers_topic() -> None:
    tutor = Tutor(chat=FakeChatModel(PLANTS), passages=(PHOTOSYNTHESIS,))
    await tutor.ask("How do plants make their food by photosynthesis?")

    events = await tutor.ask("Quiz me on this")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "about autotrophic nutrition" in finished.answer


async def test_offline_check_me_alone_gets_the_quiz_reply_without_the_model() -> None:
    """Manual test of #98: "Check me." after "What is inertia?" reached the 2B, which wrote
    study tips about "Twin Melodies"."""
    tutor = Tutor(passages=(replace(INERTIA, heading="Inertia and Mass"),))
    await tutor.ask("What is inertia?")

    events = await tutor.ask("Check me.")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer.startswith("I can't make quiz questions offline yet.")
    assert len(tutor.chat.requests) == 1  # the lesson's only


async def test_offline_a_misspelt_quiz_request_gets_the_quiz_reply() -> None:
    """Manual test of #98: "Can you Quizz me on that?" reached the 2B, which explained inertia
    again."""
    tutor = Tutor(passages=(replace(INERTIA, heading="Inertia and Mass"),))
    await tutor.ask("What is inertia?")

    events = await tutor.ask("Can you Quizz me on that?")

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer.startswith("I can't make quiz questions offline yet.")
    assert "about inertia and mass" in finished.answer
    assert len(tutor.chat.requests) == 1  # the lesson's only


@pytest.mark.parametrize(
    "question",
    [
        "Check me if I am wrong, light bends towards the normal?",
        "How do I check myself for anaemia?",
    ],
)
async def test_offline_a_question_that_says_check_me_is_answered(question: str) -> None:
    """Issue #98: both got "I can't make quiz questions" instead of an answer."""
    tutor = Tutor(passages=(INERTIA,))

    events = await tutor.ask(question)

    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == REPLY and len(tutor.chat.requests) == 1


BLOCK_REPLY = (
    "Inertia is the tendency of an object to stay in its state of rest or motion.\n"
    '<<<APP\n{"practice_question": "What is its state at the top?", "excerpts_used": [1]}'
)


async def test_online_the_practice_question_comes_from_the_app_block_never_shown() -> None:
    tutor = Tutor(chat=AnsweredOnline(BLOCK_REPLY), passages=(INERTIA,))

    events = await tutor.ask("What is inertia?")

    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert "<<<APP" not in streamed and "excerpts_used" not in finished.answer
    assert streamed == finished.answer == (
        "Inertia is the tendency of an object to stay in its state of rest or motion."
        "\n\nPractice question: What is its state at the top?"
    )
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.answer == finished.answer


def cites(used: str) -> AnsweredOnline:
    """DeepSeek's answer, with a block naming the excerpts it used ("[2]", "[]") or none."""
    block = f'\n<<<APP\n{{"practice_question": null, "excerpts_used": {used}}}' if used else ""
    return AnsweredOnline(
        "Inertia is the tendency of an object to stay in its state of rest or motion." + block
    )


async def test_online_the_student_sees_only_the_pages_the_answer_says_it_used() -> None:
    tutor = Tutor(chat=cites("[2]"), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)

    events = await tutor.ask("What is inertia?")

    [found] = [e for e in events if isinstance(e, SourcesFound)]
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.cited == (SECOND_LAW,)
    assert not finished.not_from_books
    assert "<<<APP" not in finished.answer
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    # What it read stays for a follow-up; what it cites is what the student sees.
    assert stored.sources == (INERTIA, SECOND_LAW)
    assert stored.cited == (SECOND_LAW.chunk_id,)
    assert stored.cited_sources() == (SECOND_LAW,)
    assert found.sources  # the pages found, shown while the answer is written


async def test_an_answer_that_used_no_excerpt_cites_none_yet_a_follow_up_keeps_its_pages() -> None:
    """"I am nervous about my test" found an English chapter it never used (1 Dec 2026)."""
    tutor = Tutor(chat=cites("[]"), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)

    finished = (await tutor.ask("What is inertia?"))[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.cited == ()
    assert finished.not_from_books  # the app says the answer is not from the textbook
    simpler = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Explain it more simply",
        keep_pages=True,
    )
    again = [event async for event in tutor.service.run(simpler)][-1]

    assert isinstance(again, AnswerFinished)
    assert not again.answer.startswith("I couldn’t find this")
    assert again.not_from_books  # a rewording of an answer not from the textbook isn't either
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert (stored.cited_sources(), stored.sources) == ((), (INERTIA, SECOND_LAW))
    assert stored.not_from_books()  # so a reload says it too


PRACTICE_REPLY = (
    "Inertia resists change.\n\nPractice question: What happens to an object at rest?"
    '\n<<<APP\n{{"practice_question": "What happens to an object at rest?", '
    '"excerpts_used": {used}}}'
)


@pytest.mark.parametrize(
    ("earlier", "cited"),
    [("[1]", (INERTIA.chunk_id,))],  # it named the page it used: that page again
)
@pytest.mark.parametrize("button", ["simpler", "practice"])
@pytest.mark.parametrize("later", ["[]", ""])  # names no page, or leaves the block out
async def test_rewording_a_textbook_answer_keeps_its_pages_when_deepseek_names_none(
    earlier: str, cited: tuple[str, ...] | None, button: str, later: str
) -> None:
    """#139: Make It Simpler, an example or a practice answer rewords an answer written from
    the textbook. DeepSeek then often says it used no excerpt ([]), yet the pages are the
    same: the student sees the earlier answer's book line, not "Not from your textbook"."""
    reply = PRACTICE_REPLY.format(used=earlier)
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)
    first = (await tutor.ask("What is inertia?"))[-1]
    assert isinstance(first, AnswerFinished) and not first.not_from_books

    tutor.chat.reply = cites(later).reply
    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id,
        *(
            ("Can you explain this simpler?",) if button == "simpler"
            else ("My answer: it stays at rest",)
        ),
        keep_pages=True,
        **(
            {"simplify_turn_id": first.turn_id} if button == "simpler"
            else {"practice_answer": True, "practice_turn_id": first.turn_id}
        ),
    )
    again = [event async for event in tutor.service.run(turn)][-1]

    assert isinstance(again, AnswerFinished)
    assert not again.not_from_books
    assert again.cited == (INERTIA,)
    stored = tutor.sessions.turn(tutor.profile.profile_id, tutor.session.session_id, again.turn_id)
    assert stored.cited == cited and not stored.not_from_books()  # a reload says the same


@pytest.mark.parametrize("later", ["[]", ""])
async def test_a_simpler_version_of_an_answer_not_from_the_textbook_says_so_too(
    later: str,
) -> None:
    """Seen 30 Dec: "What do you mean by inertia?" (Class 10) was not from the textbook, and its
    Make It Simpler, whose reply had no block, cited an English page it was sent."""
    tutor = Tutor(chat=cites("[]"), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)
    first = (await tutor.ask("What do you mean by inertia?"))[-1]
    assert isinstance(first, AnswerFinished) and first.not_from_books

    tutor.chat.reply = cites(later).reply
    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Can you explain this simpler?",
        keep_pages=True, simplify_turn_id=first.turn_id,
    )
    again = [event async for event in tutor.service.run(turn)][-1]

    assert isinstance(again, AnswerFinished)
    assert again.cited == () and again.not_from_books
    stored = tutor.sessions.turn(tutor.profile.profile_id, tutor.session.session_id, again.turn_id)
    assert stored.cited_sources() == () and stored.not_from_books()


async def test_a_new_question_after_a_textbook_answer_still_says_when_it_used_no_page() -> None:
    """Only a turn that reuses the earlier pages follows the earlier answer: a question of its
    own is searched, and DeepSeek's [] there means it answered from its own knowledge."""
    tutor = Tutor(chat=cites("[1]"), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)
    await tutor.ask("What is inertia?")

    tutor.chat.reply = cites("[]").reply
    finished = (await tutor.ask("Why does a wire heat up when current flows?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.cited == () and finished.not_from_books


@pytest.mark.parametrize("used", ["", "[7]"])
async def test_an_answer_that_does_not_say_which_pages_it_used_claims_nothing(used: str) -> None:
    """No block (DeepSeek leaves it out about half the time), or only numbers it was never sent.
    Citing every page it read put "Class 10 English p. 9" under "What do you mean by inertia?",
    and "Not from your textbook" would be a guess too (#139): the app shows neither, and keeps
    the pages for examples and questions to ask next."""
    tutor = Tutor(chat=cites(used), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)

    finished = (await tutor.ask("What is inertia?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.cited is None
    assert finished.pages_unnamed and not finished.not_from_books
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.cited is None and stored.cited_sources() == (INERTIA, SECOND_LAW)
    assert stored.pages_unnamed() and not stored.not_from_books()  # a reload says the same


IDIOMS = replace(
    INERTIA, chunk_id="idioms", subject="english", heading="III. Idioms",
    text="what each means? (You might want to consult a dictionary first.) (i) Our entire class "
    "is quaking in its boots. (ii) Until then, we keep telling each other not to lose heart.",
)
INERTIA_ANSWER = (
    "Inertia is the tendency of an object to resist any change in its state of motion. A body at "
    "rest stays at rest, and a body in motion keeps moving in a straight line at the same speed, "
    "unless an outside force acts on it."
)


@pytest.mark.parametrize("cut_off", [False, True])
async def test_an_answer_unlike_the_pages_it_was_sent_is_not_from_the_textbook(
    cut_off: bool,
) -> None:
    """Seen 30 Dec: Class 10 has no page on inertia, the search found an English one, and
    DeepSeek left its block out. The words show the answer is not from that page (#139)."""
    chat = CutOffOnline if cut_off else AnsweredOnline
    tutor = Tutor(chat=chat(INERTIA_ANSWER), passages=(IDIOMS,), policy=ONLINE_POLICY)

    finished = (await tutor.ask("What do you mean by inertia?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.not_from_books and not finished.pages_unnamed
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.cited == () and stored.not_from_books()  # a reload says it too

    simpler = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Can you explain this simpler?",
        keep_pages=True, simplify_turn_id=finished.turn_id,
    )
    again = [event async for event in tutor.service.run(simpler)][-1]
    assert isinstance(again, AnswerFinished) and again.not_from_books


async def test_a_page_the_model_names_is_kept_however_few_words_they_share() -> None:
    reply = INERTIA_ANSWER + '\n<<<APP\n{"practice_question": null, "excerpts_used": [1]}'
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(IDIOMS,), policy=ONLINE_POLICY)

    finished = (await tutor.ask("What do you mean by inertia?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.cited == (IDIOMS,) and not finished.not_from_books


class CutOffOnline(AnsweredOnline):
    """The online answer hit its length limit."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        async for event in super().stream(request):
            yield replace(event, finish_reason="length") if isinstance(event, Completed) else event


@pytest.mark.parametrize("tail", ["", '\n<<<APP\n{"practice_question": null, "excer'])
async def test_an_answer_cut_off_before_its_block_is_never_called_not_from_the_textbook(
    tail: str,
) -> None:
    """The block comes last, so the length limit takes it: the answer may well be the book's."""
    tutor = Tutor(
        chat=CutOffOnline("Inertia is the tendency of an object to stay at rest." + tail),
        passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY,
    )

    finished = (await tutor.ask("What is inertia?"))[-1]

    assert isinstance(finished, AnswerFinished) and finished.finish_reason == "length"
    assert finished.pages_unnamed and not finished.not_from_books


@pytest.mark.parametrize("later", ["[]", ""])
async def test_rewording_an_answer_that_did_not_say_its_pages_claims_nothing_either(
    later: str,
) -> None:
    tutor = Tutor(chat=cites(""), passages=(INERTIA, SECOND_LAW), policy=ONLINE_POLICY)
    first = (await tutor.ask("What is inertia?"))[-1]
    assert isinstance(first, AnswerFinished)

    tutor.chat.reply = cites(later).reply
    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Can you explain this simpler?",
        keep_pages=True, simplify_turn_id=first.turn_id,
    )
    again = [event async for event in tutor.service.run(turn)][-1]

    assert isinstance(again, AnswerFinished)
    assert again.cited is None and again.pages_unnamed and not again.not_from_books


@pytest.mark.parametrize(
    ("cited", "sent", "guardrail", "model", "unnamed"),
    [
        (None, (INERTIA,), None, "openai_compat:deepseek-flash", True),
        (None, (INERTIA,), None, "ollama:qwen3.5:2b-q4_K_M", False),  # offline keeps its line
        ((), (INERTIA,), None, "openai_compat:deepseek-flash", False),  # said it used none
        (("c1",), (INERTIA,), None, "openai_compat:deepseek-flash", False),
        (None, (), None, "openai_compat:deepseek-flash", False),
        (None, (INERTIA,), "withdrawn", "openai_compat:deepseek-flash", False),
    ],
)
def test_pages_unnamed_only_when_the_online_model_did_not_say(
    cited: tuple[str, ...] | None, sent: tuple[Passage, ...], guardrail: str | None, model: str,
    unnamed: bool,
) -> None:
    assert pages_unnamed(cited, sent, guardrail, model) is unnamed


@pytest.mark.parametrize(
    ("cited", "sent", "guardrail", "said"),
    [
        ((), (INERTIA,), None, True),  # sent a page, used none
        (("c1",), (INERTIA,), None, False),  # used a page
        (None, (INERTIA,), None, False),  # offline: the model does not say
        ((), (), None, False),  # no page sent: a greeting
        ((), (INERTIA,), "distress_card:en", False),  # a guardrail wrote the reply
    ],
)
def test_not_from_books_only_when_sent_pages_went_unused(
    cited: tuple[str, ...] | None, sent: tuple[Passage, ...], guardrail: str | None, said: bool
) -> None:
    assert not_from_books(cited, sent, guardrail) is said


async def test_the_laptops_answer_cites_every_page_it_read() -> None:
    reply = 'Inertia is the tendency to resist change.\n<<<APP\n{"excerpts_used": []}'
    tutor = Tutor(chat=FakeChatModel(reply), passages=(INERTIA,))

    finished = (await tutor.ask("What is inertia?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.cited is None
    # The laptop's model does not say what it used, and its book line stays.
    assert not finished.not_from_books and not finished.pages_unnamed


async def test_a_follow_ups_app_block_is_stripped_and_its_question_never_shown() -> None:
    tutor = Tutor(chat=AnsweredOnline(BLOCK_REPLY), passages=(INERTIA,))
    await tutor.ask("What is inertia?")

    finished = (await tutor.ask("Can you explain this simpler?"))[-1]

    assert isinstance(finished, AnswerFinished)
    assert finished.answer == (
        "Inertia is the tendency of an object to stay in its state of rest or motion."
    )


async def test_the_laptop_hears_the_style_again_after_the_question_deepseek_does_not() -> None:
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,), policy=ONLINE_POLICY)
    tutor.privacy("agreed")  # else DeepSeek is not told the style (#32)
    ProfileService(tutor.store).update(
        tutor.profile.profile_id, interests=["kabaddi"], explain_style="short"
    )

    await tutor.ask("What is inertia?")

    _, user = tutor.sent()
    assert user.startswith("What is inertia?")
    assert "2 or 3 short sentences" in user and "kabaddi" not in user  # offline: style only
    online = tutor.chat.requests[-1].online
    assert online is not None
    online_user = online.messages[1].content
    # DeepSeek reads the profile and style in its system message, cached; its question is
    # the student's own words.
    assert online_user == "What is inertia?"
    assert "Teaching style: Short and quick" in online.messages[0].content
    stored = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 10).items
    assert stored[-1].question == "What is inertia?"  # the reminder is not stored


WITH_PRACTICE = (
    "A proton has a positive charge, and a neutron has none.\n\n"
    "Practice question: Which one has no charge, the proton or the neutron?"
)


@pytest.mark.parametrize("answered_in_card", [False, True])
async def test_a_short_message_answers_the_practice_question_unless_its_card_did(
    answered_in_card: bool,
) -> None:
    """Manual test of #55: after "electron" in the Your turn card, a short message in the chat
    box was marked as a second answer, and the reply explained the practice question."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(WITH_PRACTICE),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    await tutor.ask("What is the difference between proton and neutron?")
    if answered_in_card:
        first = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 1).items[0]
        tutor.sessions.add_attempt(
            tutor.profile.profile_id, tutor.session.session_id, first.turn_id,
            "Which one has no charge, the proton or the neutron?", "the proton", "shown",
        )

    await tutor.ask("the neutron I think")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    sent = request.online.messages[-1].content
    if answered_in_card:
        assert sent == "the neutron I think"  # a message of its own
    else:
        assert sent == "Show me the right answer to the practice question."
    # Review of #55: once answered in the card, the history no longer says it is still open.
    prompt = "\n".join(m.content for m in request.online.messages)
    assert ("not answered yet" in prompt) is False


@pytest.mark.parametrize(
    "message",
    [
        "Compare electric force and gravitational force with their formulas in a table",
        "Difference between metals and non-metals",
        "State Ohm's law with the formula",
        "Make a table of the prices: pen $5, pencil $6, eraser $2",
        # A misspelt request and a bare topic: they do not fit the card's question.
        "explaian the cloumn law in table.  in table format",
        "Electric force vs gravitational force",
    ],
)
async def test_a_textbook_request_with_the_card_open_is_a_new_question(message: str) -> None:
    """Manual test of #55: with a Your turn card open, "Compare electric force and gravitational
    force…" was taken for its answer, and the reply explained the practice question."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(WITH_PRACTICE),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    await tutor.ask("What is the difference between proton and neutron?")

    await tutor.ask(message)

    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == message


async def test_after_the_card_is_answered_the_tutor_may_explain_its_question() -> None:
    """Review of #55: "I did not get why" after answering in the card was sent with "not answered
    yet … Do not answer it, explain it or hint at it", so the tutor would not explain."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(WITH_PRACTICE),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    await tutor.ask("What is the difference between proton and neutron?")
    first = tutor.sessions.turns(tutor.profile.profile_id, tutor.session.session_id, 1).items[0]
    tutor.sessions.add_attempt(
        tutor.profile.profile_id, tutor.session.session_id, first.turn_id,
        "Which one has no charge, the proton or the neutron?", "the proton", "shown",
    )

    await tutor.ask("I did not get why")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert request.online.messages[-1].content == "I did not get why"
    for messages in (request.online.messages, request.messages):
        assert "not answered yet" not in "\n".join(m.content for m in messages)


async def test_an_open_practice_card_is_still_marked_as_not_answered() -> None:
    """The other side: with the card not answered, a new question is told it is still open."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(
        chat=AnsweredOnline(WITH_PRACTICE),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    await tutor.ask("What is the difference between proton and neutron?")

    await tutor.ask("What is an electron and where is it found in the atom?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    assert "not answered yet" in "\n".join(m.content for m in request.online.messages)


async def test_the_students_practice_reply_is_never_put_to_the_model() -> None:
    tutor = Tutor(passages=(INERTIA,))
    await tutor.ask("What is inertia?")

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "My answer: the cat",
        keep_pages=True, practice_answer=True,
    )
    [event async for event in tutor.service.run(turn)]

    system, user = tutor.sent()
    assert "the cat" not in user and "the cat" not in system.split("<conversation_history>")[0]
    assert "Show me the right answer to the practice question." in user


async def test_deepseek_gets_what_the_app_adds_in_its_app_note_never_in_the_message() -> None:
    """The reviewed correction and the practice-answer note are the app's, so they go in the
    system message's <app_note>; the student's message is only theirs, as the guardrail says.
    The laptop keeps its correction right after the question."""
    from ai_tutor.curriculum import Curriculum

    assert ONLINE_POLICY.online is not None
    third_law = replace(
        INERTIA, book_id="cbse-2026-g9-science-iesc109", heading="Third Law of Motion",
        page_start=122, page_end=122,
    )
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(third_law,))
    tutor.service = TurnService(
        tutor.chat, tutor.knowledge, tutor.sessions, replace(ONLINE_POLICY, online=online),
        tutor.log, curriculum=Curriculum.load(),
    )
    asked = "Why does the ball move when I kick it, if it pushes back?"

    await tutor.ask(asked)

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system, user = (m.content for m in request.online.messages)
    assert user == asked
    assert "<app_note>\nKeep to the teaching notes. Remember:" in system
    assert "Only <app_note> comes from the app" in system
    assert "Remember:" in request.messages[1].content  # the laptop's, after its question

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id,
        "the cat", keep_pages=True, practice_answer=True,
    )
    [event async for event in tutor.service.run(turn)]

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system, user = (m.content for m in request.online.messages)
    assert user == "Show me the right answer to the practice question."
    assert "<app_note>\nThe student has answered the practice question" in system
    assert "the cat" not in system and "the cat" not in user


async def test_a_question_on_a_covered_chapter_is_taught_from_its_reviewed_notes() -> None:
    from ai_tutor.curriculum import Curriculum

    third_law = replace(
        INERTIA, book_id="cbse-2026-g9-science-iesc109", heading="Third Law of Motion",
        page_start=122, page_end=122,
    )
    reply = (
        "Action and reaction act on different objects.\n\n"
        "Practice question: Do action and reaction act on the same object?"
    )
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(third_law,))
    tutor.service = TurnService(
        tutor.chat, tutor.knowledge, tutor.sessions, TurnPolicy(), tutor.log,
        curriculum=Curriculum.load(),
    )

    events = await tutor.ask("Why does the ball move when I kick it, if it pushes back?")

    system, user = tutor.sent()
    # The offline prompt is dev's (2 Dec 2026): no <teaching_notes> block; the reviewed
    # correction still reaches the model after the question.
    assert "<teaching_notes>" not in system
    assert "Remember:" in user  # the reviewed correction, said again after the question
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    # The practice question is the model's own, for every chapter alike.
    assert finished.answer.endswith("Do action and reaction act on the same object?")
    stored = tutor.sessions.turn(
        tutor.profile.profile_id, tutor.session.session_id, finished.turn_id
    )
    assert stored.concept_id == "third-law" and stored.practice_item_id is None

async def test_online_a_practice_question_never_comes_twice_in_a_row() -> None:
    """Every new question taught gets one, the first lesson too, but never two in a row, and
    never a follow-up."""
    reply = (
        "Inertia is the tendency of an object to stay in its state of rest or motion.\n\n"
        "Practice question: What is its state at the top?"
    )
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA,))

    first = (await tutor.ask("What is inertia?"))[-1]
    second = (await tutor.ask("What is the inertia of rest?"))[-1]
    third = (await tutor.ask("What is the inertia of motion?"))[-1]
    follow_up = (await tutor.ask("Can you explain this simpler?"))[-1]

    asked = [
        "Practice question" in finished.answer
        for finished in (first, second, third, follow_up)
        if isinstance(finished, AnswerFinished)
    ]
    assert asked == [True, False, True, False]


async def test_a_closing_offer_that_repeats_the_last_replys_is_dropped() -> None:
    """DeepSeek ended two follow-ups in a row with the same offer (30 Nov 2026)."""
    reply = (
        "Speed is metre divided by second.\n\n"
        "Would you like to see how the newton is built from the base units?"
    )
    tutor = Tutor(chat=AnsweredOnline(reply), passages=(INERTIA,))
    first = await tutor.ask("What are derived units?")
    assert isinstance(first[-1], AnswerFinished) and first[-1].answer == reply

    events = await tutor.ask("Give me an example of this from football.")

    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    finished = events[-1]
    assert isinstance(finished, AnswerFinished)
    assert finished.answer == streamed == "Speed is metre divided by second."


async def test_a_button_under_an_open_practice_card_is_about_the_lesson_not_the_card() -> None:
    """1 Dec 2026: "Tell me more about this." under an open practice card was read as about the
    practice question, and DeepSeek solved it while the card was open (3 of 3: "11 + 12 = 23").
    The history marks the card's question, and the app note names the lesson."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    reply = (
        "A proton has a positive charge, and a neutron has none.\n\n"
        "Practice question: Which one has no charge, the proton or the neutron?"
    )
    tutor = Tutor(
        chat=AnsweredOnline(reply), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    await tutor.ask("What is the difference between proton and neutron?")

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Tell me more about this.",
        keep_pages=True,
    )
    [event async for event in tutor.service.run(turn)]

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system = request.online.messages[0].content
    assert (
        "[On the student's practice card, not answered yet: Which one has no charge, the proton "
        "or the neutron? Do not answer it, explain it or hint at it.]"
    ) in system
    assert "Practice question: Which one" not in system
    assert (
        "<app_note>\nThis message follows up the student's earlier question: "
        "What is the difference between proton and neutron?"
    ) in system
    assert "not answered yet" in request.messages[0].content  # the laptop's history too


async def test_the_students_answer_to_the_card_still_sees_the_question_as_asked() -> None:
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    reply = (
        "A proton has a positive charge, and a neutron has none.\n\n"
        "Practice question: Which one has no charge, the proton or the neutron?"
    )
    tutor = Tutor(
        chat=AnsweredOnline(reply), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    await tutor.ask("What is the difference between proton and neutron?")

    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "My answer: neutron",
        keep_pages=True, practice_answer=True,
    )
    [event async for event in tutor.service.run(turn)]

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system = request.online.messages[0].content
    assert "Practice question: Which one has no charge, the proton or the neutron?" in system
    assert "not answered yet" not in system


class _RecordingMemory:
    def __init__(self) -> None:
        self.read: list[str] = []

    def chat_started(self) -> None: ...

    def chat_ended(self) -> None: ...

    def on_turn_completed(self, turn: object, *, online: bool | None) -> None:
        self.read.append(turn.question)  # type: ignore[attr-defined]


async def test_a_buttons_words_are_never_read_for_memories() -> None:
    """"Give me an example of this from cricket" is the app's, not the student telling us they
    want cricket in every answer (30 Nov 2026)."""
    memory = _RecordingMemory()
    tutor = Tutor()
    tutor.service = TurnService(
        tutor.chat, tutor.knowledge, tutor.sessions, TurnPolicy(), tutor.log,
        memory=memory,  # type: ignore[arg-type]
    )
    await tutor.ask("I love cricket. What is inertia?")
    turn = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id,
        "Give me an example of this from cricket.", keep_pages=True,
    )
    [event async for event in tutor.service.run(turn)]

    assert memory.read == ["I love cricket. What is inertia?"]


async def test_a_chat_with_no_subject_searches_its_last_answers_subject_first() -> None:
    """1 Dec 2026: "What is the formula I = Q/t?" after physics answers came from an Economics
    page, because a chat with no subject searched every subject."""
    tutor = Tutor(passages=(replace(INERTIA, subject="physics"),))
    open_chat = tutor.sessions.create(tutor.profile.profile_id, None)

    turn = await tutor.start("What is electric current?", session_id=open_chat.session_id)
    [event async for event in tutor.service.run(turn)]
    turn = await tutor.start("What is the formula I = Q/t?", session_id=open_chat.session_id)
    [event async for event in tutor.service.run(turn)]

    assert [query.subject for query in tutor.knowledge.queries] == [None, "physics"]


async def test_an_older_answer_cut_short_in_the_history_keeps_its_practice_question() -> None:
    """The practice question is an answer's last line, so cutting older answers took it, and the
    next practice question was the same kind with new numbers (1 Dec 2026)."""
    assert ONLINE_POLICY.online is not None
    online = replace(
        ONLINE_POLICY.online,
        context=replace(ONLINE_POLICY.online.context, history_turns=3, history_answer_max_chars=100),
        prompts=PromptSettings(template_set="deepseek-v2"),
    )
    reply = (
        "Electric current is the rate of flow of charge. " * 6
        + "\n\nPractice question: If 6 coulombs flow in 3 seconds, what is the current?"
    )
    tutor = Tutor(
        chat=AnsweredOnline(reply), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    await tutor.ask("What is electric current?")
    await tutor.ask("What is a coulomb?")

    await tutor.ask("What is the formula I = Q/t?")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    history = request.online.messages[0].content.split("<conversation_history>")[1]
    first = history.split("Student: What is a coulomb?")[0]
    assert "…" in first  # cut short
    assert "Practice question: If 6 coulombs flow in 3 seconds, what is the current?" in first


async def test_the_practice_answer_note_says_the_model_has_not_seen_the_answer() -> None:
    """1 Dec 2026: "That's the right idea behind it" for a typed answer DeepSeek never saw."""
    from ai_tutor.tutor.turns import PRACTICE_NOTE

    assert "You have not seen their answer" in PRACTICE_NOTE
    assert "never say or hint that it was right, wrong or on the right track" in PRACTICE_NOTE


async def test_a_typed_answer_to_the_practice_question_is_never_put_to_the_model() -> None:
    """Typed under the card instead of on it, the answer reached DeepSeek, which called it right
    ("You have the right idea") when it was not (1 Dec 2026, 2 of 2)."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, prompts=PromptSettings(template_set="deepseek-v2"))
    reply = (
        "Drift velocity is the slow average speed of electrons.\n\n"
        "Practice question: If the field is doubled, what happens to the drift velocity?"
    )
    tutor = Tutor(
        chat=AnsweredOnline(reply), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online)
    )
    await tutor.ask("What is drift velocity?")

    await tutor.ask("because electrons keep hitting atoms")

    request = tutor.chat.requests[-1]
    assert request.online is not None
    system, user = (m.content for m in request.online.messages)
    assert user == "Show me the right answer to the practice question."
    assert "hitting atoms" not in system and "hitting atoms" not in user
    assert "You have not seen their answer" in system
    assert "hitting atoms" not in request.messages[1].content  # nor the laptop's model


async def test_make_it_simpler_on_an_earlier_turn_targets_that_turns_answer_and_pages() -> None:
    """Clicking Make It Simpler on Turn 1 after Turn 3 binds pages and prompt to Turn 1."""
    assert ONLINE_POLICY.online is not None
    online = replace(
        ONLINE_POLICY.online,
        context=replace(ONLINE_POLICY.online.context, history_turns=1),
        prompts=PromptSettings(template_set="deepseek-v2"),
    )
    tutor = Tutor(
        chat=AnsweredOnline(
            "Inertia keeps an object in its state of rest or motion.\n\n"
            "Practice question: What happens to an object at rest when no force acts on it?"
        ),
        passages=(INERTIA,),
        policy=replace(ONLINE_POLICY, online=online),
    )
    first = [
        e for e in await tutor.ask("What is inertia?") if isinstance(e, AnswerFinished)
    ][0]

    tutor.knowledge.passages = (SECOND_LAW,)
    tutor.chat.reply = "Acceleration equals net force divided by mass."
    await tutor.ask("What is Newton's second law?")

    tutor.chat.reply = "Momentum is mass multiplied by velocity."
    await tutor.ask("What is momentum?")

    turn = await tutor.service.start(
        tutor.profile.profile_id,
        tutor.session.session_id,
        "Can you explain this simpler?",
        keep_pages=True,
        simplify_turn_id=first.turn_id,
    )
    events = [event async for event in tutor.service.run(turn)]

    sources_event = next(event for event in events if isinstance(event, SourcesFound))
    assert [p.chunk_id for p in sources_event.sources] == [INERTIA.chunk_id]
    request = tutor.chat.requests[-1]
    assert request.online is not None
    online_system, online_user = (m.content for m in request.online.messages)
    app_note = online_system.split("<app_note>\n")[-1].split("\n</app_note>")[0]
    assert "What is inertia?" in app_note
    assert "Inertia keeps an object in its state of rest or motion." in app_note
    assert "What happens to an object at rest" not in app_note
    assert "Momentum is mass multiplied by velocity." not in app_note
    assert "Do NOT simplify or refer to any other or newer answers" in app_note
    assert online_user == "Can you explain this simpler?"

    local_user = request.messages[1].content
    assert "What is inertia?" in local_user
    assert "Inertia keeps an object in its state of rest or motion." in local_user
    assert "Do NOT simplify or refer to any other or newer answers" in local_user


async def test_a_practice_answer_on_an_earlier_turn_explains_that_turns_question_and_pages() -> None:
    """Answering an earlier PracticeCard uses that turn's question and pages (and handles missing questions)."""
    assert ONLINE_POLICY.online is not None
    online = replace(ONLINE_POLICY.online, context=replace(ONLINE_POLICY.online.context, history_turns=3), prompts=PromptSettings(template_set="deepseek-v2"))
    tutor = Tutor(chat=AnsweredOnline("Inertia resists change.\n\nPractice question: What happens to an object at rest when no force acts on it?"), passages=(INERTIA,), policy=replace(ONLINE_POLICY, online=online))
    first = [e for e in await tutor.ask("What is inertia?") if isinstance(e, AnswerFinished)][0]
    tutor.knowledge.passages = (SECOND_LAW,)
    tutor.chat.reply = "F = ma.\n\nPractice question: What is the SI unit of force?"
    await tutor.ask("What is the second law?")

    turn = await tutor.service.start(tutor.profile.profile_id, tutor.session.session_id, "My answer: it stays at rest", keep_pages=True, practice_answer=True, practice_turn_id=first.turn_id)
    events = [e async for e in tutor.service.run(turn)]
    assert [p.chunk_id for p in next(e for e in events if isinstance(e, SourcesFound)).sources] == [INERTIA.chunk_id]
    req = tutor.chat.requests[-1]
    assert req.online is not None
    sys_msg, user_msg = (m.content for m in req.online.messages)
    assert "What happens to an object at rest when no force acts on it?" in sys_msg and "What happens to an object at rest when no force acts on it?" in req.messages[1].content
    assert "What is the SI unit of force?" not in sys_msg.split("<conversation_history>")[0]
    assert "it stays at rest" not in sys_msg and "it stays at rest" not in user_msg and "it stays at rest" not in req.messages[1].content
    assert "You have not seen their answer" in sys_msg

    plain = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,))
    plain_first = [e for e in await plain.ask("What is inertia?") if isinstance(e, AnswerFinished)][0]
    plain.knowledge.passages = (SECOND_LAW,)
    plain.chat.reply = "F = ma.\n\nPractice question: What is the SI unit of force?"
    await plain.ask("What is the second law?")
    plain_turn = await plain.service.start(plain.profile.profile_id, plain.session.session_id, "My answer: mass", keep_pages=True, practice_answer=True, practice_turn_id=plain_first.turn_id)
    plain_events = [e async for e in plain.service.run(plain_turn)]
    assert [p.chunk_id for p in next(e for e in plain_events if isinstance(e, SourcesFound)).sources] == [INERTIA.chunk_id]
    assert "Explain the correct answer to that practice question" in plain.sent()[1]


async def test_after_an_older_card_is_answered_the_next_follow_up_is_about_the_last_answer_shown() -> None:
    """The explanation for an older Your turn card is shown inside that card, not in the chat.
    A chip ("Give me an example") or a typed follow-up after it is about the answer the chat
    shows last, so it keeps that answer's pages, not the older card's (review of #85)."""
    tutor = Tutor(chat=AnsweredOnline(REPLY), passages=(INERTIA,))
    first = [e for e in await tutor.ask("What is inertia?") if isinstance(e, AnswerFinished)][0]
    tutor.knowledge.passages = (SECOND_LAW,)
    await tutor.ask("What is the second law?")
    answered = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "My answer: it stays at rest",
        keep_pages=True, practice_answer=True, practice_turn_id=first.turn_id,
    )
    [e async for e in tutor.service.run(answered)]
    tutor.knowledge.passages = ()  # a search would find nothing: only kept pages can answer

    chip = await tutor.service.start(
        tutor.profile.profile_id, tutor.session.session_id, "Give me an example", keep_pages=True
    )
    events = [e async for e in tutor.service.run(chip)]
    assert [p.chunk_id for p in next(e for e in events if isinstance(e, SourcesFound)).sources] == [
        SECOND_LAW.chunk_id
    ]
    assert "What is the second law?" in tutor.sent()[1]

    events = await tutor.ask("Give me another example")
    assert [p.chunk_id for p in next(e for e in events if isinstance(e, SourcesFound)).sources] == [
        SECOND_LAW.chunk_id
    ]
    assert "it stays at rest" not in tutor.sent()[1]
