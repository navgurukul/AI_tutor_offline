"""tutor-api: the FastAPI application."""

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1


def create_app() -> FastAPI:
    app = FastAPI(title="AI Tutor API", version="1.0.0-draft")
    errors.install(app)
    app.include_router(v1.router)
    return app
