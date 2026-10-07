# backend\src\ai_tutor\api\errors.py
"""Error responses as application/problem+json (03 §5).

Component failures and request validation use the same problem envelope.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ai_tutor.common.errors import TutorError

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


def install(app: FastAPI) -> None:
    @app.exception_handler(TutorError)
    async def component_failed(request: Request, exc: TutorError) -> JSONResponse:
        status = _STATUS.get(exc.code, 503)
        if status >= 500:
            logging.getLogger(__name__).error("%s: %s", exc.code, exc.detail, exc_info=True)
        return JSONResponse(
            status_code=status, media_type=PROBLEM_JSON,
            content={
                "type": f"urn:ai-tutor:error:{exc.code.lower().replace('_', '-')}",
                "title": exc.code.replace("_", " ").capitalize(),
                "status": status, "code": exc.code, "detail": exc.detail,
            },
        )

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
                "errors": [
                    {"field": _field(error["loc"]), "message": error["msg"]}
                    for error in exc.errors()
                ],
            },
        )


def _field(loc: tuple[str | int, ...]) -> str:
    """("body", "profile", "grade") → "profile.grade". The first part only says where it was sent."""
    return ".".join(str(part) for part in loc[1:]) or str(loc[0])
