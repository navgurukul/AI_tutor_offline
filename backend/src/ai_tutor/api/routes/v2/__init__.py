"""Version 2 of the API, mounted at /api/v2: profiles, their chats (sessions) and turns, and
the app's update status.

Everything a student owns lives under /profiles/{profile_id}, so an id from another profile is
simply not found.
"""

from fastapi import APIRouter

from ai_tutor.api.routes.v2 import online, profiles, sessions, turns, updates

router = APIRouter(prefix="/api/v2")
router.include_router(online.router)
router.include_router(profiles.router)
router.include_router(sessions.router)
router.include_router(turns.router)
router.include_router(updates.router)
