"""Memory jobs do not delay student turns and join without issuing another call."""

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta

import pytest

from ai_tutor.common.errors import ModelTimeout, ModelUnavailable
from ai_tutor.llm import ChatModel
from ai_tutor.llm.testing import FakeChatModel
from ai_tutor.tutor.memory.extractor import MemoryExtractor
from ai_tutor.tutor.memory.models import MemoryExtractionJob
from ai_tutor.tutor.memory.service import MemoryService, MemorySettings
from ai_tutor.tutor.memory.store import MemoryStore
from ai_tutor.tutor.tests.test_turns import REPLY, Tutor


class OnlineChat(FakeChatModel):
    def __init__(self) -> None:
        super().__init__(REPLY, answers_online=True)
        self.extract_model = FakeChatModel("unused")

    async def online_model(self) -> FakeChatModel:
        return self.extract_model


class ControlledExtractor(MemoryExtractor):
    def __init__(self, *, blocked: bool = False, refuse: bool = False) -> None:
        self.calls = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        if not blocked:
            self.release.set()
        self.refuse = refuse

    async def extract(
        self, model: ChatModel, student_message: str, last_assistant_message: str = "",
        existing_keys: tuple[str, ...] = (),
        unclassified: tuple[tuple[str, str], ...] = (),
        domain_catalog: tuple[tuple[str, str], ...] = (),
    ) -> str:
        _ = model, last_assistant_message, existing_keys, unclassified, domain_catalog
        self.calls += 1
        self.started.set()
        await self.release.wait()
        if self.refuse:
            raise ModelUnavailable("gateway refused", None)
        event = "watched" in student_message
        quote = "I watched cricket yesterday" if event else "I love cricket"
        return json.dumps({"candidates": [{
            "kind": "interest",
            "key": "cricket",
            "value": "watched cricket yesterday" if event else "likes cricket",
            "persistence": "persistent",
            "statement_type": "event" if event else "explicit_self_report",
            "confidence": 0.9,
            "evidence_quote": quote,
            "domain": "sports",
        }]})


def attach(
    tutor: Tutor, extractor: ControlledExtractor, *, agree: bool = True, **settings: object
) -> MemoryService:
    memory = MemoryService(
        MemoryStore(tutor.store),
        tutor.chat,
        settings=MemorySettings(
            enabled=True, quiet_seconds=0, learn_wait_seconds=2, **settings
        ),
        extractor=extractor,
    )
    tutor.service._memory = memory
    # Only a student who agreed to the personal questions is learned about.
    if agree:
        tutor.privacy("agreed")
    return memory


async def wait_for_job(tutor: Tutor, turn_id: str) -> MemoryExtractionJob:
    async with asyncio.timeout(3):
        while True:
            job = tutor.store.memory_job(tutor.profile.profile_id, turn_id)
            if job is not None:
                return job
            await asyncio.sleep(0.01)


async def test_chat_does_not_wait_for_extraction_and_learn_joins_once() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor(blocked=True)
    memory = attach(tutor, extractor)
    await memory.start()
    try:
        started = time.monotonic()
        turn = await tutor.start("I love cricket")
        events = [event async for event in tutor.service.run(turn)]
        elapsed = time.monotonic() - started
        assert events and elapsed < 0.5
        await wait_for_job(tutor, turn.turn_id)
        await asyncio.wait_for(extractor.started.wait(), 3)
        joining = asyncio.create_task(memory.join(tutor.profile.profile_id, turn.turn_id))
        await asyncio.sleep(0.05)
        assert not joining.done()
        extractor.release.set()
        interests, notes = await asyncio.wait_for(joining, 3)
        assert (interests, notes) == (("likes cricket",), ())
        assert await memory.join(tutor.profile.profile_id, turn.turn_id) == (interests, notes)
        assert extractor.calls == 1
        assert tutor.store.profile(tutor.profile.profile_id).interests == ("likes cricket",)
    finally:
        extractor.release.set()
        await memory.aclose()
        tutor.store.close()


async def test_learn_timeout_does_not_cancel_worker() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor(blocked=True)
    memory = attach(tutor, extractor)
    await memory.start()
    try:
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        await wait_for_job(tutor, turn.turn_id)
        await asyncio.wait_for(extractor.started.wait(), 3)
        memory._settings = MemorySettings(enabled=True, quiet_seconds=0, learn_wait_seconds=0.05)
        assert await memory.join(tutor.profile.profile_id, turn.turn_id) == ((), ())
        assert tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id).status == "pending"
        extractor.release.set()
        async with asyncio.timeout(3):
            while tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id).status != "done":
                await asyncio.sleep(0.01)
        assert tutor.store.profile_memories(
            tutor.profile.profile_id, now=datetime.now(UTC)
        )[0].norm_key == "cricket"
        assert extractor.calls == 1
    finally:
        extractor.release.set()
        await memory.aclose()
        tutor.store.close()


