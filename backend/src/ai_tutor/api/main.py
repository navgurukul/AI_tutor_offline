"""tutor-api: the FastAPI application."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1
from ai_tutor.api.settings import ApiSettings
from ai_tutor.composition.build import build_speech_service
from ai_tutor.composition.rag import build_rag
from ai_tutor.rag.config import RagSettings


def create_app(rag_settings: RagSettings | None = None) -> FastAPI:
    settings = rag_settings or RagSettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.settings = ApiSettings.from_env()
        speech_service = build_speech_service()
        app.state.speech_service = speech_service
        components = await asyncio.to_thread(build_rag, settings)
        app.state.rag = components
        try:
            await components.ingestion.start()
            yield
        finally:
            try:
                await components.ingestion.close()
            finally:
                try:
                    await asyncio.to_thread(components.jobs.close)
                finally:
                    try:
                        await asyncio.to_thread(components.knowledge_base.close)
                    finally:
                        try:
                            await speech_service.aclose()
                        finally:
                            del app.state.rag
                            del app.state.speech_service

    app = FastAPI(title="AI Tutor API", version="1.0.0-draft", lifespan=lifespan)
    app.state.rag_settings = settings
    errors.install(app)
    app.include_router(v1.router)
    return app
