"""tutor-api: the FastAPI application."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.routes import v1
from ai_tutor.common.errors import TutorError
from ai_tutor.common.profile import Profile, load_profile
from ai_tutor.composition import Services, build

logger = logging.getLogger(__name__)

# backend/profiles/dev.toml. The launcher always names one with AITUTOR_PROFILE (02 §8).
DEFAULT_PROFILE = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"


def create_app(profile: Profile | None = None) -> FastAPI:
    profile = profile or load_profile(Path(os.environ.get("AITUTOR_PROFILE", DEFAULT_PROFILE)))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = await build(profile)
        app.state.services = services
        warming = asyncio.create_task(_warm(services))
        try:
            yield
        finally:
            warming.cancel()
            await asyncio.wait([warming])  # it stops before the client it uses is closed
            await services.aclose()

    app = FastAPI(title="AI Tutor API", version="1.0.0-draft", lifespan=lifespan)
    errors.install(app)
    app.include_router(v1.router)
    return app


async def _warm(services: Services) -> None:
    """Loads the model in the background, so the first question does not wait for it (02 §7)."""
    try:
        await services.chat_model.warm()
    except TutorError as error:
        logger.warning("%s did not load: %s", services.chat_model.id, error.detail)
    except Exception:
        logger.exception("%s did not load", services.chat_model.id)
    else:
        logger.info("%s is loaded (profile %s)", services.chat_model.id, services.profile)
