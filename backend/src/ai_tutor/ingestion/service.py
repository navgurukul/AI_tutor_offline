"""Asynchronous ingestion queue around blocking parser and knowledge-base ports."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

from ai_tutor.common.errors import IngestionCancelled, TutorError
from ai_tutor.ingestion import DocumentParser
from ai_tutor.ingestion.jobs import TERMINAL, IngestionJob, JobFailure
from ai_tutor.rag import LibraryKnowledgeBase
from ai_tutor.storage import JobRepository
from ai_tutor.telemetry import hooks

logger = logging.getLogger(__name__)


class IngestionService:
    def __init__(self, parser: DocumentParser, kb: LibraryKnowledgeBase, jobs: JobRepository) -> None:
        self.parser = parser
        self.kb = kb
        self.jobs = jobs
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self._cancellations: dict[str, Event] = {}
        self._accepting = False

    async def start(self) -> None:
        for job in await asyncio.to_thread(self.jobs.recover):
            self._cancellations[job.job_id] = Event()
            self._queue.put_nowait(job.job_id)
        self._accepting = True
        self._worker = asyncio.create_task(self._run(), name="textbook-ingestion")

    async def close(self) -> None:
        self._accepting = False
        for cancellation in self._cancellations.values():
            cancellation.set()
        self._queue.put_nowait(None)
        if self._worker is not None:
            await self._worker
            self._worker = None

    async def submit(
        self, data: bytes, filename: str, title: str, grade: int, subject: str,
    ) -> IngestionJob:
        if not self._accepting or self._worker is None or self._worker.done():
            raise TutorError("INGEST_UNAVAILABLE", "The ingestion worker is not running.")
        sha = await asyncio.to_thread(lambda: hashlib.sha256(data).hexdigest())
        book_id = "s-" + sha[:12]
        books = await asyncio.to_thread(self.kb.list_books)
        if any(book["book_id"] == book_id for book in books):
            raise TutorError("BOOK_DUPLICATE", "This PDF is already indexed.")
        filename = Path(filename.replace("\\", "/")).name
        job = IngestionJob(
            uuid4().hex, book_id, filename, title, grade, subject,
            datetime.now(UTC).isoformat(),
        )
        await asyncio.to_thread(self.jobs.add, job, data, sha)
        self._cancellations[job.job_id] = Event()
        self._queue.put_nowait(job.job_id)
        return job

    async def cancel(self, job_id: str) -> IngestionJob:
        job = await asyncio.to_thread(self.jobs.get, job_id)
        if job.status in TERMINAL:
            raise TutorError("JOB_FINISHED", "This job has already finished.")
        cancellation = self._cancellations.get(job_id)
        if cancellation is None:
            raise TutorError("INGEST_UNAVAILABLE", "This job has no active ingestion worker.")
        cancellation.set()
        return job

    async def _run(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                if job_id is None:
                    return
                await asyncio.to_thread(self._process, job_id)
            except Exception:
                logger.exception("Ingestion worker stopped unexpectedly")
                raise
            finally:
                self._queue.task_done()
                if job_id is not None:
                    self._cancellations.pop(job_id, None)

    def _process(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        cancelled = self._cancellations[job_id]

        def check_cancelled() -> None:
            if cancelled.is_set():
                raise IngestionCancelled()

        def update(detail: str, progress: float) -> None:
            job.stage_detail = detail
            job.progress = progress
            self.jobs.save(job)

        def embedding_progress(done: int, total: int) -> None:
            job.chunks_total, job.chunks_done = total, done
            job.status = "indexing" if done == total else "embedding"
            update(f"Embedding {done} of {total} passages", 0.2 + 0.75 * done / total)

        try:
            check_cancelled()
            job.started_at = datetime.now(UTC).isoformat()
            job.status = "validating"
            update("Validating uploaded PDF", 0.05)
            data = self.jobs.payload(job_id)
            if not data.startswith(b"%PDF-"):
                raise TutorError("BOOK_FORMAT_UNSUPPORTED", "Upload a PDF with a valid PDF header.")
            check_cancelled()
            job.status = "extracting"
            update("Extracting and assessing textbook content", 0.1)
            document = self.parser.parse(data, job.filename, ["hi", "en"])
            check_cancelled()
            job.pages = document["page_count"]
            job.warnings = document.get("warnings", [])
            job.status = "embedding"
            update("Embedding textbook passages", 0.2)
            book = self.kb.ingest_document(
                document, job.book_id, job.title, job.grade, job.subject,
                cancelled=cancelled.is_set, progress=embedding_progress,
            )
            job.status = "done"
            job.progress = 1.0
            job.pages, job.chunks_total, job.chunks_done = book.page_count, book.chunk_count, book.chunk_count
            job.warnings = book.warnings
            job.stage_detail = "Book is searchable"
        except IngestionCancelled:
            job.status = "cancelled"
            job.stage_detail = "Ingestion cancelled; no partial book was indexed"
        except TutorError as exc:
            logger.warning("Ingestion job %s failed: %s", job_id, exc, exc_info=True)
            job.status = "failed"
            job.stage_detail = "Ingestion failed"
            job.error = JobFailure(exc.code, exc.detail)
        except Exception:
            # Worker boundary: record unexpected failures, never turn them into successful jobs.
            logger.exception("Unexpected ingestion failure for job %s", job_id)
            job.status = "failed"
            job.stage_detail = "Ingestion failed"
            job.error = JobFailure(
                "INGEST_FAILED", "An unexpected ingestion failure occurred.",
                "See the backend log for details.",
            )
        job.finished_at = datetime.now(UTC).isoformat()
        self.jobs.save(job)
        hooks.ingestion_finished(job)  # telemetry-hook
