"""tutor-api: the FastAPI application."""

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1
from ai_tutor.composition.speech import create_speech_service
from ai_tutor.speech import SpeechService, SpeechUnavailable


def create_app(*, speech_service: SpeechService | None = None) -> FastAPI:
    app = FastAPI(title="AI Tutor API", version="1.0.0-draft")
    errors.install(app)
    if speech_service is not None:
        app.state.speech_service = speech_service
    else:
        try:
            app.state.speech_service = create_speech_service()
        except (SpeechUnavailable, ValueError) as exc:
            # Keep text/conversation routes available when optional speech assets are absent.
            app.state.speech_service = None
            app.state.speech_error = (
                exc
                if isinstance(exc, SpeechUnavailable)
                else SpeechUnavailable("TTS configuration is invalid")
            )
    app.include_router(v1.router)
    return app
