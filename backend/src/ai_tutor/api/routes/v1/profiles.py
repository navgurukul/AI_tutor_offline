"""Profiles: the students using this laptop, and the chats each one has had."""

from fastapi import APIRouter, Response

from ai_tutor.api.deps import Profiles, Sessions
from ai_tutor.api.routes.v1.sessions import session_list
from ai_tutor.api.schemas.common import HexIdPath, Limit
from ai_tutor.api.schemas.profiles import (
    Offset,
    ProfileCreate,
    StudentProfile,
    StudentProfileList,
)
from ai_tutor.api.schemas.sessions import SessionList
from ai_tutor.tutor import profiles as tutor

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("", operation_id="listProfiles")
async def list_profiles(profiles: Profiles, limit: Limit = 50, offset: Offset = 0) -> StudentProfileList:
    """Every profile on this laptop, oldest first, so a profile picker keeps its order."""
    found, has_more = profiles.list(limit, offset)
    return StudentProfileList(profiles=[_profile(p) for p in found], has_more=has_more)


@router.post(
    "",
    status_code=201,
    operation_id="createProfile",
    responses={501: {"description": "Not implemented in the backend yet."}},
)
async def create_profile(body: ProfileCreate, profiles: Profiles, response: Response) -> StudentProfile:
    """Creates a profile. The request and response are final; the backend work is not done yet,
    so for now it answers 501 NOT_IMPLEMENTED after checking the request."""
    created = profiles.create(body.name, body.class_level, body.avatar)
    response.headers["Location"] = f"/api/v1/profiles/{created.profile_id}"
    return _profile(created)


@router.get("/{profile_id}", operation_id="getProfile")
async def get_profile(profile_id: HexIdPath, profiles: Profiles) -> StudentProfile:
    return _profile(profiles.get(profile_id))


@router.get("/{profile_id}/sessions", operation_id="listProfileSessions")
async def list_profile_sessions(
    profile_id: HexIdPath, sessions: Sessions, limit: Limit = 50
) -> SessionList:
    """The profile's sessions, most recently active first: its chat history. Open one with
    GET /sessions/{session_id}/turns."""
    return session_list(sessions.of_profile(profile_id, limit))


def _profile(profile: tutor.StudentProfile) -> StudentProfile:
    return StudentProfile(
        profile_id=profile.profile_id,
        name=profile.name,
        class_level=profile.grade,
        avatar=profile.avatar,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )
