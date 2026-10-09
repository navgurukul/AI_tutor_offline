"""Adapter for the bundled textbook-ingest 1.0.0 public API."""

from typing import Any

import pymupdf
from textbook_ingest import IngestionError, assess_fidelity, document_to_dict, ingest_bytes

from ai_tutor.common.errors import UnreadableDocument


class TextbookIngestParser:
    def __init__(self, max_pages: int = 600) -> None:
        self.max_pages = max_pages

    def parse(self, data: bytes, filename: str, languages: list[str]) -> dict[str, Any]:
        # Bound work before the package runs its per-page extraction/repair pipeline.
        try:
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if pdf.page_count > self.max_pages:
                    raise UnreadableDocument(
                        "BOOK_TOO_LONG", f"Books may contain at most {self.max_pages} pages.",
                    )
        except (pymupdf.FileDataError, RuntimeError) as exc:
            raise UnreadableDocument("BOOK_UNREADABLE", f"Cannot open this PDF: {exc}") from exc
        try:
            document = ingest_bytes(
                data, filename, languages=languages,
                config={
                    "features": {"latex_ocr": False},
                    "reader": {"max_file_size_mb": 80},
                    "recovery": {"mapping_store_dir": None},
                },
            )
            if document.page_count > self.max_pages:
                raise UnreadableDocument(
                    "BOOK_TOO_LONG", f"Books may contain at most {self.max_pages} pages.",
                )
            fidelity = assess_fidelity(document)
            if fidelity.status == "reject":
                reasons = "; ".join(reason["detail"] for reason in fidelity.reasons)
                raise UnreadableDocument("BOOK_UNREADABLE", reasons)
            result = document_to_dict(document)
            result["warnings"] = [
                *document.warnings,
                *(reason["detail"] for reason in fidelity.reasons),
            ]
            return result
        except IngestionError as exc:
            raise UnreadableDocument(exc.code.upper(), str(exc)) from exc