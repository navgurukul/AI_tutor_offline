"""Version 1 of the API, mounted at /api/v1 (03 §1). Chats moved to /api/v2."""

from fastapi import APIRouter

from ai_tutor.api.routes.v1 import library, rag, speech, system

router = APIRouter(prefix="/api/v1")
router.include_router(speech.router)
router.include_router(library.router)
router.include_router(rag.router)
router.include_router(system.router)
