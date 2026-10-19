"""Durable job snapshots and queued upload bytes in the existing student database."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Literal

from ai_tutor.common.errors import IndexUnavailable, TutorError
from ai_tutor.ingestion.jobs import TERMINAL, IngestionJob, JobFailure


class SqliteJobRepository:
    def __init__(self, path: Path) -> None:
        self._lock = RLock()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS ingestion_jobs (
                    job_id TEXT PRIMARY KEY, book_id TEXT NOT NULL, sha256 TEXT,
                    status TEXT NOT NULL, snapshot TEXT NOT NULL, payload BLOB
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_ingestion_jobs_sha
                ON ingestion_jobs(sha256) WHERE status NOT IN ('failed', 'cancelled');
            """)
            self._flush_wal()
        except (sqlite3.Error, OSError) as exc:
            raise IndexUnavailable(f"Cannot initialize ingestion job storage: {exc}") from exc

    def _flush_wal(self) -> None:
        # This file is the student library too: leave no -wal file that a killed backend could
        # replay over a replaced user-library.db (see the sqlite_vec provider's _flush_wal).
        self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    @contextmanager
    def _access(self) -> Generator[sqlite3.Connection]:
        with self._lock:
            try:
                changes = self._conn.total_changes
                with self._conn:
                    yield self._conn
                if self._conn.total_changes != changes:
                    self._flush_wal()
            except sqlite3.Error as exc:
                raise IndexUnavailable(f"Ingestion job storage failed: {exc}") from exc

    @staticmethod
    def _decode(snapshot: str) -> IngestionJob:
        data = json.loads(snapshot)
        if data["error"] is not None:
            data["error"] = JobFailure(**data["error"])
        return IngestionJob(**data)

    def add(self, job: IngestionJob, data: bytes, sha256: str) -> None:
        with self._access() as conn:
            if conn.execute(
                "SELECT 1 FROM ingestion_jobs WHERE sha256 = ? AND status NOT IN ('failed', 'cancelled')",
                (sha256,),
            ).fetchone():
                raise TutorError("BOOK_DUPLICATE", "This PDF is already indexed or queued.")
            if conn.execute(
                "SELECT COUNT(*) FROM ingestion_jobs WHERE status NOT IN ('done', 'failed', 'cancelled')",
            ).fetchone()[0] >= 8:
                raise TutorError("INGEST_QUEUE_FULL", "Eight uploads are already queued; try again later.")
            conn.execute(
                "INSERT INTO ingestion_jobs VALUES (?, ?, ?, ?, ?, ?)",
                (job.job_id, job.book_id, sha256, job.status, json.dumps(asdict(job)), data),
            )

    def get(self, job_id: str) -> IngestionJob:
        with self._access() as conn:
            row = conn.execute(
                "SELECT snapshot FROM ingestion_jobs WHERE job_id = ?", (job_id,),
            ).fetchone()
        if row is None:
            raise TutorError("JOB_NOT_FOUND", "No ingestion job has this id.")
        return self._decode(row[0])

    def save(self, job: IngestionJob) -> None:
        with self._access() as conn:
            conn.execute("""
                UPDATE ingestion_jobs SET status = ?, snapshot = ?,
                payload = CASE WHEN ? THEN NULL ELSE payload END WHERE job_id = ?
            """, (job.status, json.dumps(asdict(job)), job.status in TERMINAL, job.job_id))

    def payload(self, job_id: str) -> bytes:
        with self._access() as conn:
            row = conn.execute(
                "SELECT payload FROM ingestion_jobs WHERE job_id = ?", (job_id,),
            ).fetchone()
        if row is None or row[0] is None:
            raise IndexUnavailable(f"Queued upload bytes are missing for job {job_id}.")
        return bytes(row[0])

    def list(
        self, status: Literal["active", "finished", "all"] = "all", limit: int = 50,
    ) -> list[IngestionJob]:
        clauses = {
            "all": "1",
            "active": "status NOT IN ('done', 'failed', 'cancelled')",
            "finished": "status IN ('done', 'failed', 'cancelled')",
        }
        with self._access() as conn:
            rows = conn.execute(
                f"SELECT snapshot FROM ingestion_jobs WHERE {clauses[status]} ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._decode(row[0]) for row in rows]

    def recover(self) -> list[IngestionJob]:
        active = self.list("active", 8)
        queued = []
        for job in reversed(active):
            if job.status == "queued":
                queued.append(job)
            else:
                job.status = "failed"
                job.stage_detail = "Ingestion was interrupted by backend shutdown"
                job.error = JobFailure("INGEST_INTERRUPTED", job.stage_detail, "Upload the PDF again.")
                job.finished_at = datetime.now(UTC).isoformat()
                self.save(job)
        return queued

    def forget_book(self, book_id: str) -> None:
        with self._access() as conn:
            conn.execute(
                "UPDATE ingestion_jobs SET sha256 = NULL WHERE book_id = ? AND status = 'done'",
                (book_id,),
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
