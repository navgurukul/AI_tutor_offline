"""Retrieval request and citation-ready passage response."""

from pydantic import BaseModel, ConfigDict, Field

from ai_tutor.api.schemas.common import BookId, Grade


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    grade: Grade
    subject: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    k: int = Field(default=4, ge=1, le=20)
    max_distance: float = Field(default=0.9, ge=0, le=2)


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: int
    book_id: BookId
    title: str
    grade: Grade
    subject: str
    chapter: str
    heading: str
    page_start: int
    page_end: int
    text: str
    distance: float


class RetrieveResponse(BaseModel):
    chunks: list[RetrievedChunk]
