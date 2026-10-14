"""Library and ingestion-job contracts matching the existing v1 API draft."""

from dataclasses import asdict
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ai_tutor.api.schemas.common import BookId, Grade, HexId
from ai_tutor.ingestion.jobs import IngestionJob, JobStatus


class BookWarning(BaseModel):
    code: str = "INGEST_WARNING"
    detail: str


class Book(BaseModel):
    book_id: BookId
    title: str
    grade: Grade
    subject: str | None = None
    part: int | None = None
    edition: str | None = None
    library: Literal["student", "curated"] = "student"
    status: Literal["ingesting", "active", "failed"]
    pages: int
    chunk_count: int
    warnings: list[BookWarning]
    created_at: datetime


class BookList(BaseModel):
    books: list[Book]


class JobError(BaseModel):
    code: str
    detail: str
    hint: str | None = None


class Job(BaseModel):
    job_id: HexId
    book_id: BookId | None = None
    filename: str
    title: str
    grade: Grade
    subject: str | None = None
    status: JobStatus
    stage_detail: str
    progress: float = Field(ge=0, le=1)
    pages: int | None = None
    chunks_total: int | None = None
    chunks_done: int = 0
    paused: bool = False
    warnings: list[BookWarning]
    error: JobError | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_job(cls, job: IngestionJob) -> "Job":
        fields = asdict(job)
        fields["warnings"] = [BookWarning(detail=warning) for warning in job.warnings]
        return cls.model_validate(fields)


class JobAccepted(BaseModel):
    job: Job


class JobList(BaseModel):
    jobs: list[Job]