async def test_event_is_saved_but_never_projected_as_interest() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor)
    await memory.start()
    try:
        turn = await tutor.start("I watched cricket yesterday")
        _ = [event async for event in tutor.service.run(turn)]
        await wait_for_job(tutor, turn.turn_id)
        assert await memory.join(tutor.profile.profile_id, turn.turn_id) == ((), ())
        [record] = tutor.store.list_by_domain(
            tutor.profile.profile_id, "sports", now=datetime.now(UTC)
        )
        assert (record.kind, record.persistence) == ("event", "temporary")
        assert record.expires_at is not None
        assert timedelta(days=6, hours=23) < record.expires_at - record.first_seen_at <= timedelta(days=7)
        assert tutor.store.profile(tutor.profile.profile_id).interests == ()
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_chat_priority_defers_pending_job_and_quiet_period() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor)
    memory._settings = MemorySettings(enabled=True, quiet_seconds=0.2)
    await memory.start()
    try:
        memory.chat_started()
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        job = await wait_for_job(tutor, turn.turn_id)
        memory.chat_started()
        await asyncio.sleep(0.25)
        assert extractor.calls == 0
        assert tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id).attempts == 0
        memory.chat_ended()
        await asyncio.sleep(0.1)
        assert extractor.calls == 0
        await asyncio.wait_for(extractor.started.wait(), 3)
        assert job.status == "pending"
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_refusal_opens_backoff_without_affecting_chat() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor(refuse=True)
    memory = attach(tutor, extractor, refusal_backoff_seconds=2)
    await memory.start()
    try:
        first = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(first)]
        await wait_for_job(tutor, first.turn_id)
        await asyncio.wait_for(extractor.started.wait(), 3)
        async with asyncio.timeout(3):
            while tutor.store.memory_job(tutor.profile.profile_id, first.turn_id).attempts != 1:
                await asyncio.sleep(0.01)
        second = await tutor.start("I like drawing")
        events = [event async for event in tutor.service.run(second)]
        assert events
        await wait_for_job(tutor, second.turn_id)
        await asyncio.sleep(0.2)
        assert extractor.calls == 1
        assert tutor.store.profile_memories(
            tutor.profile.profile_id, now=datetime.now(UTC)
        ) == []
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_budget_and_stale_jobs_are_deferred_and_skipped() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor, max_calls_per_minute=2, job_max_age_seconds=1.5)
    await memory.start()
    try:
        first = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(first)]
        await wait_for_job(tutor, first.turn_id)
        await asyncio.wait_for(extractor.started.wait(), 3)
        async with asyncio.timeout(3):
            while tutor.store.memory_job(tutor.profile.profile_id, first.turn_id).status != "done":
                await asyncio.sleep(0.01)
        second = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(second)]
        await wait_for_job(tutor, second.turn_id)
        async with asyncio.timeout(3):
            while tutor.store.memory_job(tutor.profile.profile_id, second.turn_id).status != "done":
                await asyncio.sleep(0.01)
        third = await tutor.start("I like drawing")
        _ = [event async for event in tutor.service.run(third)]
        job = await wait_for_job(tutor, third.turn_id)
        assert job.status == "pending" and job.attempts == 0
        async with asyncio.timeout(4):
            while tutor.store.memory_job(tutor.profile.profile_id, third.turn_id).status != "skipped":
                await asyncio.sleep(0.05)
        assert extractor.calls == 2
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_failed_or_cancelled_turns_and_offline_answers_do_not_enqueue() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor)
    await memory.start()
    try:
        cancelled = await tutor.start("I love cricket")
        stream = tutor.service.run(cancelled)
        await anext(stream)
        await stream.aclose()
        await asyncio.sleep(0.1)
        assert tutor.store.memory_job(tutor.profile.profile_id, cancelled.turn_id) is None

        tutor.chat.answers_online = False
        offline = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(offline)]
        await asyncio.sleep(0.1)
        assert tutor.store.memory_job(tutor.profile.profile_id, offline.turn_id) is None
        tutor.chat.answers_online = True
        tutor.chat.fail_after_words = 1
        failed = await tutor.start("I love cricket")
        with pytest.raises(ModelTimeout):
            _ = [event async for event in tutor.service.run(failed)]
        await asyncio.sleep(0.1)
        assert tutor.store.memory_job(tutor.profile.profile_id, failed.turn_id) is None
        assert extractor.calls == 0
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_nothing_is_learned_about_a_student_who_skipped_the_personal_questions() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor)
    tutor.privacy("skipped")
    await memory.start()
    try:
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        await asyncio.sleep(0.1)
        assert tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id) is None
        assert await memory.join(tutor.profile.profile_id, turn.turn_id) == ((), ())
        assert extractor.calls == 0
        assert tutor.store.profile(tutor.profile.profile_id).interests == ()
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_a_job_made_before_the_student_skipped_the_personal_questions_never_runs() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor)  # not started: the job waits for the worker
    try:
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        await wait_for_job(tutor, turn.turn_id)

        tutor.privacy("skipped")  # on the Privacy page, before the job ran
        job = await memory.process_job(tutor.profile.profile_id, turn.turn_id)

        assert job is not None and job.status == "skipped"
        assert extractor.calls == 0
        assert tutor.store.profile(tutor.profile.profile_id).interests == ()
    finally:
        await memory.aclose()
        tutor.store.close()


