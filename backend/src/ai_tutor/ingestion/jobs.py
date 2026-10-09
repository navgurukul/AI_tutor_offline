"""Engine-independent ingestion job state."""

from dataclasses import dataclass, field
from typing import Literal

JobStatus = Literal[
    "queued", "validating", "extracting", "embedding", "indexing", "done", "failed", "cancelled",
]
TERMINAL = {"done", "failed", "cancelled"}


@dataclass
class JobFailure:
    code: str
    detail: str
    hint: str | None = None


@dataclass
class IngestionJob:
    job_id: str
    book_id: str
    filename: str
    title: str
    grade: int
    subject: str
    created_at: str
    status: JobStatus = "queued"
    stage_detail: str = "Waiting for ingestion"
    progress: float = 0.0
    pages: int | None = None
    chunks_total: int | None = None
    chunks_done: int = 0
    paused: bool = False
    warnings: list[str] = field(default_factory=list)
    error: JobFailure | None = None
    started_at: str | None = None
    finished_at: str | None = None
