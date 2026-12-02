"""HTTP models for /api/v2/profiles: the students on this device."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_tutor.api.schemas.common import (
    CLASS_ALIASES,
    Avatar,
    ClassLevel,
    ExplainStyle,
    HexId,
    Interests,
    Notes,
    ProfileName,
)


class PreferencesStatus(BaseModel):
    is_complete: bool
    missing_fields: list[str]


class ProfileCreate(BaseModel):
    """With both `interests` and `explain_style` the profile is onboarded at once; either one
    left out (both are optional), the first chat asks it."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"name": "Asha", "class": 9},
                {"name": "Asha", "class": 9, "interests": ["football"], "explain_style": "short"},
            ]
        },
    )

    name: ProfileName = Field(description="Unique on this device, ignoring case.")
    class_level: ClassLevel = Field(validation_alias=CLASS_ALIASES)
    avatar: Avatar | None = None
    interests: Interests = Field(default_factory=list)
    hobbies: Interests = Field(default_factory=list)
    favourite_games: Interests = Field(default_factory=list)
    movie_preferences: Interests = Field(default_factory=list)
    explain_style: ExplainStyle | None = Field(
        default=None, description="`short`: quick answers; `steps`: step by step, with examples."
    )


class ProfileUpdate(BaseModel):
    """Only the fields sent change. `avatar: null` removes the avatar, `explain_style: null`
    forgets the style, and `onboarded: true` records that the getting-to-know-you chat is done
    or was skipped."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"class": 10},
                {"interests": ["cricket", "cooking"], "explain_style": "steps", "onboarded": True},
            ]
        },
    )

    name: ProfileName | None = None
    class_level: ClassLevel | None = Field(default=None, validation_alias=CLASS_ALIASES)
    avatar: Avatar | None = None
    interests: Interests | None = None
    hobbies: Interests | None = None
    favourite_games: Interests | None = None
    movie_preferences: Interests | None = None
    explain_style: ExplainStyle | None = Field(
        default=None, description="`short`: quick answers; `steps`: step by step, with examples."
    )
    onboarded: bool | None = Field(
        default=None,
        description="true: the first chat's questions are done (or skipped) and are not asked "
        "again; false: ask them again.",
    )
    notes: Notes | None = Field(
        default=None,
        description="Replaces the study notes: sent with one left out to forget it.",
    )

    @model_validator(mode="after")
    def _required_if_sent(self) -> Self:
        for field in ("name", "class_level", "interests", "hobbies", "favourite_games", "movie_preferences", "onboarded", "notes"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


PolicyVersion = Annotated[
    str,
    Field(
        min_length=1,
        max_length=40,
        pattern=r"^[0-9A-Za-z][0-9A-Za-z.-]*$",
        examples=["2026-11-25-draft"],
        description="The privacy policy version the app showed.",
    ),
]


class PrivacyAnswerBody(BaseModel):
    """What the student chose on the privacy points shown before their first chat."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"version": "2026-11-25-draft", "choice": "agreed"}]},
    )

    version: PolicyVersion
    choice: Literal["agreed", "skipped"] = Field(
        description="agreed: to the personal questions. skipped: the tutor without them."
    )


class ProfilePrivacy(BaseModel):
    version: str
    choice: Literal["agreed", "skipped"]
    answered_at: datetime


class Profile(BaseModel):
    profile_id: HexId
    name: str
    class_level: ClassLevel
    avatar: str | None
    interests: list[str] = Field(description="The student's hobbies, as they read.")
    hobbies: list[str] = Field(default_factory=list)
    favourite_games: list[str] = Field(default_factory=list)
    movie_preferences: list[str] = Field(default_factory=list)
    preferences_status: PreferencesStatus
    explain_style: ExplainStyle | None
    onboarded_at: datetime | None = Field(
        description="When the first chat's questions were done or skipped; null: not yet."
    )
    notes: list[str] = Field(
        default_factory=list,
        description="Study notes the online tutor learned from the student's words, oldest "
        "first.",
    )
    created_at: datetime
    updated_at: datetime
    privacy: ProfilePrivacy | None = Field(
        description="The privacy points the student last answered; null until they do."
    )


class ProfileList(BaseModel):
    profiles: list[Profile]
    has_more: bool = Field(description="True if another page follows; ask with a larger offset.")


class AboutReplyRequest(BaseModel):
    """The student's reply, typed or spoken, to a first-chat question."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"asked": "interests", "reply": "I love football"}]},
    )

    asked: Literal["interests", "style"] = Field(
        description="`interests`: what do you enjoy doing; `style`: short or step by step."
    )
    reply: str = Field(min_length=1, max_length=2000)


class AboutReplyResult(BaseModel):
    kind: Literal["answer", "question", "unclear"] = Field(
        description="`answer`: what it said is saved (the profile has it); `question`: it is a "
        "study question, for the app to ask the tutor; `unclear`: nothing could be read."
    )
    interests: list[str] = Field(description="The interests the reply named, as saved.")
    explain_style: ExplainStyle | None
    profile: Profile


class LearnedItem(BaseModel):
    kind: Literal["interest", "note"]
    text: str


class LearnResult(BaseModel):
    learned: list[LearnedItem] = Field(
        description="What the tutor will remember from this question; empty offline, or when "
        "the student said nothing about themselves."
    )
    profile: Profile