class RecordingExtractor(ControlledExtractor):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    async def extract(self, model: ChatModel, student_message: str, *args: object) -> str:
        self.messages.append(student_message)
        return await super().extract(model, student_message, *args)  # type: ignore[arg-type]


async def test_switching_to_im_in_mid_chat_sweeps_only_later_questions() -> None:
    tutor = Tutor(OnlineChat())
    tutor.chat.id = "openai_compat:test"
    extractor = RecordingExtractor()
    memory = attach(tutor, extractor, agree=False)
    tutor.privacy("skipped")
    await memory.start()
    try:
        for text in ("secret one", "secret two"):
            _ = [event async for event in tutor.service.run(await tutor.start(text))]
        await asyncio.sleep(0.01)
        tutor.privacy("agreed")
        await asyncio.sleep(0.01)
        for text in ("public one", "public two"):
            _ = [event async for event in tutor.service.run(await tutor.start(text))]
        fifth = await tutor.start("public three")
        _ = [event async for event in tutor.service.run(fifth)]
        await wait_for_job(tutor, fifth.turn_id)
        await memory.join(tutor.profile.profile_id, fifth.turn_id)

        assert extractor.messages
        assert all("secret" not in message for message in extractor.messages)
        assert "public one\npublic two\npublic three" in extractor.messages
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_a_sweep_of_only_pre_agreement_turns_is_skipped_not_failed() -> None:
    tutor = Tutor(OnlineChat())
    tutor.chat.id = "openai_compat:test"
    extractor = RecordingExtractor()
    memory = attach(tutor, extractor, agree=False)  # not started: the job waits
    tutor.privacy("agreed")
    try:
        _ = [event async for event in tutor.service.run(await tutor.start("one"))]
        for text in ("two", "three", "four"):
            _ = [event async for event in tutor.service.run(await tutor.start(text))]
        fifth = await tutor.start("five")
        _ = [event async for event in tutor.service.run(fifth)]
        await wait_for_job(tutor, fifth.turn_id)
        await asyncio.sleep(0.01)
        tutor.privacy("agreed")  # answered again: everything above is now "before"

        job = await memory.process_job(tutor.profile.profile_id, fifth.turn_id)

        assert job is not None and job.status == "skipped"
        assert extractor.calls == 0
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_disabled_and_missing_profile_do_not_enqueue() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor()
    memory = MemoryService(MemoryStore(tutor.store), tutor.chat, extractor=extractor)
    tutor.service._memory = memory
    try:
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        await asyncio.sleep(0.05)
        assert tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id) is None
        enabled = MemoryService(
            MemoryStore(tutor.store), tutor.chat,
            settings=MemorySettings(enabled=True), extractor=extractor,
        )
        assert enabled.enqueue_on_turn_completed(
            None, turn.turn_id, turn.question,
            turn_seq=1, status="completed", mode="online",
        ) is None
        assert extractor.calls == 0
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_sweep_extracts_from_an_earlier_online_student_turn() -> None:
    tutor = Tutor(OnlineChat())
    tutor.chat.id = "openai_compat:test"
    tutor.privacy("agreed")  # the sweep reads only what was asked after this (#35)
    first = await tutor.start("I love cricket")
    _ = [event async for event in tutor.service.run(first)]
    for _ in range(3):
        turn = await tutor.start("Explain inertia please")
        _ = [event async for event in tutor.service.run(turn)]
    extractor = ControlledExtractor()
    memory = attach(tutor, extractor, agree=False)
    await memory.start()
    try:
        fifth = await tutor.start("Explain acceleration please")
        _ = [event async for event in tutor.service.run(fifth)]
        job = await wait_for_job(tutor, fifth.turn_id)
        assert job.status in ("pending", "done")
        assert await memory.join(tutor.profile.profile_id, fifth.turn_id) == ((), ())
        [record] = tutor.store.profile_memories(
            tutor.profile.profile_id, now=datetime.now(UTC)
        )
        assert record.source_turn_id == first.turn_id
        assert tutor.store.profile(tutor.profile.profile_id).interests == ("likes cricket",)
    finally:
        await memory.aclose()
        tutor.store.close()


async def test_refusal_retries_then_fails_without_writing_memories() -> None:
    tutor = Tutor(OnlineChat())
    extractor = ControlledExtractor(refuse=True)
    memory = attach(tutor, extractor, refusal_backoff_seconds=0, max_attempts=2)
    await memory.start()
    try:
        turn = await tutor.start("I love cricket")
        _ = [event async for event in tutor.service.run(turn)]
        await wait_for_job(tutor, turn.turn_id)
        async with asyncio.timeout(5):
            while tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id).status != "failed":
                await asyncio.sleep(0.05)
        job = tutor.store.memory_job(tutor.profile.profile_id, turn.turn_id)
        assert job.attempts == 2 and extractor.calls == 2
        assert tutor.store.profile_memories(
            tutor.profile.profile_id, now=datetime.now(UTC)
        ) == []
    finally:
        await memory.aclose()
        tutor.store.close()
