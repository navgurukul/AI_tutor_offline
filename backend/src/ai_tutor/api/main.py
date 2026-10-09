"""tutor-api: the FastAPI application."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1
from ai_tutor.api.settings import ApiSettings
from ai_tutor.composition.build import build_speech_service


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = ApiSettings.from_env()
        speech_service = build_speech_service()
        app.state.speech_service = speech_service
        try:
            yield
        finally:
            await speech_service.aclose()

    app = FastAPI(title="AI Tutor API", version="1.0.0-draft", lifespan=lifespan)
    errors.install(app)
    app.include_router(v1.router)
    return app
