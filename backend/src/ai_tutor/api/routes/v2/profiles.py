"""Profiles: the students on this device. Creating one is the first thing the app does."""

from fastapi import APIRouter, Request, Response

from ai_tutor import tutor
from ai_tutor.api.deps import Profiles
from ai_tutor.api.schemas.common import HexIdPath, Limit, Offset
from ai_tutor.api.schemas.profiles import Profile, ProfileCreate, ProfileList, ProfileUpdate

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.post(
    "",
    status_code=201,
    operation_id="createProfile",
    responses={409: {"description": "PROFILE_NAME_TAKEN"}},
)
async def create_profile(
    body: ProfileCreate, profiles: Profiles, request: Request, response: Response
) -> Profile:
    profile = profiles.create(body.name, body.class_level, body.avatar)
    response.headers["Location"] = request.url_for(
        "get_profile", profile_id=profile.profile_id
    ).path
    return _profile(profile)


@router.get("", operation_id="listProfiles")
async def list_profiles(profiles: Profiles, limit: Limit = 50, offset: Offset = 0) -> ProfileList:
    """Oldest first, so the profile picker keeps its order."""
    page = profiles.list(limit, offset)
    return ProfileList(profiles=[_profile(p) for p in page.items], has_more=page.has_more)


@router.get("/{profile_id}", operation_id="getProfile")
async def get_profile(profile_id: HexIdPath, profiles: Profiles) -> Profile:
    return _profile(profiles.get(profile_id))


@router.patch(
    "/{profile_id}",
    operation_id="updateProfile",
    responses={409: {"description": "PROFILE_NAME_TAKEN"}},
)
async def update_profile(profile_id: HexIdPath, body: ProfileUpdate, profiles: Profiles) -> Profile:
    """Changes only the fields sent. A new class applies to chats started afterwards."""
    sent = body.model_fields_set
    profile = profiles.update(
        profile_id,
        name=body.name if "name" in sent and body.name is not None else tutor.UNSET,
        class_level=(
            body.class_level
            if "class_level" in sent and body.class_level is not None
            else tutor.UNSET
        ),
        avatar=body.avatar if "avatar" in sent else tutor.UNSET,
    )
    return _profile(profile)


@router.delete("/{profile_id}", status_code=204, operation_id="deleteProfile")
async def delete_profile(profile_id: HexIdPath, profiles: Profiles) -> None:
    """Deletes the profile with all its chats and turns."""
    profiles.delete(profile_id)


def _profile(profile: tutor.StudentProfile) -> Profile:
    return Profile(
        profile_id=profile.profile_id,
        name=profile.name,
        class_level=profile.class_level,
        avatar=profile.avatar,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )
