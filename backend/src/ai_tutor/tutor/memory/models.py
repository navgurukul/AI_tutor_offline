"""Values shared by the student-memory extractor, service, and SQLite store."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

MemoryKind = Literal[
    "interest", "preference", "goal", "strength", "difficulty", "activity", "event", "note",
]
MemoryPersistence = Literal["persistent", "temporary"]
MemoryStatus = Literal["candidate", "active", "expired", "deleted"]
MemoryCreator = Literal["llm", "rule", "user"]
MemoryDomainSource = Literal["lexicon", "llm", "user", "unclassified"]
StatementType = Literal["explicit_self_report", "event", "inferred"]
JobStatus = Literal["pending", "done", "failed", "skipped"]


@dataclass(frozen=True)
class MemoryCandidate:
    kind: MemoryKind
    norm_key: str
    value: str
    persistence: MemoryPersistence
    statement_type: StatementType
    confidence: float
    evidence_quote: str
    domain: str
    domain_source: MemoryDomainSource
    expires_at: datetime | None = None
    status: Literal["candidate", "active"] = "candidate"


@dataclass(frozen=True)
class MemoryRecord:
    memory_id: str
    profile_id: str
    kind: MemoryKind
    norm_key: str
    value: str
    persistence: MemoryPersistence
    status: MemoryStatus
    confidence: float
    domain: str
    domain_source: MemoryDomainSource
    evidence_count: int
    source_turn_id: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    expires_at: datetime | None
    created_by: MemoryCreator


@dataclass(frozen=True)
class MemoryExtractionJob:
    job_id: str
    profile_id: str
    turn_id: str
    status: JobStatus
    attempts: int
    prompt_version: str | None
    created_at: datetime


@dataclass(frozen=True)
class MemoryDomainClassification:
    memory_id: str
    domain: str


@dataclass(frozen=True)
class ExtractionResult:
    candidates: tuple[MemoryCandidate, ...]
    rejected_count: int = 0
    domain_classifications: tuple[MemoryDomainClassification, ...] = ()
