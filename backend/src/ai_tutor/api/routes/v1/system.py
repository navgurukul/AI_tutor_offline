"""What this tutor-api runs: its version and the models it loaded."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from ai_tutor.api.schemas.system import SystemInfo, SystemModels
from ai_tutor.api.telemetry import RunIdentity
from ai_tutor.composition import Services
from ai_tutor.rag.config import RagSettings
from ai_tutor.speech import SpeechService, SpeechUnavailable, TtsService

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info", operation_id="getSystemInfo")
async def system_info(request: Request) -> SystemInfo:
    state = request.app.state
    run = cast(RunIdentity, state.run)
    services = cast(Services, state.services)
    rag_settings = cast(RagSettings, state.rag_settings)
    return SystemInfo(
        app_version=run.app_version,
        packaged=run.packaged,
        models=SystemModels(
            llm=services.chat_model.id,
            # Only a run that built its library embeds; the sample library does not.
            embedder=rag_settings.model_path.name if getattr(state, "rag", None) else None,
            stt=_stt_model(getattr(state, "speech_service", None)),
            tts_voice=await _tts_voice(getattr(state, "tts_service", None)),
        ),
    )


def _stt_model(service: SpeechService | None) -> str | None:
    if service is None or not service.health()[0]:
        return None
    return service.model_id


async def _tts_voice(service: TtsService | None) -> str | None:
    if service is None:
        return None
    try:
        voices = await run_in_threadpool(service.list_voices)
    except SpeechUnavailable:
        return None
    voice = next((voice for voice in voices if voice.default), voices[0] if voices else None)
    return voice.voice_id if voice else None
