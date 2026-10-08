"""Error responses as application/problem+json (03 §5).

The only place error responses are built: tutor errors from the components, validation
failures from FastAPI, any other exception (a bug), and the `error` event of an answer stream.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ai_tutor.api.middleware.request_id import HEADER
from ai_tutor.api.schemas.common import Problem
from ai_tutor.common import logs
from ai_tutor.common.errors import TutorError

PROBLEM_JSON = "application/problem+json"


def internal_error() -> TutorError:
    """What a student sees for a bug. The details go to the log, never to the response."""
    return TutorError("Something went wrong on the tutor's side.", "Please ask again.")


def problem(error: TutorError) -> Problem:
    return Problem(
        type=f"urn:ai-tutor:error:{error.code.lower().replace('_', '-')}",
        title=error.title,
        status=error.status,
        code=error.code,
        detail=error.detail,
        hint=error.hint,
        request_id=logs.request_id.get(),
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(TutorError)
    async def tutor_error(request: Request, exc: TutorError) -> JSONResponse:
        return _problem_response(exc)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Starlette raises the exception again after this response, so the server logs it.
        # This response is sent outside the request id middleware, so it adds the header itself.
        response = _problem_response(internal_error())
        if rid := logs.request_id.get():
            response.headers[HEADER] = rid
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_failed(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            media_type=PROBLEM_JSON,
            content={
                "type": "urn:ai-tutor:error:validation-failed",
                "title": "Request is not valid",
                "status": 422,
                "code": "VALIDATION_FAILED",
                "detail": "A field is missing or out of range.",
                **({"request_id": rid} if (rid := logs.request_id.get()) else {}),
                "errors": [
                    {"field": _field(error["loc"]), "message": error["msg"]}
                    for error in exc.errors()
                ],
            },
        )


def _problem_response(error: TutorError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        media_type=PROBLEM_JSON,
        content=problem(error).model_dump(),
    )


def _field(loc: tuple[str | int, ...]) -> str:
    """("body", "profile", "grade") → "profile.grade". The first part only says where it was sent."""
    return ".".join(str(part) for part in loc[1:]) or str(loc[0])
