"""Which app and models this is (03 §2). The UI shows the version, so a tester can say which
build they used."""

from fastapi import APIRouter, Request

from ai_tutor.api.schemas.system import SystemInfo, SystemModels
from ai_tutor.api.telemetry.run import is_packaged

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info", operation_id="getSystemInfo", response_model_exclude_none=True)
async def get_system_info(request: Request) -> SystemInfo:
    state = request.app.state
    services = getattr(state, "services", None)
    rag = getattr(state, "rag", None)
    speech = getattr(state, "speech_service", None)
    embedding = getattr(rag.knowledge_base, "embedding", None) if rag is not None else None
    return SystemInfo(
        app_version=state.app_version,
        packaged=is_packaged(),
        models=SystemModels(
            llm=services.chat_model.id if services is not None else None,
            embedder=getattr(embedding, "model_id", None),
            stt=speech.model_id if speech is not None else None,
        ),
    )
