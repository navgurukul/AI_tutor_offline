"""Asynchronous student-library ingestion and durable job polling/SSE."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Path as PathParameter, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

from ai_tutor.api import sse
from ai_tutor.api.dependencies import RagDependency, RagSettingsDependency
from ai_tutor.api.schemas.common import BOOK_ID_PATTERN, Grade, HexIdPath, LibraryName, Limit, Problem
from ai_tutor.api.schemas.library import Book, BookList, BookWarning, Job, JobAccepted, JobList
from ai_tutor.common.errors import TutorError
from ai_tutor.ingestion.jobs import TERMINAL

router = APIRouter(
    prefix="/library", tags=["library"],
    responses={
        status: {"content": {"application/problem+json": {"schema": Problem.model_json_schema()}}}
        for status in (403, 404, 409, 413, 415, 422, 503)
    },
)
BookIdPath = Annotated[str, PathParameter(pattern=BOOK_ID_PATTERN)]
SubjectForm = Annotated[
    str, Form(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$", examples=["science"])
]


def _book(row: dict[str, Any]) -> Book:
    return Book.model_validate({
        **row, "pages": row["page_count"],
        "warnings": [BookWarning(detail=warning) for warning in row["warnings"]],
    })


async def _books(rag: RagDependency) -> list[Book]:
    rows = await asyncio.to_thread(rag.knowledge_base.list_books)
    books = [_book(row) for row in rows]
    indexed = {book.book_id for book in books}
    for job in await asyncio.to_thread(rag.jobs.list, "active", 8):
        if job.book_id not in indexed:
            books.append(Book(
                book_id=job.book_id, title=job.title, grade=job.grade, subject=job.subject,
                status="ingesting", pages=job.pages or 0, chunk_count=job.chunks_done,
                warnings=[BookWarning(detail=warning) for warning in job.warnings],
                created_at=job.created_at,
            ))
    return sorted(books, key=lambda book: book.created_at, reverse=True)


@router.post("/books", status_code=202, operation_id="uploadBook")
async def upload_book(
    request: Request, response: Response, rag: RagDependency, settings: RagSettingsDependency,
    file: Annotated[UploadFile, File()],
    grade: Annotated[Grade, Form()], subject: SubjectForm,
    title: Annotated[str | None, Form(max_length=120)] = None,
) -> JobAccepted:
    try:
        if file.size is not None and file.size > settings.max_upload_bytes:
            raise TutorError("BOOK_TOO_LARGE", "PDF uploads may be at most 80 MB.")
        data = await file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            raise TutorError("BOOK_TOO_LARGE", "PDF uploads may be at most 80 MB.")
        if not data.startswith(b"%PDF-"):
            raise TutorError("BOOK_FORMAT_UNSUPPORTED", "Upload a PDF with a valid PDF header.")
        # The package selects its reader by extension, so give checked PDF bytes a PDF name.
        filename = Path((file.filename or "textbook.pdf").replace("\\", "/")).name
        filename = Path(filename).stem + ".pdf"
        display_title = title.strip() if title is not None else Path(filename).stem[:120]
        if not display_title:
            raise TutorError("VALIDATION_FAILED", "The book title must not be blank.")
        job = await rag.ingestion.submit(data, filename, display_title, grade, subject)
        response.headers["Location"] = request.url_for("get_job", job_id=job.job_id).path
        return JobAccepted(job=Job.from_job(job))
    finally:
        await file.close()


@router.get("/books", operation_id="listBooks")
async def list_books(
    rag: RagDependency, grade: Grade | None = None, subject: str | None = None,
    library: LibraryName | None = None,
) -> BookList:
    books = await _books(rag)
    return BookList(books=[
        book for book in books
        if (grade is None or book.grade == grade)
        and (subject is None or book.subject == subject)
        and (library is None or book.library == library)
    ])


@router.get("/books/{book_id}", operation_id="getBook")
async def get_book(book_id: BookIdPath, rag: RagDependency) -> Book:
    for book in await _books(rag):
        if book.book_id == book_id:
            return book
    raise TutorError("BOOK_NOT_FOUND", "No book has this id.")


@router.delete("/books/{book_id}", status_code=204, operation_id="deleteBook")
async def delete_book(book_id: BookIdPath, rag: RagDependency) -> None:
    if book_id.startswith("cbse-"):
        raise TutorError("BOOK_READ_ONLY", "Curated books cannot be deleted.")
    book = await get_book(book_id, rag)
    if book.status == "ingesting":
        raise TutorError("BOOK_INGESTING", "Cancel its ingestion job before deleting this book.")
    await asyncio.to_thread(rag.knowledge_base.delete_book, book_id)
    await asyncio.to_thread(rag.jobs.forget_book, book_id)


@router.get("/jobs", operation_id="listJobs")
async def list_jobs(
    rag: RagDependency, status: Literal["active", "finished", "all"] = "all", limit: Limit = 50,
) -> JobList:
    jobs = await asyncio.to_thread(rag.jobs.list, status, limit)
    return JobList(jobs=[Job.from_job(job) for job in jobs])


@router.get("/jobs/{job_id}", operation_id="getJob")
async def get_job(job_id: HexIdPath, rag: RagDependency) -> Job:
    return Job.from_job(await asyncio.to_thread(rag.jobs.get, job_id))


@router.post("/jobs/{job_id}/cancel", status_code=202, operation_id="cancelJob")
async def cancel_job(job_id: HexIdPath, rag: RagDependency) -> Job:
    return Job.from_job(await rag.ingestion.cancel(job_id))


@router.get(
    "/jobs/{job_id}/events", operation_id="streamJobEvents", response_model=None,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_job_events(job_id: HexIdPath, rag: RagDependency, request: Request) -> StreamingResponse:
    initial = await get_job(job_id, rag)

    async def events() -> AsyncIterator[bytes]:
        job = initial
        last = ""
        event_id = 0
        while not await request.is_disconnected():
            snapshot = job.model_dump_json()
            if snapshot != last:
                event_id += 1
                name = {"done": "job.completed", "failed": "job.failed", "cancelled": "job.cancelled"}.get(
                    job.status, "job.progress",
                )
                yield sse.event(event_id, name, job)
                last = snapshot
            if job.status in TERMINAL:
                return
            yield b": ping\n\n"
            await asyncio.sleep(0.5)
            job = await get_job(job_id, rag)

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
