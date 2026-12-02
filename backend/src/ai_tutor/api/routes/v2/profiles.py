"""Profiles: the students on this device. Creating one is the first thing the app does."""

from fastapi import APIRouter, Request, Response

from ai_tutor import tutor
from ai_tutor.api.deps import Learner, Profiles
from ai_tutor.api.schemas.common import HexIdPath, Limit, Offset
from ai_tutor.api.schemas.profiles import (
    AboutReplyRequest,
    AboutReplyResult,
    PreferencesStatus,
    PrivacyAnswerBody,
    Profile,
    ProfileCreate,
    ProfileList,
    ProfilePrivacy,
    ProfileUpdate,
)
from ai_tutor.tutor.records import MAX_INTERESTS, MAX_NOTES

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
    profile = profiles.create(
        body.name,
        body.class_level,
        body.avatar,
        interests=body.interests,
        hobbies=body.hobbies,
        favourite_games=body.favourite_games,
        movie_preferences=body.movie_preferences,
        explain_style=body.explain_style,
    )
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
    """Changes only the fields sent. A new class applies to chats started afterwards; new
    interests and style apply from the next question."""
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
        interests=(
            body.interests
            if "interests" in sent and body.interests is not None
            else tutor.UNSET
        ),
        hobbies=(
            body.hobbies
            if "hobbies" in sent and body.hobbies is not None
            else tutor.UNSET
        ),
        favourite_games=(
            body.favourite_games
            if "favourite_games" in sent and body.favourite_games is not None
            else tutor.UNSET
        ),
        movie_preferences=(
            body.movie_preferences
            if "movie_preferences" in sent and body.movie_preferences is not None
            else tutor.UNSET
        ),
        explain_style=body.explain_style if "explain_style" in sent else tutor.UNSET,
        onboarded=(
            body.onboarded if "onboarded" in sent and body.onboarded is not None else tutor.UNSET
        ),
        notes=body.notes if "notes" in sent and body.notes is not None else tutor.UNSET,
    )
    return _profile(profile)


@router.post(
    "/{profile_id}/about",
    operation_id="readAboutReply",
    responses={404: {"description": "PROFILE_NOT_FOUND"}},
)
async def read_about_reply(
    profile_id: HexIdPath, body: AboutReplyRequest, learner: Learner
) -> AboutReplyResult:
    """The student's reply to a question the first chat asked (what they enjoy, or how they
    like things explained), read and saved. Code reads it first; the online model only when
    code cannot, and for what they enjoy only if the student agreed to the personal questions
    (`privacy.choice` `agreed`). A study question instead comes back as `question`, for the app
    to ask."""
    read, profile = await learner.read_about(profile_id, body.asked, body.reply)
    return AboutReplyResult(
        kind=read.kind,
        interests=list(read.interests[:MAX_INTERESTS]),
        explain_style=read.explain_style,
        profile=_profile(profile),
    )


@router.put("/{profile_id}/privacy", operation_id="answerPrivacy")
async def answer_privacy(
    profile_id: HexIdPath, body: PrivacyAnswerBody, profiles: Profiles
) -> Profile:
    """Records the privacy policy version shown before the first chat and the student's choice.

    Sent again when the app has a newer policy version, or the student changes their choice.
    """
    return _profile(profiles.answer_privacy(profile_id, body.version, body.choice))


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
        interests=list(profile.interests[:MAX_INTERESTS]),
        hobbies=[],
        favourite_games=list(profile.favourite_games[:MAX_INTERESTS]),
        movie_preferences=list(profile.movie_preferences[:MAX_INTERESTS]),
        preferences_status=PreferencesStatus(**profile.preferences_status),
        explain_style=profile.explain_style,
        onboarded_at=profile.onboarded_at,
        notes=list(profile.notes[:MAX_NOTES]),
        created_at=profile.created_at,
        updated_at=profile.updated_at,
        privacy=(
            None
            if profile.privacy is None
            else ProfilePrivacy(
                version=profile.privacy.version,
                choice=profile.privacy.choice,
                answered_at=profile.privacy.answered_at,
            )
        ),
    )
