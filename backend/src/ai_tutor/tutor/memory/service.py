"""Coordinates gated memory jobs and their isolated extraction worker."""

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Literal

from ai_tutor.common.ids import new_id
from ai_tutor.common.logs import log_event
from ai_tutor.common.errors import ModelUnavailable
from ai_tutor.guardrails import Redactor, computer_name, stated_names
from ai_tutor.llm import ChatModel
from ai_tutor.tutor.memory.extractor import MemoryExtractor
from ai_tutor.tutor.memory.gate import should_extract
from ai_tutor.tutor.memory.models import MemoryExtractionJob
from ai_tutor.tutor.memory.prompt import PROMPT_VERSION
from ai_tutor.tutor.memory.store import MemoryStore
from ai_tutor.tutor.memory.validator import validate_output
from ai_tutor.tutor.records import PastTurn

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MemorySettings:
    enabled: bool = False
    sweep_every_n_turns: int = 5
    max_attempts: int = 2
    extractor_model: str | None = None
    event_ttl_days: int = 7
    inferred_ttl_days: int = 30
    learn_wait_seconds: float = 10.0
    quiet_seconds: float = 3.0
    max_calls_per_minute: int = 2
    max_calls_per_day: int = 40
    refusal_backoff_seconds: float = 300.0
    job_max_age_seconds: float = 600.0
    retry_delay_s: float = 1.0

    def __post_init__(self) -> None:
        if self.sweep_every_n_turns < 1:
            raise ValueError("sweep_every_n_turns must be at least 1")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.event_ttl_days < 1 or self.inferred_ttl_days < 1:
            raise ValueError("memory TTL values must be at least 1 day")
        if self.retry_delay_s < 0:
            raise ValueError("retry_delay_s cannot be negative")
        if self.learn_wait_seconds < 0 or self.quiet_seconds < 0:
            raise ValueError("memory wait and quiet times cannot be negative")
        if self.max_calls_per_minute < 1 or self.max_calls_per_day < 1:
            raise ValueError("memory call budgets must be at least 1")
        if self.refusal_backoff_seconds < 0 or self.job_max_age_seconds <= 0:
            raise ValueError("invalid memory backoff or job age")


