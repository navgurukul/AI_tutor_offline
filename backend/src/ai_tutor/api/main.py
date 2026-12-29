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

from ai_tutor import sync  # telemetry-hook
from ai_tutor.api import errors
from ai_tutor.api.middleware.request_id import RequestId
from ai_tutor.api.routes import health, internal, v1, v2
from ai_tutor.api.routes.v2.online import restore_online_switch
from ai_tutor.api.settings import ApiSettings
from ai_tutor.api.telemetry import FileTurnLog, LoggingSettings, RunIdentity, configure_logging
from ai_tutor.api.telemetry.run import app_version, is_packaged
from ai_tutor.api.web import mount_ui
from ai_tutor.common import machine
from ai_tutor.common.errors import TutorError
from ai_tutor.common.logs import log_event
from ai_tutor.common.path_redaction import redact_path
from ai_tutor.common.profile import Profile, load_profile
from ai_tutor.common.providers import read_settings
from ai_tutor.composition import Services, build
from ai_tutor.composition.build import build_speech_service, tutor_db_path
from ai_tutor.composition.rag import RagComponents
from ai_tutor.composition.speech import create_tts_service
from ai_tutor.rag.config import RagSettings
from ai_tutor.speech.tts import TtsService
from ai_tutor.telemetry import api as telemetry_api
from ai_tutor.telemetry import lifecycle
from ai_tutor.telemetry.config import TelemetrySettings

logger = logging.getLogger(__name__)
DEFAULT_PROFILE = Path(__file__).resolve().parents[3] / "profiles" / "dev.toml"
DEFAULT_LOG_DIR = Path(__file__).resolve().parents[3] / "logs"


def create_app(
    profile: Profile | RagSettings | None = None,
    *,
    rag_settings: RagSettings | None = None,
    tts_service: TtsService | None = None,
) -> FastAPI:
    # Keep the legacy positional RagSettings form used by the library API tests.
    if isinstance(profile, RagSettings):
        if rag_settings is not None:
            raise ValueError("Pass RAG settings either positionally or by keyword, not both.")
        rag_settings, profile = profile, None
    profile = profile or load_profile(Path(os.environ.get("AITUTOR_PROFILE", DEFAULT_PROFILE)))
    rag_settings = rag_settings or RagSettings.from_env()
    logging_settings = read_settings(
        LoggingSettings, profile.section("logging", required=False), "logging"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log_dir = Path(os.environ.get("AITUTOR_LOG_DIR") or DEFAULT_LOG_DIR)
        run = RunIdentity.of(profile)
        logs = configure_logging(logging_settings, log_dir)
        telemetry = lifecycle.start(  # telemetry-hook
            profile, logging_settings, tutor_db_path(), log_dir, packaged=run.packaged
        )
        turn_log = FileTurnLog(logging_settings, log_dir, run)
        if telemetry is not None:  # telemetry-hook
            turn_log = telemetry.wrap(turn_log)
        sync_worker = sync.start(telemetry)  # telemetry-hook
        services: Services | None = None
        rag: RagComponents | None = None
        speech_service = None
        tts_runtime = tts_service
        warming: list[asyncio.Task[None]] = []
        try:
            _log_start(run, log_dir)
            app.state.run = run
            app.state.telemetry = telemetry  # telemetry-hook
            app.state.settings = ApiSettings.from_env()
            # The profile-driven tutor and library routes share the same local RAG instance.
            services = await build(profile, turn_log, rag_settings=rag_settings)
            restore_online_switch(services)
            app.state.services = services
            rag = services.rag
            if rag is not None:
                app.state.rag = rag
                await asyncio.to_thread(_log_library, rag, rag_settings.db_path)
                await rag.ingestion.start()
                warming.append(asyncio.create_task(_warm_embedding(rag)))
            try:
                speech_service = await asyncio.to_thread(build_speech_service)
            except Exception:
                # Speech assets are provisioned separately; their absence must not block chat/RAG.
                logger.exception("Offline speech recognition did not initialize")
            app.state.speech_service = speech_service
            if tts_runtime is None:
                try:
                    tts_runtime = await asyncio.to_thread(create_tts_service)
                except Exception as exc:  # noqa: BLE001
                    # TTS is optional and isolated from STT, chat, and RAG startup.
                    logger.warning(
                        "Offline text-to-speech did not initialize (%s): %s; "
                        "text responses remain available",
                        type(exc).__name__,
                        exc,
                    )
            app.state.tts_service = tts_runtime
            warming.append(asyncio.create_task(_warm(services)))
            yield
        finally:
            for task in warming:
                task.cancel()
            if warming:
                await asyncio.gather(*warming, return_exceptions=True)
            try:
                if speech_service is not None:
                    await speech_service.aclose()
            finally:
                try:
                    if services is not None:
                        await services.aclose()
                finally:
                    for state_name in (
                        "tts_service",
                        "speech_service",
                        "rag",
                        "services",
                        "settings",
                        "run",
                        "telemetry",
                    ):
                        if hasattr(app.state, state_name):
                            delattr(app.state, state_name)
                    turn_log.close()
                    if sync_worker is not None:  # telemetry-hook
                        sync_worker.stop()
                    if telemetry is not None:  # telemetry-hook
                        telemetry.stop()
                    logs.close()

    packaged = is_packaged()
    app = FastAPI(
        title="MITRA API",
        version="1.0.0-draft",
        lifespan=lifespan,
        # A packaged build serves no API browser (03 §1).
        docs_url=None if packaged else "/docs",
        redoc_url=None if packaged else "/redoc",
        openapi_url=None if packaged else "/openapi.json",
    )
    app.state.app_version = app_version(packaged)
    app.state.rag_settings = rag_settings
    # Preserve dependency injection for clients that exercise routes without entering lifespan.
    app.state.tts_service = tts_service
    errors.install(app)
    if TelemetrySettings.of(profile, packaged).enabled:  # telemetry-hook
        app.include_router(telemetry_api.router)
    app.include_router(health.router)
    app.include_router(internal.router)
    app.include_router(v1.router)
    app.include_router(v2.router)
    mount_ui(app)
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
        log_dir=redact_path(log_dir),
    )


def _log_library(rag: RagComponents, db_path: Path) -> None:
    """Which library this run searches, and what is in it. Without this line, an empty or
    misplaced library shows up only as retrievals that find nothing (15 §3.3)."""
    try:
        books = [book for book in rag.knowledge_base.list_books() if book["status"] == "active"]
    except Exception:
        logger.exception("The library at %s could not be listed", db_path)
        return
    by_grade_subject: dict[str, int] = {}
    for book in books:
        shelf = f"{book['grade']}/{book['subject']}"
        by_grade_subject[shelf] = by_grade_subject.get(shelf, 0) + book["chunk_count"]
    chunks = sum(by_grade_subject.values())
    log_event(
        logger,
        "library.opened",
        f"Library {redact_path(db_path)}: {len(books)} books, {chunks} passages"
        if books else f"Library {redact_path(db_path)} has no books: answers will not use any textbook",
        level=logging.INFO if books else logging.WARNING,
        db_path=redact_path(db_path),
        books=len(books),
        chunks=chunks,
        chunks_by_grade_subject=by_grade_subject,
    )


async def _warm_embedding(rag: RagComponents) -> None:
    """Load E5 off the event loop so the first retrieval is responsive."""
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
    """Load the configured chat model in the background."""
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
        warm_ms = round((time.perf_counter() - started) * 1000)
        log_event(
            logger,
            "model.warmed",
            f"{model} is loaded in {warm_ms} ms (profile {services.profile})",
            chat_model=model,
            warm_ms=warm_ms,
        )
