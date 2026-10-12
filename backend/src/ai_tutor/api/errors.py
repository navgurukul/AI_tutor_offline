"""Error responses as application/problem+json (03 §5).

Only validation failures so far: the stubbed routes never fail on their own.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ai_tutor.speech import SpeechUnavailable

PROBLEM_JSON = "application/problem+json"


def install(app: FastAPI) -> None:
    @app.exception_handler(SpeechUnavailable)
    async def speech_unavailable(request: Request, exc: SpeechUnavailable) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            media_type=PROBLEM_JSON,
            headers={"Retry-After": "5"},
            content={
                "type": "urn:ai-tutor:error:tts-unavailable",
                "title": "Speech is unavailable",
                "status": 503,
                "code": "TTS_UNAVAILABLE",
                "detail": "Text-to-speech is unavailable. The text response is still available.",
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
