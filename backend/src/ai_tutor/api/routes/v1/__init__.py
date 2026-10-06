"""Version 1 of the API, mounted at /api/v1 (03 §1)."""

from fastapi import APIRouter

from ai_tutor.api.routes.v1 import sessions, speech, turns

router = APIRouter(prefix="/api/v1")
router.include_router(sessions.router)
router.include_router(turns.router)
router.include_router(speech.router)
