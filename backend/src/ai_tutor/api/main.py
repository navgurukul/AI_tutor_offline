# backend\src\ai_tutor\api\main.py
"""tutor-api: the FastAPI application."""

import asyncio
import logging
import os
import platform
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from ai_tutor.api import errors
from ai_tutor.api.middleware.request_id import RequestId
from ai_tutor.api.routes import v1
from ai_tutor.api.telemetry import FileTurnLog, LoggingSettings, RunIdentity, configure_logging
from ai_tutor.common import machine
from ai_tutor.common.errors import TutorError
from ai_tutor.common.logs import log_event
from ai_tutor.common.profile import Profile, load_profile
from ai_tutor.common.providers import read_settings
from ai_tutor.composition import Services, build
from ai_tutor.composition.rag import RagComponents
from ai_tutor.rag.config import RagSettings

logger = logging.getLogger(__name__)

# backend/profiles/dev.toml. The launcher always names one with AITUTOR_PROFILE (02 §8).
DEFAULT_PROFILE = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
# backend/logs/, which git ignores. The launcher names the real one with AITUTOR_LOG_DIR.
DEFAULT_LOG_DIR = Path(__file__).resolve().parents[3] / "logs"


def create_app(
    profile: Profile | RagSettings | None = None, *, rag_settings: RagSettings | None = None,
) -> FastAPI:
    # The RAG branch accepted settings positionally before runtime profiles were added.
    if isinstance(profile, RagSettings):
        if rag_settings is not None:
            raise ValueError("Pass RAG settings either positionally or by keyword, not both.")
        rag_settings, profile = profile, None
    profile = profile or load_profile(Path(os.environ.get("AITUTOR_PROFILE", DEFAULT_PROFILE)))
    rag_settings = rag_settings or RagSettings.from_env()
    settings = read_settings(LoggingSettings, profile.section("logging", required=False), "logging")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log_dir = Path(os.environ.get("AITUTOR_LOG_DIR") or DEFAULT_LOG_DIR)
        run = RunIdentity.of(profile)
        logs = configure_logging(settings, log_dir)
        turn_log = FileTurnLog(settings, log_dir, run)
        try:
            _log_start(run, log_dir)
            services = await build(profile, turn_log, rag_settings=rag_settings)
            app.state.services = services
            warming: list[asyncio.Task[None]] = []
            try:
                if services.rag is not None:
                    app.state.rag = services.rag
                    await services.rag.ingestion.start()
                    warming.append(asyncio.create_task(_warm_embedding(services.rag)))
                warming.append(asyncio.create_task(_warm(services)))
                yield
            finally:
                for task in warming:
                    task.cancel()
                if warming:
                    await asyncio.wait(warming)
                try:
                    await services.aclose()
                finally:
                    del app.state.services
                    if services.rag is not None:
                        del app.state.rag
        finally:
            turn_log.close()
            logs.close()

    app = FastAPI(title="AI Tutor API", version="1.0.0-draft", lifespan=lifespan)
    app.state.rag_settings = rag_settings
    errors.install(app)
    app.include_router(v1.router)
    app.add_middleware(RequestId)
    return app


def _log_start(run: RunIdentity, log_dir: Path) -> None:
    """The facts a log needs to explain its own numbers later (15 §3.3)."""
    log_event(
        logger,
        "app.started",
        f"tutor-api {run.app_version} started (profile {run.profile})",
        app_version=run.app_version,
        profile=run.profile,
        profile_hash=run.profile_hash,
        packaged=run.packaged,
        run_label=run.run_label,
        python=platform.python_version(),
        os=platform.platform(),
        cpu=platform.processor() or platform.machine(),
        logical_cpus=os.cpu_count(),
        ram_total_mb=machine.ram_total_mb(),
        ram_free_mb=machine.free_ram_mb(),
        log_dir=str(log_dir),
    )


async def _warm_embedding(rag: RagComponents) -> None:
    """Loads E5 in the background. Without this, the first retrieval after startup, whether a
    turn or /rag/retrieve, waits about 3 s for it."""
    warm = getattr(getattr(rag.knowledge_base, "embedding", None), "warm", None)
    if warm is None:
        return
    try:
        await asyncio.to_thread(warm)
    except TutorError as error:
        log_event(
            logger,
            "embedding.warm_failed",
            f"The embedding model did not load: {error.detail}",
            level=logging.WARNING,
            code=error.code,
        )
    except Exception:
        logger.exception("The embedding model did not load")


async def _warm(services: Services) -> None:
    """Loads the model in the background, so the first question does not wait for it (02 §7)."""
    model = services.chat_model.id
    started = time.perf_counter()
    try:
        await services.chat_model.warm()
    except TutorError as error:
        log_event(
            logger,
            "model.warm_failed",
            f"{model} did not load: {error.detail}",
            level=logging.WARNING,
            chat_model=model,
            code=error.code,
        )
    except Exception:
        logger.exception("%s did not load", model)
    else:
        # Wall time: Ollama reports a load_duration of 0 for a load-only request (POC).
        warm_ms = round((time.perf_counter() - started) * 1000)
        log_event(
            logger,
            "model.warmed",
            f"{model} is loaded in {warm_ms} ms (profile {services.profile})",
            chat_model=model,
            warm_ms=warm_ms,
        )
