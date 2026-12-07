"""Memory operations backed by the lock-protected tutor SQLite store."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from ai_tutor.tutor.memory.models import (
    JobStatus,
    MemoryCandidate,
    MemoryDomainClassification,
    MemoryExtractionJob,
    MemoryKind,
)

if TYPE_CHECKING:
    from ai_tutor.storage.providers.sqlite.tutor import SqliteTutorStore


class MemoryStore:
    """Small memory-facing adapter; all SQL stays inside SqliteTutorStore transactions."""

    def __init__(self, tutor_store: SqliteTutorStore) -> None:
        self._store = tutor_store

    def enqueue(self, job: MemoryExtractionJob) -> tuple[MemoryExtractionJob | None, bool]:
        return self._store.enqueue_memory_job(job)

    def job(self, profile_id: str, turn_id: str) -> MemoryExtractionJob | None:
        return self._store.memory_job(profile_id, turn_id)

    def turn_completed(self, profile_id: str, session_id: str, turn_id: str) -> bool:
        return self._store.memory_turn_completed(profile_id, session_id, turn_id)

    def agreed(self, profile_id: str) -> bool:
        """The student agreed to the personal questions (StudentProfile.agreed_to_personal)."""
        return self._store.profile(profile_id).agreed_to_personal

    def pending_jobs(self, limit: int = 20) -> list[MemoryExtractionJob]:
        return self._store.pending_memory_jobs(limit)

    def context(self, profile_id: str, turn_id: str) -> tuple[str, str, int] | None:
        return self._store.memory_job_context(profile_id, turn_id)

    def sweep_context(
        self, profile_id: str, turn_id: str, *, limit: int
    ) -> tuple[tuple[str, str], ...]:
        return self._store.memory_sweep_context(profile_id, turn_id, limit=limit)

    def chat_questions(self, profile_id: str, turn_id: str) -> tuple[str, ...]:
        return self._store.memory_chat_questions(profile_id, turn_id)

    def unclassified_memories(
        self, profile_id: str, *, limit: int = 10, now: datetime
    ) -> tuple[tuple[str, str], ...]:
        return self._store.unclassified_memories(profile_id, limit=limit, now=now)

    def memory_domains(self) -> tuple[tuple[str, str], ...]:
        return self._store.memory_domains()

    def learned_for_turn(
        self, profile_id: str, turn_id: str, *, now: datetime
    ) -> tuple[tuple[MemoryKind, str], ...]:
        return self._store.learned_memories_for_turn(profile_id, turn_id, now=now)

    def project(
        self,
        profile_id: str,
        turn_id: str,
        candidate_sources: Sequence[tuple[MemoryCandidate, str]],
        domain_classifications: Sequence[MemoryDomainClassification],
        *,
        attempts: int,
        now: datetime,
        prompt_version: str,
    ) -> int:
        return self._store.project_memory_job(
            profile_id, turn_id, candidate_sources, domain_classifications,
            attempts=attempts, now=now, prompt_version=prompt_version,
        )

    def expire_all_due(self, *, now: datetime) -> int:
        return self._store.expire_due_memories(now)

    def existing_keys(self, profile_id: str, *, now: datetime) -> tuple[str, ...]:
        return self._store.memory_keys(profile_id, now=now)[:30]

    def fail(
        self,
        profile_id: str,
        turn_id: str,
        *,
        attempts: int,
        status: JobStatus,
        prompt_version: str,
    ) -> None:
        self._store.fail_memory_job(
            profile_id, turn_id, attempts=attempts, status=status,
            prompt_version=prompt_version,
        )

    def begin_attempt(self, profile_id: str, turn_id: str, attempts: int) -> bool:
        return self._store.begin_memory_attempt(profile_id, turn_id, attempts)

    def attempts_today(self, start: datetime, end: datetime) -> int:
        return self._store.memory_attempts_between(start, end)

