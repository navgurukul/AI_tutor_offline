"""Errors that cross components, each carrying the stable code the API sends (03 §5).

Components and providers raise only these. `ai_tutor.api.errors` turns them into
application/problem+json, and nothing else builds an error response. `detail` and `hint` are
written for a student, because the UI shows them as they are.
"""


class TutorError(Exception):
    code = "INTERNAL"
    status = 500
    title = "Something went wrong"

    def __init__(self, detail: str, hint: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.hint = hint


class SessionNotFound(TutorError):
    code = "SESSION_NOT_FOUND"
    status = 404
    title = "Session not found"


class TurnInProgress(TutorError):
    code = "TURN_IN_PROGRESS"
    status = 409
    title = "A question is already being answered"


class ModelUnavailable(TutorError):
    code = "LLM_UNAVAILABLE"
    status = 503
    title = "The AI model is not available"


class ModelTimeout(TutorError):
    code = "LLM_TIMEOUT"
    status = 504
    title = "The AI model stopped responding"
