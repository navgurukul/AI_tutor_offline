"""Component failures translated to problem responses at the API boundary."""


class TutorError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class ModelUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("EMBEDDING_MODEL_UNAVAILABLE", detail)


class IndexUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("INDEX_UNAVAILABLE", detail)


class UnreadableDocument(TutorError):
    """Input/extraction failure; the API owns its HTTP status mapping."""


class IngestionCancelled(Exception):
    """Cooperative cancellation, checked between extraction and embedding batches."""
