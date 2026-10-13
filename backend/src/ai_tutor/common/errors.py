"""Component failures carrying stable codes for the API's problem responses."""


class TutorError(Exception):
    code = "INTERNAL"
    status = 503
    title = "Something went wrong"

    def __init__(
        self, code: str, detail: str, *, hint: str | None = None,
        status: int = 503, title: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.hint = hint
        self.status = status
        self.title = title or code.replace("_", " ").capitalize()


class _ConversationError(TutorError):
    def __init__(self, detail: str, hint: str | None = None) -> None:
        super().__init__(
            self.code, detail, hint=hint, status=self.status, title=self.title,
        )


class SessionNotFound(_ConversationError):
    code = "SESSION_NOT_FOUND"
    status = 404
    title = "Session not found"


class ProfileNotFound(_ConversationError):
    code = "PROFILE_NOT_FOUND"
    status = 404
    title = "Profile not found"


class TurnNotFound(_ConversationError):
    code = "TURN_NOT_FOUND"
    status = 404
    title = "Turn not found"


class TurnInProgress(_ConversationError):
    code = "TURN_IN_PROGRESS"
    status = 409
    title = "A question is already being answered"


class ModelUnavailable(_ConversationError):
    code = "LLM_UNAVAILABLE"
    status = 503
    title = "The AI model is not available"


class ModelTimeout(_ConversationError):
    code = "LLM_TIMEOUT"
    status = 504
    title = "The AI model stopped responding"


class EmbeddingModelUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("EMBEDDING_MODEL_UNAVAILABLE", detail)


class IndexUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("INDEX_UNAVAILABLE", detail)


class NotImplementedYet(TutorError):
    """An endpoint whose contract is fixed but whose backend work isn't done yet."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            "NOT_IMPLEMENTED",
            detail,
            hint="This needs to be implemented in the backend.",
            status=501,
            title="Not implemented yet",
        )


class StorageUnavailable(TutorError):
    """The state database (profiles, chats and turns) can't be opened or read."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            "STORAGE_UNAVAILABLE",
            detail,
            hint="Restart the AI Tutor app. Your chats are kept.",
            title="The tutor's history is unavailable",
        )


class UnreadableDocument(TutorError):
    """Input/extraction failure; the API owns its HTTP status mapping."""


class IngestionCancelled(Exception):
    """Cooperative cancellation, checked between extraction and embedding batches."""
