from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_tutor.common.errors import TutorError
from ai_tutor.ingestion.jobs import IngestionJob
from ai_tutor.storage.providers.sqlite.jobs import SqliteJobRepository


def job(job_id: str) -> IngestionJob:
    return IngestionJob(
        job_id, "s-" + "a" * 12, "book.pdf", "Science", 10, "science",
        datetime.now(UTC).isoformat(),
    )


def test_durable_jobs_recovery_and_payload_cleanup(tmp_path: Path):
    path = tmp_path / "jobs.db"
    repo = SqliteJobRepository(path)
    queued = job("1" * 32)
    interrupted = job("2" * 32)
    interrupted.status = "embedding"
    repo.add(queued, b"queued PDF", "hash1")
    repo.add(interrupted, b"interrupted PDF", "hash2")
    repo.close()
    reopened = SqliteJobRepository(path)
    try:
        assert [j.job_id for j in reopened.recover()] == [queued.job_id]
        assert reopened.payload(queued.job_id) == b"queued PDF"
        failed = reopened.get(interrupted.job_id)
        assert failed.status == "failed"
        assert failed.error.code == "INGEST_INTERRUPTED"
        with pytest.raises(TutorError, match="missing"):
            reopened.payload(interrupted.job_id)
        with pytest.raises(TutorError, match="already indexed"):
            reopened.add(job("3" * 32), b"duplicate", "hash1")
        reopened.add(job("4" * 32), b"retry", "hash2")
    finally:
        reopened.close()


def test_pending_upload_limit(tmp_path: Path):
    repo = SqliteJobRepository(tmp_path / "jobs.db")
    try:
        for index in range(8):
            repo.add(job(f"{index:032x}"), b"PDF", f"hash{index}")
        with pytest.raises(TutorError, match="Eight uploads"):
            repo.add(job("9" * 32), b"PDF", "extra")
    finally:
        repo.close()
