"""Retrieval request and citation-ready passage response."""

from pydantic import BaseModel, ConfigDict, Field

from ai_tutor.api.schemas.common import BookId, Grade, Subject


class RetrieveRequest(BaseModel):
    query: str = Field(
        min_length=1, max_length=4000, pattern=r"\S", examples=["What is inertia?"]
    )
    grade: Grade
    subject: Subject = None
    k: int | None = Field(
        default=None, ge=1, le=20,
        description="Passages to return; omitted means the server's tutor setting.",
    )
    max_distance: float | None = Field(
        default=None, ge=0, le=2,
        description=(
            "Cosine-distance cutoff (lower is more similar); omitted means the server's tutor "
            "setting, so results match what a v2 turn would receive. Pass 2 to disable it."
        ),
    )


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: int
    book_id: BookId
    title: str
    grade: Grade
    subject: str | None = None
    chapter: str
    heading: str
    page_start: int
    page_end: int
    text: str
    distance: float


class RetrieveResponse(BaseModel):
    chunks: list[RetrievedChunk]
