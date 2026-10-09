"""Document parsing port; engine objects stay inside ingestion providers."""

from typing import Any, Protocol


class DocumentParser(Protocol):
    def parse(self, data: bytes, filename: str, languages: list[str]) -> dict[str, Any]: ...