"""HTTP models for /api/v2/profiles: the students on this device."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_tutor.api.schemas.common import CLASS_ALIASES, Avatar, ClassLevel, HexId, ProfileName


class ProfileCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"name": "Asha", "class": 9}]}
    )

    name: ProfileName = Field(description="Unique on this device, ignoring case.")
    class_level: ClassLevel = Field(validation_alias=CLASS_ALIASES)
    avatar: Avatar | None = None


class ProfileUpdate(BaseModel):
    """Only the fields sent change. `avatar: null` removes the avatar."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"class": 10}]}
    )

    name: ProfileName | None = None
    class_level: ClassLevel | None = Field(default=None, validation_alias=CLASS_ALIASES)
    avatar: Avatar | None = None

    @model_validator(mode="after")
    def _required_if_sent(self) -> Self:
        for field in ("name", "class_level"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class Profile(BaseModel):
    profile_id: HexId
    name: str
    class_level: ClassLevel
    avatar: str | None
    created_at: datetime
    updated_at: datetime


class ProfileList(BaseModel):
    profiles: list[Profile]
    has_more: bool = Field(description="True if another page follows; ask with a larger offset.")
