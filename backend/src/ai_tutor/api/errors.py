# backend\src\ai_tutor\api\errors.py
"""Error responses as application/problem+json (03 §5).

The only place error responses are built: tutor errors from the components, validation
failures from FastAPI, any other exception (a bug), and the `error` event of an answer stream.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ai_tutor.api.middleware.request_id import HEADER
from ai_tutor.api.schemas.common import Problem
from ai_tutor.common import logs
from ai_tutor.common.errors import TutorError
from ai_tutor.speech.tts import SpeechUnavailable

PROBLEM_JSON = "application/problem+json"
_STATUS = {
    "BOOK_READ_ONLY": 403,
    "BOOK_NOT_FOUND": 404,
    "JOB_NOT_FOUND": 404,
    "BOOK_DUPLICATE": 409,
    "BOOK_INGESTING": 409,
    "JOB_FINISHED": 409,
    "BOOK_TOO_LARGE": 413,
    "FILE_TOO_LARGE": 413,
    "BOOK_FORMAT_UNSUPPORTED": 415,
    "UNSUPPORTED_FORMAT": 415,
    "VALIDATION_FAILED": 422,
    "BOOK_UNREADABLE": 422,
    "BOOK_TOO_LONG": 422,
    "INVALID_INPUT_FILE": 422,
    "DOCUMENT_UNREADABLE": 422,
    "PASSWORD_PROTECTED": 422,
    "SCANNED_DOCUMENT": 422,
}


def internal_error() -> TutorError:
    """What a student sees for a bug. The details go to the log, never to the response."""
    return TutorError(
        "INTERNAL",
        "Something went wrong on the tutor's side.",
        hint="Please ask again.",
        status=500,
        title="Something went wrong",
    )


def problem(error: TutorError) -> Problem:
    return Problem(
        type=f"urn:ai-tutor:error:{error.code.lower().replace('_', '-')}",
        title=error.title,
        status=_STATUS.get(error.code, error.status),
        code=error.code,
        detail=error.detail,
        hint=error.hint,
        request_id=logs.request_id.get(),
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(SpeechUnavailable)
    async def speech_unavailable(request: Request, exc: SpeechUnavailable) -> JSONResponse:
        # TTS is optional. Do not expose model paths/provider internals or affect tutor routes.
        error = TutorError(
            "TTS_UNAVAILABLE",
            "Speech synthesis is unavailable; the text response is still available.",
            hint="Continue with the text response.",
            status=503,
            title="Speech is unavailable",
        )
        return _problem_response(error)

    @app.exception_handler(TutorError)
    async def tutor_error(request: Request, exc: TutorError) -> JSONResponse:
        # 501 is an endpoint not built yet, which is expected, not a failure to log.
        if _STATUS.get(exc.code, exc.status) >= 500 and exc.code != "NOT_IMPLEMENTED":
            logging.getLogger(__name__).error(
                "%s: %s",
                exc.code,
                exc.detail,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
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
        status_code=_STATUS.get(error.code, error.status),
        media_type=PROBLEM_JSON,
        content=problem(error).model_dump(),
    )


def _field(loc: tuple[str | int, ...]) -> str:
    """("body", "profile", "grade") → "profile.grade". The first part only says where it was sent."""
    return ".".join(str(part) for part in loc[1:]) or str(loc[0])