class MemoryService:
    def __init__(
        self,
        store: MemoryStore,
        chat: ChatModel,
        *,
        settings: MemorySettings = MemorySettings(),
        extractor: MemoryExtractor | None = None,
        model_override: ChatModel | None = None,
    ) -> None:
        self._store = store
        self._chat = chat
        self._settings = settings
        self._extractor = extractor or MemoryExtractor()
        self._model_override = model_override
        self._budget_lock = Lock()
        self._call_times: deque[float] = deque()
        self._daily_day: str | None = None
        self._daily_used = 0
        self._chat_active = False
        self._last_chat_end = time.monotonic()
        self._backoff_until = 0.0
        self._retry_after: dict[str, float] = {}
        self._worker: asyncio.Task[None] | None = None
        self._active: asyncio.Task[MemoryExtractionJob | None] | None = None
        self._enqueue_tasks: set[asyncio.Task[None]] = set()
        self._wake = asyncio.Event()
        # Replaced, with any name the student gives, in everything sent to the online model.
        self._computer_name = computer_name()

    async def start(self) -> None:
        if not self._settings.enabled:
            return
        await asyncio.to_thread(self._store.expire_all_due, now=datetime.now(UTC))
        self._worker = asyncio.create_task(self._run_worker())

    async def aclose(self) -> None:
        if self._active is not None:
            self._active.cancel()
        if self._worker is not None:
            self._worker.cancel()
        for task in self._enqueue_tasks:
            task.cancel()
        tasks = [task for task in (self._worker, self._active) if task is not None]
        tasks.extend(self._enqueue_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._model_override is not None:
            await self._model_override.aclose()

    def chat_started(self) -> None:
        if not self._settings.enabled:
            return
        self._chat_active = True
        if self._active is not None:
            self._active.cancel()
        self._wake.set()

    def chat_ended(self) -> None:
        if not self._settings.enabled:
            return
        self._chat_active = False
        self._last_chat_end = time.monotonic()
        self._wake.set()

    def on_turn_completed(self, turn: PastTurn, *, online: bool | None) -> None:
        if not self._settings.enabled or online is False or turn.status != "completed":
            return
        task = asyncio.create_task(self._enqueue_turn(turn, check_online=online is None))
        self._enqueue_tasks.add(task)
        task.add_done_callback(self._enqueue_tasks.discard)

    async def _enqueue_turn(self, turn: PastTurn, *, check_online: bool) -> None:
        try:
            if check_online and await self._online_model() is None:
                return
            persisted = await asyncio.to_thread(
                self._store.turn_completed, turn.profile_id, turn.session_id, turn.turn_id
            )
            if not persisted or not await self._agreed(turn.profile_id):
                return
            await asyncio.to_thread(
                self.enqueue_on_turn_completed,
                turn.profile_id, turn.turn_id, turn.question,
                turn_seq=turn.seq, status=turn.status, mode="online",
            )
            self._wake.set()
        except Exception as error:
            log_event(
                logger, "memory.enqueue_failed", reason=type(error).__name__,
                level=logging.WARNING,
            )

    async def _run_worker(self) -> None:
        while True:
            try:
                jobs = await asyncio.to_thread(self._store.pending_jobs, 100)
                now = datetime.now(UTC)
                for job in jobs:
                    if (now - job.created_at).total_seconds() > self._settings.job_max_age_seconds:
                        await asyncio.to_thread(
                            self._store.fail, job.profile_id, job.turn_id,
                            attempts=job.attempts, status="skipped",
                            prompt_version=PROMPT_VERSION,
                        )
                        log_event(
                            logger, "memory.job_skipped", job_id=job.job_id,
                            status="skipped", reason="stale",
                        )
                        continue
                    clock = time.monotonic()
                    if (
                        self._chat_active
                        or clock < self._last_chat_end + self._settings.quiet_seconds
                        or self._in_backoff(clock)
                        or clock < self._retry_after.get(job.job_id, 0)
                    ):
                        continue
                    self._active = asyncio.create_task(
                        self.process_job(job.profile_id, job.turn_id, managed=True)
                    )
                    try:
                        await self._active
                    except asyncio.CancelledError:
                        if asyncio.current_task() is not None and asyncio.current_task().cancelling():
                            raise
                    finally:
                        self._active = None
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log_event(
                    logger, "memory.worker_failed", reason=type(error).__name__,
                    level=logging.WARNING,
                )
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=1.0)
            except TimeoutError:
                pass

    def enqueue_on_turn_completed(
        self,
        profile_id: str | None,
        turn_id: str,
        user_message: str,
        *,
        turn_seq: int,
        status: str,
        mode: Literal["online", "offline"],
    ) -> tuple[MemoryExtractionJob, bool] | None:
        """Insert one eligible job; scheduling and turn-flow wiring are left to the caller."""
        if (
            not self._settings.enabled
            or profile_id is None
            or status != "completed"
            or mode != "online"
        ):
            return None

        gate_fired = should_extract(user_message)
        log_event(
            logger, "memory.gate_fired", profile_id=profile_id, turn_id=turn_id,
            gate_fired=gate_fired,
        )
        sweep_due = turn_seq % self._settings.sweep_every_n_turns == 0
        log_event(
            logger, "memory.sweep_due", profile_id=profile_id, turn_id=turn_id,
            sweep_due=sweep_due,
        )
        if not gate_fired and not sweep_due:
            return None
        job = MemoryExtractionJob(
            job_id=new_id(),
            profile_id=profile_id,
            turn_id=turn_id,
            status="pending",
            attempts=0,
            prompt_version=PROMPT_VERSION,
            created_at=datetime.now(UTC),
        )
        stored, created = self._store.enqueue(job)
        if stored is None:
            return None
        return stored, created

    async def join(self, profile_id: str, turn_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Wait briefly for an existing job without starting or forcing extraction."""
        try:
            deadline = time.monotonic() + self._settings.learn_wait_seconds
            while True:
                job = await asyncio.to_thread(self._store.job, profile_id, turn_id)
                if job is None or job.status in ("failed", "skipped"):
                    return (), ()
                if job.status == "done":
                    results = await asyncio.to_thread(
                        self._store.learned_for_turn,
                        profile_id, turn_id, now=datetime.now(UTC),
                    )
                    return (
                        tuple(text for kind, text in results if kind == "interest"),
                        tuple(text for kind, text in results if kind != "interest"),
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return (), ()
                await asyncio.sleep(min(0.1, remaining))
        except Exception as error:
            log_event(
                logger, "memory.join_failed", reason=type(error).__name__,
                level=logging.WARNING,
            )
            return (), ()

    async def process_job(
        self, profile_id: str, turn_id: str, *, managed: bool = False
    ) -> MemoryExtractionJob | None:
        """Run or retry one pending job; errors affect only job state, never the chat turn."""
        job = await asyncio.to_thread(self._store.job, profile_id, turn_id)
        if (
            job is None
            or job.status != "pending"
            or not self._settings.enabled
        ):
            return job
        if not await self._agreed(profile_id):
            # Skipped on the Privacy page since the job was made: nothing more is learned.
            await asyncio.to_thread(
                self._store.fail,
                profile_id, turn_id, attempts=job.attempts, status="skipped",
                prompt_version=PROMPT_VERSION,
            )
            log_event(
                logger, "memory.job_skipped", job_id=job.job_id, status="skipped",
                reason="not_agreed", prompt_version=PROMPT_VERSION,
            )
            return await asyncio.to_thread(self._store.job, profile_id, turn_id)
        started = time.perf_counter()
        if job.attempts >= self._settings.max_attempts:
            await asyncio.to_thread(
                self._store.fail,
                profile_id,
                turn_id,
                attempts=job.attempts,
                status="failed",
                prompt_version=PROMPT_VERSION,
            )
            log_event(
                logger,
                "memory.job_failed",
                level=logging.WARNING,
                job_id=job.job_id,
                status="failed",
                attempts=job.attempts,
                accepted=0,
                rejected=0,
                reason="attempts_exhausted",
                latency_ms=round((time.perf_counter() - started) * 1000),
                prompt_version=PROMPT_VERSION,
            )
            return await asyncio.to_thread(self._store.job, profile_id, turn_id)
        model: ChatModel | None = None
        for attempt in range(job.attempts + 1, self._settings.max_attempts + 1):
            try:
                if model is None:
                    model = await self._online_model()
                if model is None:
                    if managed:
                        self._retry_after[job.job_id] = time.monotonic() + 1.0
                        return job
                    await asyncio.to_thread(
                        self._store.fail,
                        profile_id, turn_id, attempts=job.attempts, status="skipped",
                        prompt_version=PROMPT_VERSION,
                    )
                    log_event(
                        logger,
                        "memory.job_skipped",
                        job_id=job.job_id,
                        status="skipped",
                        reason="online_model_unavailable",
                        latency_ms=round((time.perf_counter() - started) * 1000),
                        prompt_version=PROMPT_VERSION,
                    )
                    return await asyncio.to_thread(self._store.job, profile_id, turn_id)
                context = await asyncio.to_thread(self._store.context, profile_id, turn_id)
                if context is None:
                    raise RuntimeError("turn context unavailable")
                student_message, last_assistant, turn_seq = context
                sources = ((turn_id, student_message),) if student_message else ()
                if turn_seq % self._settings.sweep_every_n_turns == 0:
                    sources = await asyncio.to_thread(
                        self._store.sweep_context, profile_id, turn_id,
                        limit=self._settings.sweep_every_n_turns+1,
                    )
                    student_message = "\n".join(message for _, message in sources)
                if not sources:
                    # Asked before the student agreed: never read.
                    await asyncio.to_thread(
                        self._store.fail,
                        profile_id, turn_id, attempts=job.attempts, status="skipped",
                        prompt_version=PROMPT_VERSION,
                    )
                    log_event(
                        logger, "memory.job_skipped", job_id=job.job_id, status="skipped",
                        reason="before_agreed", prompt_version=PROMPT_VERSION,
                    )
                    return await asyncio.to_thread(self._store.job, profile_id, turn_id)
                # L1, as in an answer's own prompt: the student's messages, and the tutor's last
                # reply that can repeat them, are sent with personal details replaced. Names: the
                # laptop's, and any the student gave in this chat ("my name is Amit"). Quotes are
                # still checked against what the student wrote, so a fact quoted with a
                # placeholder in it is not kept.
                said = stated_names(
                    *await asyncio.to_thread(self._store.chat_questions, profile_id, turn_id)
                )
                redact = Redactor([self._computer_name, *said])
                moment = datetime.now(UTC)
                keys = await asyncio.to_thread(
                    self._store.existing_keys, profile_id, now=moment
                )
                unclassified = await asyncio.to_thread(
                    self._store.unclassified_memories,
                    profile_id, limit=10, now=moment,
                )
                domains = await asyncio.to_thread(self._store.memory_domains)
                if not await self._reserve_call():
                    return job
                if not await asyncio.to_thread(
                    self._store.begin_attempt, profile_id, turn_id, attempt
                ):
                    return await asyncio.to_thread(self._store.job, profile_id, turn_id)
                log_event(
                    logger, "memory.extraction_started",
                    profile_id=profile_id, turn_id=turn_id,
                    student_chars=len(student_message),
                    student_messages=len(sources),
                    reply_chars=len(last_assistant),
                    key_count=len(keys),
                    unclassified_count=len(unclassified),
                    domain_count=len(domains),
                )
                raw = await self._extractor.extract(
                    model, redact(student_message).text, redact(last_assistant).text,
                    keys, unclassified, domains,
                )
                log_event(
                    logger, "memory.extraction_completed",
                    profile_id=profile_id, turn_id=turn_id,
                    student_chars=len(student_message),
                    student_messages=len(sources),
                    reply_chars=len(last_assistant),
                    key_count=len(keys),
                    unclassified_count=len(unclassified),
                    domain_count=len(domains),
                )
                result = validate_output(
                    raw,
                    student_message,
                    event_ttl_days=self._settings.event_ttl_days,
                    inferred_ttl_days=self._settings.inferred_ttl_days,
                    unclassified_ids=frozenset(memory_id for memory_id, _ in unclassified),
                )
                candidate_sources = tuple(
                    (candidate, source_id)
                    for candidate in result.candidates
                    for source_id, message in reversed(sources)
                    if candidate.evidence_quote.casefold() in message.casefold()
                )
                # The same quote may occur in multiple messages; use the most recent source.
                unique_sources = tuple(
                    next((item for item in candidate_sources if item[0] is candidate))
                    for candidate in result.candidates
                    if any(item[0] is candidate for item in candidate_sources)
                )
                accepted = await asyncio.to_thread(
                    self._store.project, profile_id, turn_id, unique_sources,
                    result.domain_classifications, attempts=attempt,
                    now=datetime.now(UTC), prompt_version=PROMPT_VERSION,
                )
                log_event(
                    logger,
                    "memory.job_finished",
                    job_id=job.job_id,
                    profile_id=profile_id,  # telemetry-hook: links the job to its session
                    turn_id=turn_id,
                    status="done",
                    accepted=accepted,
                    rejected=result.rejected_count,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    prompt_version=PROMPT_VERSION,
                )
                return await asyncio.to_thread(self._store.job, profile_id, turn_id)
            except Exception as error:
                final = attempt >= self._settings.max_attempts
                if isinstance(error, ModelUnavailable):
                    with self._budget_lock:
                        self._backoff_until = (
                            time.monotonic() + self._settings.refusal_backoff_seconds
                        )
                await asyncio.to_thread(
                    self._store.fail,
                    profile_id, turn_id, attempts=attempt,
                    status="failed" if final else "pending",
                    prompt_version=PROMPT_VERSION,
                )
                log_event(
                    logger,
                    "memory.job_failed",
                    level=logging.WARNING,
                    job_id=job.job_id,
                    profile_id=profile_id,  # telemetry-hook
                    turn_id=turn_id,
                    status="failed" if final else "pending",
                    attempts=attempt,
                    reason=type(error).__name__,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    prompt_version=PROMPT_VERSION,
                )
                if final:
                    return await asyncio.to_thread(self._store.job, profile_id, turn_id)
                if managed:
                    self._retry_after[job.job_id] = (
                        time.monotonic() + max(1.0, self._settings.retry_delay_s)
                    )
                    return await asyncio.to_thread(self._store.job, profile_id, turn_id)
                await asyncio.sleep(self._settings.retry_delay_s)
        return await asyncio.to_thread(self._store.job, profile_id, turn_id)

    async def _agreed(self, profile_id: str) -> bool:
        """Only a student who agreed to the personal questions has their words read online to
        learn about them (privacy policy, "For an online answer"). Asked as a job is made and
        again as it runs: the student may skip them in between."""
        return await asyncio.to_thread(self._store.agreed, profile_id)

    async def _online_model(self) -> ChatModel | None:
        online_model = getattr(self._chat, "online_model", None)
        if callable(online_model):
            online = await online_model()
        else:
            online = self._chat if await self._chat.online_ready() else None
        if online is None:
            return None
        return self._model_override or online

    async def _reserve_call(self) -> bool:
        local_now = datetime.now().astimezone()
        day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        attempts_today = await asyncio.to_thread(
            self._store.attempts_today,
            day_start.astimezone(UTC),
            day_end.astimezone(UTC),
        )
        day_key = day_start.date().isoformat()
        monotonic_now = time.monotonic()
        with self._budget_lock:
            while self._call_times and self._call_times[0] <= monotonic_now - 60:
                self._call_times.popleft()
            if self._daily_day != day_key:
                self._daily_day = day_key
                self._daily_used = attempts_today
            else:
                self._daily_used = max(self._daily_used, attempts_today)
            if (
                self._chat_active
                or monotonic_now < (
                    self._last_chat_end + self._settings.quiet_seconds
                )
                or monotonic_now < self._backoff_until
                or len(self._call_times) >= self._settings.max_calls_per_minute
                or self._daily_used >= self._settings.max_calls_per_day
            ):
                return False
            self._call_times.append(monotonic_now)
            self._daily_used += 1
            return True

    def _in_backoff(self, moment: float) -> bool:
        with self._budget_lock:
            return moment < self._backoff_until
