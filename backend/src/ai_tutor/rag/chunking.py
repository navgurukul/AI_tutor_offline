"""Bounded, page-aware chunks from the ingestion package's JSON output."""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from ai_tutor.common.errors import UnreadableDocument


class Region(BaseModel):
    kind: str
    text: str | None = None
    heading_level: int | None = None
    order: int = 0


class Page(BaseModel):
    page_number: int = Field(ge=1)
    regions: list[Region]


class ParsedDocument(BaseModel):
    page_count: int = Field(ge=0)
    pages: list[Page]
    warnings: list[str] = Field(default_factory=list)


@dataclass
class Passage:
    ordinal: int
    chapter: str
    heading: str
    kind: str
    page_start: int
    page_end: int
    text: str


def chunk_document(document: dict[str, Any], target: int = 700, overlap: int = 105) -> list[Passage]:
    doc = ParsedDocument.model_validate(document)
    chunks: list[Passage] = []
    chapter = heading = ""
    buffer = ""
    start = end = 1

    def flush() -> None:
        nonlocal buffer
        if buffer.strip():
            chunks.append(Passage(len(chunks), chapter, heading, "prose", start, end, buffer.strip()))
        buffer = ""

    for page in doc.pages:
        for region in sorted(page.regions, key=lambda item: item.order):
            text = (region.text or "").strip()
            if not text or region.kind in {"header", "footer", "page_number"}:
                continue
            if region.kind == "heading":
                flush()
                heading = text
                if region.heading_level == 1:
                    chapter = text
            if region.kind == "table":
                flush()
                chunks.append(Passage(
                    len(chunks), chapter, heading, "table", page.page_number, page.page_number, text,
                ))
                continue
            # Do not overlap across pages or headings; citations must describe all retained text.
            if buffer and end != page.page_number:
                flush()
            start = end = page.page_number
            buffer += ("\n\n" if buffer else "") + text
            while len(buffer) > target:
                boundary = buffer.rfind(" ", 0, target + 1)
                if boundary < target // 2:
                    boundary = target
                piece = buffer[:boundary].strip()
                chunks.append(Passage(len(chunks), chapter, heading, "prose", start, end, piece))
                tail = piece[-overlap:]
                # Keep whole words in the overlap whenever a word boundary is available.
                space = tail.find(" ")
                if space >= 0:
                    tail = tail[space + 1:]
                buffer = tail + " " + buffer[boundary:].lstrip()
    flush()
    if not chunks:
        raise UnreadableDocument("BOOK_UNREADABLE", "No readable text was extracted from this book.")
    return chunks
