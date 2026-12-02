"""Component failures carrying stable codes for the API's problem responses."""


class TutorError(Exception):
    code = "INTERNAL"
    status = 503
    title = "Something went wrong"
    # When asking again can help: None for no idea, 0 for at once (the failure was this
    # request's own), or seconds, as a server's Retry-After says. The hybrid model waits this
    # long before trying its online model again.
    retry_after_s: float | None = None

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


class ProfileNotFound(_ConversationError):
    code = "PROFILE_NOT_FOUND"
    status = 404
    title = "Profile not found"


class ProfileNameTaken(_ConversationError):
    code = "PROFILE_NAME_TAKEN"
    status = 409
    title = "A profile with this name already exists"


class StorageUnavailable(_ConversationError):
    code = "STORAGE_UNAVAILABLE"
    status = 503
    title = "The tutor's storage is not available"


class SessionNotFound(_ConversationError):
    code = "SESSION_NOT_FOUND"
    status = 404
    title = "Session not found"


class TurnNotFound(_ConversationError):
    code = "TURN_NOT_FOUND"
    status = 404
    title = "Turn not found"


class AttemptNotFound(_ConversationError):
    code = "ATTEMPT_NOT_FOUND"
    status = 404
    title = "Practice answer not found"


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


class ContentRefused(_ConversationError):
    """The model's own safety review refused the question or its answer (DeepSeek's
    content_filter). Final: the question is never asked again of another model, and the turn
    ends with a safe reply in place of the answer, not with this error."""

    code = "CONTENT_REFUSED"
    status = 422
    title = "The AI model refused to answer"


class EmbeddingModelUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("EMBEDDING_MODEL_UNAVAILABLE", detail)


class IndexUnavailable(TutorError):
    def __init__(self, detail: str) -> None:
        super().__init__("INDEX_UNAVAILABLE", detail)


class UnreadableDocument(TutorError):
    """Input/extraction failure; the API owns its HTTP status mapping."""


class IngestionCancelled(Exception):
    """Cooperative cancellation, checked between extraction and embedding batches."""
