# backend\src\ai_tutor\api\main.py
"""tutor-api: the FastAPI application."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1
from ai_tutor.composition.rag import build_rag
from ai_tutor.rag.config import RagSettings


def create_app(rag_settings: RagSettings | None = None) -> FastAPI:
    settings = rag_settings or RagSettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        components = await asyncio.to_thread(build_rag, settings)
        app.state.rag = components
        try:
            await components.ingestion.start()
            yield
        finally:
            try:
                await components.ingestion.close()
            finally:
                await asyncio.to_thread(components.jobs.close)
                await asyncio.to_thread(components.knowledge_base.close)
                del app.state.rag

    app = FastAPI(title="AI Tutor API", version="1.0.0-draft", lifespan=lifespan)
    app.state.rag_settings = settings
    errors.install(app)
    app.include_router(v1.router)
    return app
